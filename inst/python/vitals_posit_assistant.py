"""Posit Assistant as an Inspect agent, backing vitals' `posit_assistant()`."""

import json
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

import anyio
from inspect_ai.agent import Agent, AgentState, agent, sandbox_agent_bridge
from inspect_ai.model import ChatMessageUser, get_model
from inspect_ai.util import SandboxEnvironment, concurrency
from inspect_ai.util import sandbox as sandbox_env

# vitals points this at R's session temporary directory
download_dir = str(Path(tempfile.gettempdir()) / "vitals-posit-assistant")

BUILDS_URL = "https://assistant.posit.co/builds/tui"
SANDBOX_DIR = "/var/tmp/vitals-posit-assistant"


@agent
def posit_assistant(
    system_prompt: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    user: str | None = None,
) -> Agent:
    """Posit Assistant's headless `pa` CLI, with model calls bridged to Inspect.

    Args:
        system_prompt: Text appended to the sandbox user's memory file.
        cwd: Working directory to run `pa` in.
        env: Environment variables to set for `pa`.
        user: Sandbox user to run `pa` as.
    """

    async def execute(state: AgentState) -> AgentState:
        async with sandbox_agent_bridge(state) as bridge:
            sbox = sandbox_env()
            pa = await ensure_pa(sbox, user)
            agent_cwd = cwd or await default_cwd(sbox, user)
            if system_prompt:
                await append_user_memory(sbox, system_prompt, user)

            prompt = "\n\n".join(
                m.text for m in state.messages if isinstance(m, ChatMessageUser)
            )
            result = await sbox.exec(
                [pa, "--yolo", "-m", "anthropic/inspect", "--", prompt],
                cwd=agent_cwd,
                user=user,
                env={
                    # the bridge ignores the key, but `pa` needs one to use the provider
                    "ANTHROPIC_API_KEY": "sk-none",
                    "POSIT_AI_PROVIDERS_ENFORCED": json.dumps(
                        providers_config(bridge.port)
                    ),
                }
                | (env or {}),
            )
            if not result.success:
                raise RuntimeError(
                    f"Posit Assistant exited with status {result.returncode}: "
                    f"{result.stderr[-2000:]}"
                )

        # the app hides this title tag, and `pa` drops it from its own output
        output = bridge.state.output
        output.completion = re.sub(
            r"<CONVERSATIONSUMMARY>.*?(</CONVERSATIONSUMMARY>|$)",
            "",
            output.completion,
            flags=re.DOTALL,
        ).strip()
        return bridge.state

    return execute


# Serve the bridge to `pa` as a custom Anthropic model named "inspect", which
# the bridge routes to the eval's model
def providers_config(port: int) -> dict:
    model = {
        "id": "inspect",
        "name": "Inspect",
        "maxContextLength": 200000,
        "maxOutputTokens": 32000,
        "supportsTools": True,
        "supportsImages": True,
        "supportsToolResultImages": True,
        "supportsWebSearch": False,
    }
    family = model_family(get_model().name)
    if family is not None:
        model["family"] = family

    return {
        "version": 1,
        "providers": {
            "default": {"enabled": False},
            "anthropic": {
                "enabled": True,
                "baseUrl": f"http://localhost:{port}/v1",
                "models": {"discovery": "off", "custom": [model]},
            },
        },
    }


# Posit Assistant tailors its prompt and tools to the model family, which it
# would otherwise infer from the model id with these same patterns
def model_family(name: str) -> str | None:
    name = name.lower()
    if re.search(r"(^|[./:_-])claude[-.]", name):
        return "claude"
    if re.search(r"(^|[./:_-])gemini[-.]", name):
        return "gemini"
    if re.search(r"(^|[./:_-])(gpt-|o1[-.]|o3[-.]|o4[-.])", name):
        return "gpt"
    return None


async def ensure_pa(sbox: SandboxEnvironment, user: str | None) -> str:
    found = await sbox.exec(["sh", "-c", "command -v pa"], user=user)
    if found.success and found.stdout.strip():
        return found.stdout.strip()

    arch = await sandbox_arch(sbox)
    async with concurrency(f"vitals-pa-download-{arch}", 1, visible=False):
        archive = await anyio.to_thread.run_sync(download_pa, arch)

    # sandboxes have no network by default, so copy in the compressed build;
    # Inspect holds each copy in memory, so cap how many happen at once
    binary = f"{SANDBOX_DIR}/pa"
    async with concurrency("vitals-pa-copy", 2, visible=False):
        await sbox.write_file(f"{binary}.gz", archive.read_bytes())
    result = await sbox.exec(
        ["sh", "-c", f"gunzip -f {binary}.gz && chmod 755 {binary}"]
    )
    if not result.success:
        raise RuntimeError(
            f"Unable to install Posit Assistant in the sandbox: {result.stderr}"
        )
    return binary


async def sandbox_arch(sbox: SandboxEnvironment) -> str:
    machine = (await sbox.exec(["uname", "-m"])).stdout.strip()
    arches = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}
    if machine not in arches:
        raise RuntimeError(
            f"Posit Assistant has no build for the sandbox's architecture ({machine})."
        )
    return arches[machine]


def download_pa(arch: str) -> Path:
    path = Path(download_dir) / f"pa-linux-{arch}.gz"
    if path.exists():
        return path

    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"{BUILDS_URL}/pa-linux-{arch}.gz"
    partial = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            with open(partial, "wb") as file:
                shutil.copyfileobj(response, file)
    except OSError as ex:
        raise RuntimeError(f"Unable to download Posit Assistant from {url}: {ex}") from ex
    partial.replace(path)
    return path


# images with no WORKDIR start in `/`, which would make the whole filesystem
# the agent's workspace
async def default_cwd(sbox: SandboxEnvironment, user: str | None) -> str:
    result = await sbox.exec(
        ["sh", "-c", 'if [ "$(pwd)" = / ]; then cd ~ 2>/dev/null; fi; pwd'],
        user=user,
    )
    return result.stdout.strip() or "/"


async def append_user_memory(
    sbox: SandboxEnvironment, text: str, user: str | None
) -> None:
    result = await sbox.exec(
        [
            "sh",
            "-c",
            'mkdir -p "$HOME/.posit/assistant" && '
            'cat >> "$HOME/.posit/assistant/AGENTS.md"',
        ],
        input=f"\n{text}\n",
        user=user,
    )
    if not result.success:
        raise RuntimeError(
            f"Unable to write the system prompt to Posit Assistant's memory file: "
            f"{result.stderr}"
        )
