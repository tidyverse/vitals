# Getting started with vitals

At their core, LLM evals are composed of three pieces:

1.  **Datasets** contain a set of labelled samples. Datasets are just a
    tibble with columns `input` and `target`, where `input` is a prompt
    and `target` is either literal value(s) or grading guidance.
2.  **Solvers** evaluate the `input` in the dataset and produce a final
    result (hopefully) approximating `target`. In vitals, the simplest
    solver is just an ellmer chat
    (e.g. [`ellmer::chat_claude()`](https://ellmer.tidyverse.org/reference/chat_anthropic.html))
    wrapped in
    [`generate()`](https://vitals.tidyverse.org/dev/reference/generate.md),
    i.e. `generate(ellmer::chat_claude()`), which will call the Chat
    object’s `$chat()` method and return whatever it returns.
3.  **Scorers** evaluate the final output of solvers. They may use text
    comparisons, model grading, or other custom schemes to determine how
    well the solver approximated the `target` based on the `input`.

This vignette will explore these three components using `are`, an
example dataset that ships with the package.

First, load the required packages:

``` r

library(vitals)
library(ellmer)
library(dplyr)
library(ggplot2)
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

    ## Rows: 29
    ## Columns: 7
    ## $ id        <chr> "after-stat-bar-heights", "conditional-grouped-summ…
    ## $ input     <chr> "This bar chart shows the count of different cuts o…
    ## $ target    <chr> "Preferably: \n\n```\nggplot(data = diamonds) + \n …
    ## $ domain    <chr> "Data analysis", "Data analysis", "Data analysis", …
    ## $ task      <chr> "New code", "New code", "New code", "Debugging", "N…
    ## $ source    <chr> "https://jrnold.github.io/r4ds-exercise-solutions/d…
    ## $ knowledge <list> "tidyverse", "tidyverse", "tidyverse", "r-lib", "t…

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

For the purposes of actually carrying out the initial evaluation, we’re
specifically interested in the `input` and `target` columns. Let’s print
out the first entry in full so you can get a taste of a typical problem
in this dataset:

``` r

cat(are$input[1])
```

    ## This bar chart shows the count of different cuts of diamonds,
    ## and each bar is
    ## stacked and filled according to clarity:
    ## 
    ## 
    ## ```
    ## 
    ## ggplot(data = diamonds) +
    ## geom_bar(mapping = aes(x = cut, fill = clarity))
    ## ```
    ## 
    ## 
    ## Could you change this code so that the proportion of diamonds
    ## with a given cut
    ## corresponds to the bar height and not the count? Each bar
    ## should still be
    ## filled according to clarity.

Here’s the suggested solution:

``` r

cat(are$target[1])
```

    ## Preferably:
    ## 
    ## ```
    ## ggplot(data = diamonds) +
    ## geom_bar(aes(x = cut, y = after_stat(count) /
    ## sum(after_stat(count)), fill = clarity))
    ## ```
    ## 
    ## or:
    ## 
    ## ```
    ## ggplot(data = diamonds) +
    ## geom_bar(mapping = aes(x = cut, y = ..prop.., group = clarity,
    ## fill = clarity))
    ## ```
    ## 
    ## or:
    ## 
    ## ```
    ## ggplot(data = diamonds) +
    ## geom_bar(mapping = aes(x = cut, y = after_stat(count /
    ## sum(count)), group = clarity, fill = clarity))
    ## ```
    ## 
    ## The dot-dot notation (`..count..`) was deprecated in ggplot2
    ## 3.4.0, but it
    ## still works and should receive full credit:
    ## 
    ## ```
    ## ggplot(data = diamonds) +
    ## geom_bar(aes(x = cut, y = ..count.. / sum(..count..), fill =
    ## clarity))
    ## ```
    ## 
    ## Simply setting `position = "fill"` will result in each bar
    ## having a height of 1
    ## and is not correct.

## Creating and evaluating a task

LLM evaluation with vitals happens in two main steps:

1.  Use `Task$new()` to situate a dataset, solver, and scorer in a
    `Task`.

``` r

are_task <- Task$new(
  dataset = are,
  solver = generate(chat_claude(model = "claude-sonnet-5-5")),
  scorer = model_graded_qa(partial_credit = TRUE),
  name = "An R Eval"
)

are_task
```

2.  Use `Task$eval()` to evaluate the solver, evaluate the scorer, and
    then explore a persistent log of the results in the interactive
    Inspect log viewer.

``` r

are_task$eval()
```

After evaluation, the task contains information from the solving and
scoring steps. Here’s what the model responded to that first question
with:

``` r

cat(are_task$get_samples()$result[1])
```

    ## Here's one way to do it. Bar height becomes the proportion of
    ## all diamonds with that cut, and the stacked segments still
    ## show clarity:
    ## 
    ## ```r
    ## ggplot(data = diamonds) +
    ## geom_bar(mapping = aes(x = cut, fill = clarity,
    ## y = after_stat(count / sum(diamonds$cut %in% cut))))
    ## ```
    ## 
    ## That version is a bit awkward, so here is a cleaner one that
    ## gives the same result:
    ## 
    ## ```r
    ## ggplot(data = diamonds) +
    ## geom_bar(mapping = aes(x = cut, fill = clarity,
    ## y = after_stat(count / nrow(diamonds)))) +
    ## labs(y = "proportion")
    ## ```
    ## 
    ## **Why not `after_stat(prop)` with `group = 1`?** The usual
    ## trick for proportional bars is `aes(y = after_stat(prop),
    ## group = 1)`. With a `fill` aesthetic it breaks, because `group
    ## = 1` stops ggplot from splitting each bar by clarity. Dividing
    ## the count by the total number of diamonds avoids that problem.
    ## 
    ## **Result:** the total height of each bar is the share of all
    ## diamonds with that cut, so the bar heights across all cuts sum
    ## to 1. Each colored segment is the share of all diamonds with
    ## that cut and clarity combination.
    ## 
    ## **If you meant something different:** if you want each bar to
    ## have the same height (1) and show the clarity breakdown within
    ## each cut, use:
    ## 
    ## ```r
    ## ggplot(data = diamonds) +
    ## geom_bar(mapping = aes(x = cut, fill = clarity), position =
    ## "fill")
    ## ```

The scorer,
[`model_graded_qa()`](https://vitals.tidyverse.org/dev/reference/scorer_model.md),
compares each response with the reference solution in `target`. It
assigns `I` (incorrect) or `C` (correct), and since we set
`partial_credit = TRUE`, it can also assign `P` (partially correct). By
default, vitals uses the same model to solve and grade the task.

Hold up, though—we’re using an LLM to generate responses to questions,
and then using the LLM to grade those responses?

![The meme of 3 spiderman pointing at each
other.](https://cdn-useast1.kapwing.com/static/templates/3-spiderman-pointing-meme-template-full-ca8f27e0.webp)

This technique is called “model grading” or “LLM-as-a-judge.” Done
correctly, model grading is an effective and scalable solution to
scoring. That said, it’s not without its faults. Here’s what the grading
model thought of the response:

``` r

cat(are_task$get_samples()$scorer_chat[[1]]$last_turn()@text)
```

    ## The second snippet in the submission, `y = after_stat(count /
    ## nrow(diamonds))` with `fill = clarity`, meets the criterion.
    ## Since `sum(count)` over all bars equals `nrow(diamonds)`, it
    ## is mathematically identical to the preferred `count /
    ## sum(count)`. Each bar's total height is the share of all
    ## diamonds with that cut, and the segments are still split by
    ## clarity. The submission also rejects `position = "fill"` as
    ## the main answer and offers it only as an alternative reading
    ## of the request, which fits the criterion's point that it is
    ## not correct here.
    ## 
    ## The first snippet, `sum(diamonds$cut %in% cut)`, is probably
    ## broken. Inside `after_stat`, `cut` is not a column of the
    ## computed stat data, so it likely resolves to the `base::cut`
    ## function and errors. The submission calls that version awkward
    ## and replaces it with the working one, so the final recommended
    ## answer is still correct, but the snippet is a minor flaw.
    ## 
    ## Overall the main answer is correct and equivalent to the
    ## accepted solutions.
    ## 
    ## GRADE: C

## Analyzing the results

Especially the first few times you run an eval, you’ll want to inspect
(ha!) its results closely. The vitals package ships with an app, the
Inspect log viewer, that allows you to drill down into the solutions and
grading decisions from each model for each sample. In the first couple
runs, you’ll likely find revisions you can make to your grading guidance
in `target` that align model responses with your intent.

  

Under the hood, when you call `task$eval()`, results are written to a
`.json` file that the Inspect log viewer can read. The Task object
automatically launches the viewer when you call `task$eval()` in an
interactive session. You can also view results any time with
`are_task$view()`. You can explore this eval above (on the package’s
pkgdown site).

For a cursory analysis, we can start off by visualizing correct
vs. partially correct vs. incorrect answers:

``` r

are_task_data <- vitals_bind(are_task)

are_task_data
```

    ## # A tibble: 29 × 4
    ##    task     id                          score metadata         
    ##    <chr>    <chr>                       <ord> <list>           
    ##  1 are_task after-stat-bar-heights      C     <tibble [1 × 10]>
    ##  2 are_task conditional-grouped-summary C     <tibble [1 × 10]>
    ##  3 are_task correlated-delays-reasoning C     <tibble [1 × 10]>
    ##  4 are_task curl-http-get               C     <tibble [1 × 10]>
    ##  5 are_task dropped-level-legend        C     <tibble [1 × 10]>
    ##  6 are_task filter-multiple-conditions  C     <tibble [1 × 10]>
    ##  7 are_task geocode-req-perform         C     <tibble [1 × 10]>
    ##  8 are_task group-by-summarize-message  C     <tibble [1 × 10]>
    ##  9 are_task grouped-filter-summarize    C     <tibble [1 × 10]>
    ## 10 are_task grouped-geom-line           C     <tibble [1 × 10]>
    ## # ℹ 19 more rows

``` r

are_task_data |>
  ggplot() +
  aes(x = score) +
  geom_bar()
```

![A ggplot2 bar plot, showing Claude was correct most of the
time.](vitals_files/figure-html/plot-1-1.png)

Claude answered fully correctly in 26 out of 29 samples, and partially
correctly 2 times. For me, this leads to all sorts of questions:

- Are there any models that are cheaper than Claude that would do just
  as well? Or even a local model?
- Are there other models available that would do better out of the box?
- Would Claude do better if I allow it to “reason” briefly before
  answering?
- Would Claude do better if I gave it tools that’d allow it to peruse
  documentation and/or run R code before answering? (See
  [`btw::btw_tools()`](https://posit-dev.github.io/btw/reference/btw_tools.html)
  if you’re interested in this.)

These questions can be explored by evaluating Tasks against different
solvers and scorers. For example, to compare Claude’s performance with
OpenAI’s GPT 6.2 Sol, we just need to clone the object and then run
`$eval()` with a different solver `chat`:

``` r

are_task_openai <- are_task$clone()
are_task_openai$eval(solver_chat = chat_openai(model = "gpt-6.2-sol"))
```

Any arguments to solving or scoring functions can be passed directly to
`$eval()`, allowing for quickly evaluating tasks across several
parameterizations.

Here each model grades its own responses, so a difference in scores
could reflect differences in grading as well as in the answers. In the
analysis vignette, we use the same grader for all models.

``` r

are_task_eval <-
  vitals_bind(are_task, are_task_openai) |>
  mutate(
    task = if_else(task == "are_task", "Claude Sonnet 5.5", "GPT 6.2 Sol")
  ) |>
  rename(model = task)

are_task_eval |>
  mutate(
    score = factor(
      case_when(
        score == "I" ~ "Incorrect",
        score == "P" ~ "Partially correct",
        score == "C" ~ "Correct"
      ),
      levels = c("Incorrect", "Partially correct", "Correct"),
      ordered = TRUE
    )
  ) |>
  ggplot(aes(y = model, fill = score)) +
  geom_bar() +
  scale_fill_brewer(breaks = rev, palette = "RdYlGn")
```

![](vitals_files/figure-html/unnamed-chunk-4-1.png)

An ordinal regression summarizes the difference in grades. This simple
model treats the responses as independent, even though the two models
answered the same questions.

``` r

library(ordinal)
```

    ## 
    ## Attaching package: 'ordinal'

    ## The following object is masked from 'package:dplyr':
    ## 
    ##     slice

``` r

are_mod <- clm(score ~ model, data = are_task_eval)

are_mod
```

    ## formula: score ~ model
    ## data:    are_task_eval
    ## 
    ##  link  threshold nobs logLik AIC   niter max.grad cond.H 
    ##  logit flexible  58   -30.75 67.49 5(0)  2.27e-08 1.8e+01
    ## 
    ## Coefficients:
    ## modelGPT 6.2 Sol 
    ##          -0.9764 
    ## 
    ## Threshold coefficients:
    ##    I|P    P|C 
    ## -3.935 -2.142

GPT 6.2 Sol received full credit on 22 questions, compared with 26 for
Claude Sonnet 5.5. The coefficient for GPT 6.2 Sol is -0.976,
corresponding to lower estimated odds of a higher grade. The 95%
confidence interval includes zero, so these results are also consistent
with no difference.

``` r

confint(are_mod)
```

    ##                     2.5 %    97.5 %
    ## modelGPT 6.2 Sol -2.59799 0.4225472

If we had evaluated this model across multiple epochs, the question ID
could become a “nuisance parameter” in a mixed model, e.g. with the
model structure `ordinal::clmm(score ~ model + (1|id), ...)`.

This vignette demonstrated the simplest possible evaluation based on the
`are` dataset. If you’re interested in carrying out more advanced evals,
check out the other vignettes in this package!
