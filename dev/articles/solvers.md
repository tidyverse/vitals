# Custom solvers and tool calling

In the “Getting started with vitals” vignette, we introduced evaluation
`Task`s with a basic analysis on “An R Eval.” Using the built-in solver
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md),
we passed inputs to models and treated their raw responses as the final
result. vitals supports supplying arbitrary functions as solvers,
though. In this example, we’ll use a custom solver to explore the
following question:

> Does equipping models with the ability to peruse package documentation
> make them better at writing R code?

We’ll briefly reintroduce the `are` dataset, define the custom solver,
and then see whether Claude does any better on the `are` Task using the
custom solver compared to plain
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md).

First, loading the required packages:

``` r

library(vitals)
library(ellmer)
library(btw)

library(dplyr)
```

## An R eval dataset

From the `are` docs:

> An R Eval is a dataset of challenging R coding problems. Each `input`
> is a question about R code which could be solved on first-read only by
> human experts and, with a chance to read documentation and run some
> code, by fluent data scientists. Solutions are in `target` and enable
> a fluent data scientist to evaluate whether the solution deserves
> full, partial, or no credit.

``` r

glimpse(are)
```

    #> Rows: 29
    #> Columns: 7
    #> $ id        <chr> "after-stat-bar-heights", "conditional-grouped-summ…
    #> $ input     <chr> "This bar chart shows the count of different cuts o…
    #> $ target    <chr> "Preferably: \n\n```\nggplot(data = diamonds) + \n …
    #> $ domain    <chr> "Data analysis", "Data analysis", "Data analysis", …
    #> $ task      <chr> "New code", "New code", "New code", "Debugging", "N…
    #> $ source    <chr> "https://jrnold.github.io/r4ds-exercise-solutions/d…
    #> $ knowledge <list> "tidyverse", "tidyverse", "tidyverse", "r-lib", "t…

At a high level:

- `id`: A unique identifier for the problem.
- `input`: The question to be answered.
- `target`: The solution, often with a description of notable features
  of a correct solution.
- `domain`, `task`, and `knowledge` are pieces of metadata describing
  the kind of R coding challenge.
- `source`: Where the problem came from, as a URL. Many of these coding
  problems are adapted “from the wild” and include the kinds of context
  usually available to those answering questions.

In the introductory vignette, we just provided the `input`s as-is to an
ellmer chat’s `$chat()` method (via the built-in
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
solver). In this vignette, we’ll compare those results to an approach
resulting from first giving the models a chance to read relevant R
package documentation.

## Custom solvers

To help us better understand how solvers work, lets look at the
implementation of
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md).
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
is a function factory, meaning that the function itself outputs a
function.

``` r

sonnet <- chat_claude(model = "claude-sonnet-5-5")
generate(solver_chat = sonnet$clone())
#> function (inputs, ..., solver_chat = chat) 
#> {
#>     if (is.function(solver_chat)) {
#>         ch <- solver_chat()
#>         check_inherits(ch, "Chat")
#>     }
#>     else {
#>         check_inherits(solver_chat, "Chat")
#>         ch <- solver_chat$clone()
#>     }
#>     res <- ellmer::parallel_chat(ch, as.list(inputs), ...)
#>     list(result = purrr::map_chr(res, function(c) c$last_turn()@text), 
#>         solver_chat = res)
#> }
#> <bytecode: 0x6344975a20d8>
#> <environment: 0x6344975a76d0>
```

While, in documentation, I’ve mostly written
“[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
just calls `$chat()`,” there are a couple extra tricks up
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)’s
sleeves:

1.  The chat is first cloned with `$clone()` so that the original chat
    object isn’t modified once vitals calls it.
2.  Rather than `$chat()`,
    [`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
    calls
    [`ellmer::parallel_chat()`](https://ellmer.tidyverse.org/reference/parallel_chat.html).
    This is why
    [`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
    takes `inputs`–e.g. the whole `input` column–rather than a single
    `input`.
    [`parallel_chat()`](https://ellmer.tidyverse.org/reference/parallel_chat.html)
    will send off all of the requests in parallel (not in the usual R
    sense of multiple R processes, but in the sense of asychronous HTTP
    requests), greatly reducing the amount of time it takes to run
    evaluations.

The function that `generate` outputs takes in a list of `inputs` and
outputs a list with two elements:

- `result` is the final result from the solver. In this case,
  `purrr::map_chr(res, function(c) c$last_turn()@text)` just grabs the
  text from the last assistant run and returns it. `result` is a vector
  of length equal to `inputs`—it should be able to be tacked onto
  `task$get_samples()` as another column.
- `solver_chat` is a list of chats that led to the `result`. This may
  seem redundant with `result`, but is important to supply to vitals so
  that the package can log what happened during the solving process and
  display it in the log viewer.

We will work with a slightly modified version of
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
that equips models with the ability to peruse R package documentation
before answering. We will do so using the btw package, available on
GitHub at <https://posit-dev.github.io/btw/>. Among other things, btw
provides a function
[`btw_tools()`](https://posit-dev.github.io/btw/reference/btw_tools.html)
that returns a list of tools that can be registered with an ellmer chat.

``` r

ch <- sonnet$clone()
ch$set_tools(btw_tools(tools = "docs"))
```

    ✔ Registered tool btw_tool_docs_package_news
    ✔ Registered tool btw_tool_docs_package_help_topics
    ✔ Registered tool btw_tool_docs_help_page
    ✔ Registered tool btw_tool_docs_available_vignettes
    ✔ Registered tool btw_tool_docs_vignette

With the documentation tools registered, I can ask Claude Sonnet 5.5
about vitals:

``` r

ch$chat("How do custom solvers work in vitals?")
```

Claude used btw to read the help pages for `Task`,
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md),
and `agent_solvers`. Here’s how it summarized what a solver needs to do:

> A solver is a function passed to `Task$new(solver = ...)`. It has to
> meet these requirements:
>
> 1.  **First argument:** a vector of `input`s, taken from
>     `dataset$input`.
> 2.  **Return value:** a list with these elements:
>     - `result`: a character vector of final responses, the same length
>       as `inputs`.
>     - `solver_chat`: a list of ellmer Chat objects, one per input, the
>       same length as `inputs`.
>     - `solver_metadata` (optional): per-input extra information, also
>       the same length. It gets stored in the log.

Will access to documentation help the models better answer questions in
R? `are` is built from questions about base R and popular packages like
dplyr and shiny, information about which is presumably baked into their
weights.

The implementation of our custom solver looks almost exactly like
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)s
implementation, except we add a call to
[`btw_tools()`](https://posit-dev.github.io/btw/reference/btw_tools.html)
before calling
[`ellmer::parallel_chat()`](https://ellmer.tidyverse.org/reference/parallel_chat.html).

``` r

btw_solver <- function(inputs, ..., solver_chat) {
  ch <- solver_chat$clone()
  ch$set_tools(btw_tools(tools = "docs"))
  res <- ellmer::parallel_chat(ch, as.list(inputs))
  list(
    result = purrr::map_chr(res, function(c) c$last_turn()@text), 
    solver_chat = res
  )
}
```

This solver is ready to situate in a Task and get solving!

## Running the solver

Situate a custom solver in a dataset in the same way you would with a
built-in one:

``` r

are_btw <- Task$new(
  dataset = are,
  solver = btw_solver,
  scorer = model_graded_qa(partial_credit = TRUE, scorer_chat = sonnet$clone()),
  name = "An R Eval"
)

are_btw
```

As in the introductory vignette, we supply the `are` dataset and the
built-in scorer
[`model_graded_qa()`](https://vitals.tidyverse.org/dev/reference/scorer_model.md).
Then, we use `$eval()` to evaluate our custom solver, evaluate the
scorer, and then explore a persistent log of the results in the
interactive Inspect log viewer.

``` r

are_btw$eval(solver_chat = sonnet$clone())
```

Any arguments to solving or scoring functions can be passed directly to
`$eval()`, allowing for quickly evaluating tasks across several
parameterizations. We’ll just use Claude Sonnet 5.5 for now.

``` r

are_btw_data <- vitals_bind(are_btw)

are_btw_data
#> # A tibble: 29 × 4
#>    task    id                          score metadata         
#>    <chr>   <chr>                       <ord> <list>           
#>  1 are_btw after-stat-bar-heights      P     <tibble [1 × 10]>
#>  2 are_btw conditional-grouped-summary C     <tibble [1 × 10]>
#>  3 are_btw correlated-delays-reasoning C     <tibble [1 × 10]>
#>  4 are_btw curl-http-get               C     <tibble [1 × 10]>
#>  5 are_btw dropped-level-legend        C     <tibble [1 × 10]>
#>  6 are_btw filter-multiple-conditions  C     <tibble [1 × 10]>
#>  7 are_btw geocode-req-perform         C     <tibble [1 × 10]>
#>  8 are_btw group-by-summarize-message  C     <tibble [1 × 10]>
#>  9 are_btw grouped-filter-summarize    C     <tibble [1 × 10]>
#> 10 are_btw grouped-geom-line           C     <tibble [1 × 10]>
#> # ℹ 19 more rows
```

Claude answered fully correctly in 26 out of 29 samples, and partially
correctly 2 times. Using the metadata, we can also determine how often
the model requested documentation before supplying an answer:

``` r

chat_called_a_tool <- function(chat) {
  turns <- chat[[1]]$get_turns()
  any(purrr::map_lgl(turns, turn_called_a_tool))
}

turn_called_a_tool <- function(turn) {
  any(purrr::map_lgl(turn@contents, inherits, "ellmer::ContentToolRequest"))
}

are_btw_data |>
  tidyr::hoist(metadata, "solver_chat") |>
  mutate(called_a_tool = purrr::map_lgl(solver_chat, chat_called_a_tool)) |>
  pull(called_a_tool) |> 
  table()
#> 
#> FALSE  TRUE 
#>    28     1
```

Claude requested documentation for just one question,
`unexported-selection-helper`. Open that sample in the first run below
to see how Claude looked up
[`join_by()`](https://dplyr.tidyverse.org/reference/join_by.html) in
dplyr while checking how `closest()` works.

  

Did perusing documentation actually help the model write better R code,
though? In order to quantify “better,” we need to also run this
evaluation *without* the model being able to access documentation.

Using the same code from the introductory vignette:

``` r

are_basic <- Task$new(
  dataset = are,
  solver = generate(solver_chat = sonnet$clone()),
  scorer = model_graded_qa(partial_credit = TRUE, scorer_chat = sonnet$clone()),
  name = "An R Eval"
)

are_basic$eval()
```

(Note that we also could have used `are_btw$set_solver()` here if we
didn’t want to recreate the task.)

``` r

are_eval_data <- 
  # the argument names will become the entries in `task`
  vitals_bind(btw = are_btw, basic = are_basic) |>
  # and, in this case, different tasks correspond to different solvers
  rename(solver = task)

are_eval_data
#> # A tibble: 58 × 4
#>    solver id                          score metadata         
#>    <chr>  <chr>                       <ord> <list>           
#>  1 btw    after-stat-bar-heights      P     <tibble [1 × 10]>
#>  2 btw    conditional-grouped-summary C     <tibble [1 × 10]>
#>  3 btw    correlated-delays-reasoning C     <tibble [1 × 10]>
#>  4 btw    curl-http-get               C     <tibble [1 × 10]>
#>  5 btw    dropped-level-legend        C     <tibble [1 × 10]>
#>  6 btw    filter-multiple-conditions  C     <tibble [1 × 10]>
#>  7 btw    geocode-req-perform         C     <tibble [1 × 10]>
#>  8 btw    group-by-summarize-message  C     <tibble [1 × 10]>
#>  9 btw    grouped-filter-summarize    C     <tibble [1 × 10]>
#> 10 btw    grouped-geom-line           C     <tibble [1 × 10]>
#> # ℹ 48 more rows
```

Both solvers earned full credit on 26 of 29 questions, including the one
where Claude consulted the documentation. The solver with tools earned
partial credit twice, compared with once for the basic solver. We can
summarize this small difference with an ordinal regression:

``` r

library(ordinal)
#> 
#> Attaching package: 'ordinal'
#> The following object is masked from 'package:dplyr':
#> 
#>     slice

are_mod <- clm(score ~ solver, data = are_eval_data)

are_mod
#> formula: score ~ solver
#> data:    are_eval_data
#> 
#>  link  threshold nobs logLik AIC   niter max.grad cond.H 
#>  logit flexible  58   -23.45 52.90 8(0)  9.38e-10 1.8e+01
#> 
#> Coefficients:
#> solverbtw 
#>   0.03835 
#> 
#> Threshold coefficients:
#>    I|P    P|C 
#> -2.889 -2.140
```

The coefficient for `solver == "btw"` is 0.038. Its 95% confidence
interval spans zero. This model treats the two responses to each
question as independent, so the interval is approximate. And since
Claude only requested documentation once, this comparison tells us
little about whether reading documentation helps when it actually
happens.

``` r

confint(are_mod)
#>               2.5 %   97.5 %
#> solverbtw -1.724622 1.801465
```

If we had evaluated this model across multiple epochs, the question ID
could become a “nuisance parameter” in a mixed model, e.g. with the
model structure `ordinal::clmm(score ~ model + (1|id), ...)`.

## Evaluating coding agents

The solvers above are harnesses you assemble yourself with ellmer. To
see how an off-the-shelf coding agent stacks up on the same problems,
vitals provides the solvers
[`claude_code()`](https://vitals.tidyverse.org/dev/reference/agent_solvers.md)
and
[`codex()`](https://vitals.tidyverse.org/dev/reference/agent_solvers.md),
which evaluate the Claude Code and Codex agents on a task’s dataset:

``` r

are_claude_code <- Task$new(
  dataset = are,
  solver = claude_code(chat_claude(model = "claude-sonnet-5-5")),
  scorer = model_graded_qa(partial_credit = TRUE, scorer_chat = sonnet$clone()),
  name = "An R Eval"
)

are_claude_code$eval()
```

These solvers run the agent’s command line interface in a Docker sandbox
via Python Inspect (resolved automatically with reticulate—you’ll need
the reticulate package installed and a running Docker daemon). The
agent’s transcript is read back into ellmer Chat objects and logged as
usual.

Each sample gets its own throwaway container, built from Inspect’s
default image unless you supply a `Dockerfile` or `compose.yaml`. For a
dataset like `are`, whose questions are self-contained, that empty
workspace is all the agent needs; to evaluate an agent on a repository,
build the repository into the image. The agent starts in the image’s
working directory, so it’s already in the repository if the image sets
`WORKDIR` there; otherwise, point it at the repository with
`claude_code(cwd = "/path/to/repo")`.

Since these are ordinary solvers, the same R scorer grades both your
harness and the agent, and results compare directly:

``` r

vitals_bind(btw = are_btw, claude_code = are_claude_code)
```

This article demonstrated using a custom solver by modifying the
built-in
[`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md)
to allow models to make tool calls that peruse package documentation.
With vitals, tool calling “just works”; calls to any tool registered
with ellmer will automatically be incorporated into evaluation logs.
