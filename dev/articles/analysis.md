# Analyzing evaluation results

``` r

library(vitals)
library(ellmer)
library(tidyverse)
```

Consider the following evaluation based on the `are` data:

``` r

are_task <-
  Task$new(
  dataset = are,
  solver = generate(),
  scorer = model_graded_qa(
    scorer_chat = chat_claude(model = "claude-sonnet-5-5"),
    partial_credit = TRUE
  ),
  name = "An R Eval",
  epochs = 3
)

are_claude <- are_task$clone()
are_claude$eval(solver_chat = chat_claude(model = "claude-sonnet-5-5"))

are_gpt <- are_task$clone()
are_gpt$eval(solver_chat = chat_openai(model = "gpt-6.2-sol"))

are_gemini <- are_task$clone()
are_gemini$eval(solver_chat = chat_google_gemini(
  model = "gemini-4-neon",
  # Look up the key at request time so it isn't saved with the task.
  credentials = function() Sys.getenv("GOOGLE_API_KEY")
))
```

These evaluations look a lot like those from the “Getting started with
vitals” vignette from `vignette("vitals", package = "vitals")`, except:

- We evaluate three LLMs rather than two, and use Claude Sonnet 5.5 to
  grade all three. This keeps the grader fixed, though it may still
  favor its own responses.
- We set `epochs = 3` in `Task$new()` so that each sample in `are` is
  run through the eval multiple times.

Passing the evaluated tasks to
[`vitals_bind()`](https://vitals.tidyverse.org/dev/reference/vitals_bind.md)
will concatenate the results into a tabular data frame:

``` r

are_eval <-
  vitals_bind(
    `Claude Sonnet 5.5` = are_claude,
    `GPT 6.2 Sol` = are_gpt,
    `Gemini 4 Neon` = are_gemini
  ) %>%
  rename(LLM = task)

are_eval
```

    ## # A tibble: 261 × 5
    ##    LLM               id                          epoch score metadata
    ##    <chr>             <chr>                       <int> <ord> <list>  
    ##  1 Claude Sonnet 5.5 after-stat-bar-heights          1 C     <tibble>
    ##  2 Claude Sonnet 5.5 after-stat-bar-heights          2 C     <tibble>
    ##  3 Claude Sonnet 5.5 after-stat-bar-heights          3 C     <tibble>
    ##  4 Claude Sonnet 5.5 conditional-grouped-summary     1 C     <tibble>
    ##  5 Claude Sonnet 5.5 conditional-grouped-summary     2 C     <tibble>
    ##  6 Claude Sonnet 5.5 conditional-grouped-summary     3 C     <tibble>
    ##  7 Claude Sonnet 5.5 correlated-delays-reasoning     1 C     <tibble>
    ##  8 Claude Sonnet 5.5 correlated-delays-reasoning     2 C     <tibble>
    ##  9 Claude Sonnet 5.5 correlated-delays-reasoning     3 C     <tibble>
    ## 10 Claude Sonnet 5.5 curl-http-get                   1 C     <tibble>
    ## # ℹ 251 more rows

vitals tries to make it as easy as possible to transform evaluation
results into analysis-ready data; `are_eval` is a regular-degular data
frame. How does one analyze this sort of data, though? This article will
provide some recommendations for analyzing evaluation results using
modeling.

Our experimental design lends itself to an analysis of variance (ANOVA)
where we want to compare two or more mutually exclusive groups (like
those formed by splitting the data up by LLM or system prompt) to see if
there is a difference. We often call these grouping variables
covariates.

Our data might add some complications; basic ANOVA models assume that
each sample (i.e. row of a dataset) is independent of the others. The
sample is the *independent experimental unit*, and determines whether
our data is in one of two classes:

- **[Independent Data](#independent-data)**: Each sample is evaluated
  once per covariate combination (i.e., a single epoch).
- **[Multiple Hierarchies](#multiple-hierarchies)**: Samples for the
  same covariate combination are evaluated multiple times, resulting in
  repeated measures (multiple epochs).

Independent data can be analyzed without much complication using
ordinary statistical methods (e.g., linear or multinomial regression).

With one or more hierarchies, we need to account for correlated data.
Ignoring this issue will under-power the statistical analysis. Models
that account for this hierarchical structure have many names, and they
can be estimated in multiple ways.

- **Frequentist Methods**, such as mixed models, assume that the model
  parameters are fixed. They produce confidence intervals and p-values
  and are outlined in the first part of this article.
- **[Bayesian Methods](#bayesian-hierarchical-models)**, such as
  Bayesian hierarchical models, are more flexible and computationally
  intensive. They produce posterior probabilities and credible
  intervals.

Before we go further, we’ll need a few additional packages:

``` r

library(tidyverse)
library(ordinal)
library(cli)
library(gt)
library(brms)
library(RcppEigen)
library(broom)
```

## Data Structure

Revisiting `are_eval`:

``` r

are_eval |>
  mutate(
    score = factor(
      case_when(
        score == "I" ~ "Incorrect",
        score == "P" ~ "Partially correct",
        score == "C" ~ "Correct"
      ),
      # align ordering with original factor
      levels = c("Incorrect", "Partially correct", "Correct"),
      ordered = TRUE
    )
  ) |>
  ggplot(aes(y = LLM, fill = score)) +
  geom_bar(alpha = 2 / 3) +
  scale_fill_brewer(palette = "Set1")
```

![](analysis_files/figure-html/data-structure-plot-1.png)

In this data:

- We compare three **tasks**, one for each LLM: Claude Sonnet 5.5, GPT
  6.2 Sol, and Gemini 4 Neon. The `LLM` column identifies the task.
- Each model answers the same 29 **questions** in each epoch, for 87
  responses per model.
- Once the LLM answers a given sample, the answer is assigned one of
  three qualitative, ordinal **scores**: Incorrect (`I`), Partially
  correct (`P`), or correct (`C`). We’ll denote $`Y`$ as a discrete
  random variable representing the scores that take on values
  $`1, 2, \ldots c`$ (with $`c=3`$ here).

In a balanced evaluation, each of $`p`$ models answers all $`n`$
questions in each of $`m`$ epochs. Here, that gives us
$`3 \times 29 \times 3 = 261`$ rows.

With this data structure, the `LLM` is the systematic effect in the data
on which we would like to make inferences about (i.e., is accuracy
better for one LLM, etc.). The samples are the *independent experimental
units*; statistically, we believe that the results for sample 1 are
independent of sample 2 and so on.

There are two potential levels of hierarchy we need to consider when
analyzing evaluation data:

- LLMs are not deterministic; given the same prompt, LLMs will not
  always return the same answer. To measure variation, we run the same
  sample multiple times, generating a set of $`m`$**epochs**. We thus
  must account for *repeated measures*, where the epochs have no
  systematic ordering effect. However, we expect a within-sample
  correlation to occur. This means that we would expect the $`m`$ data
  points within a specific sample to be more likely to correlate with
  one another than with a data point from a different sample.
- Second, the **rating method** could be variable. Multiple raters might
  score the LLM output for multiple samples (or sample/epoch
  combination) to offset the chances of a systematic rater bias. This
  also could result in a similar within-rater correlation. In our case,
  we have a single rater, so don’t need to account for this in this
  specific analysis.

The primary data layer in each case is the independent experimental
unit: the samples. Each layer below this incurs an additional variance
component.

To make valid inferences, it is crucial to appropriately account for
these multiple sources of variation. Consider random variables $`A`$ and
$`B`$ (which, in this context, might represent the accuracies of LLMs)
as a simple example. If we wanted to evaluate their difference, the
variance of that difference is
$`Var[A-B] = Var[A] + Var[B] - 2Cov[A,B]`$. Standard statistical tools,
like the basic t-test, use signal-to-noise ratios. The covariance term
would be nonzero if there is a within-sample (or rater) correlation. If
we were to ignore this, we would artificially under-power our assessment
of the difference and might erroneously fail to show a difference. Our
analyses below differentiate the cases with one or more data
hierarchies.

## ANOVA-Type Models

Our grades have a natural order. A cumulative logit model uses that
ordering by modeling the probability of a score at or below each of the
$`c-1`$ thresholds. With three grades, the two probabilities are the
probability of an incorrect answer and the probability of an incorrect
or partially correct answer.

### Independent Data

For a first approximation, keep only the first epoch and treat the
observations as independent. This removes repeated runs of the same
model on each question, but different models still answer the same
questions. We account for that pairing in the mixed model below.

``` r

are_eval_single <- are_eval %>% filter(epoch == 1)

are_eval_single
```

    ## # A tibble: 87 × 5
    ##    LLM               id                          epoch score metadata
    ##    <fct>             <chr>                       <int> <ord> <list>  
    ##  1 Claude Sonnet 5.5 after-stat-bar-heights          1 C     <tibble>
    ##  2 Claude Sonnet 5.5 conditional-grouped-summary     1 C     <tibble>
    ##  3 Claude Sonnet 5.5 correlated-delays-reasoning     1 C     <tibble>
    ##  4 Claude Sonnet 5.5 curl-http-get                   1 C     <tibble>
    ##  5 Claude Sonnet 5.5 dropped-level-legend            1 I     <tibble>
    ##  6 Claude Sonnet 5.5 filter-multiple-conditions      1 C     <tibble>
    ##  7 Claude Sonnet 5.5 geocode-req-perform             1 C     <tibble>
    ##  8 Claude Sonnet 5.5 group-by-summarize-message      1 C     <tibble>
    ##  9 Claude Sonnet 5.5 grouped-filter-summarize        1 C     <tibble>
    ## 10 Claude Sonnet 5.5 grouped-geom-line               1 C     <tibble>
    ## # ℹ 77 more rows

In this setting, we could visualize scores sample-by-sample for one
epoch like so:

``` r

are_eval_single %>%
  ggplot(aes(x = LLM, y = id)) +
  geom_raster(aes(fill = score), alpha = 2 / 3) +
  scale_fill_brewer(palette = "Set1") +
  labs(x = NULL, y = NULL) +
  theme(legend.position = "top")
```

![](analysis_files/figure-html/single_sample-1.png)

To model the score probabilities, the cumulative logit model estimates
$`c-1`$ values of

``` math
\log\left(\frac{Pr[Y_{i} \le k]}{1 - Pr[Y_{i} \le k]}\right) = \theta_k - (\beta_2x_{i2} + \ldots +  \beta_{p}x_{ip})
```

for $`i=1\ldots n`$ samples evaluated with $`j=2\ldots p`$ LLMs which
produce outcomes $`k=1\ldots c-1`$. The $`x_{ij}`$ values are binary
indicators for all but one of the LLMs. This is a full-rank
parameterization; the effect of the LLM corresponding to $`j=1`$ is
captured by the different intercepts ($`\theta_k`$). With this
parameterization, the $`\beta_j`$ parameters correspond to the effect of
the LLM $`j`$ above and beyond the effect of the LLM associated with
$`j=1`$.

The *proportional odds* assumption is that the odds ratio comparing two
models is the same at both thresholds: full credit versus anything less,
and at least partial credit versus no credit.

The parameters can be estimated using standard maximum likelihood
estimation, assuming a multinomial distribution. This enables us to
easily calculate the covariance matrix of the parameters and inferential
procedures. Because of the properties of maximum likelihood, we can also
make inferences on functions of the parameters that are monotonic in
nature (e.g., $`log(\beta)`$, etc).

We use GPT 6.2 Sol, the model with the lowest proportion of fully
correct answers across all epochs, as the reference. An odds ratio above
one indicates higher odds of a better grade relative to that model. The
ranking by full credit alone need not match the ranking from the ordinal
model, which also uses partial credit.

The model structure is more simple in the one-epoch case:

``` r

single_mod <- clm(score ~ LLM, data = are_eval_single)
```

The estimates are as follows:

``` r

tidy(single_mod, conf.int = TRUE, conf.level = 0.9) %>%
  mutate(
    LLM = gsub("LLM", "", term),
    parameter = ifelse(coef.type == "intercept", "theta", "beta")
  ) 
```

| LLM               | parameter | estimate | std.error |
|-------------------|-----------|----------|-----------|
| I\|P              | theta     | −3.05    | 0.714     |
| P\|C              | theta     | −2.17    | 0.609     |
| Claude Sonnet 5.5 | beta      | −0.347   | 0.812     |
| Gemini 4 Neon     | beta      | 0.426    | 0.952     |

The Wald test asks whether the coefficients for both non-reference
models are zero. Using just the first epoch, the p-value is 0.693. We
have little evidence of a difference in grades between models.

The table below shows the exponentiated coefficients and their 90%
confidence intervals.

``` r

single_coef %>% 
  filter(!grepl("\\|", LLM)) %>% 
  select(LLM, estimate, lower = conf.low, upper = conf.high) %>% 
  mutate(
    estimate = exp(estimate),
    lower = exp(lower),
    upper = exp(upper)
  )
```

| LLM               | estimate | lower | upper |
|-------------------|----------|-------|-------|
| Claude Sonnet 5.5 | 0.707    | 0.173 | 2.69  |
| Gemini 4 Neon     | 1.53     | 0.322 | 8.43  |

Each odds ratio compares the odds of a higher grade with those for GPT
6.2 Sol. Both 90% intervals include one, the value corresponding to
equal odds.

### Multiple Hierarchies

How does the analysis change when we incorporate the samples from every
epoch? To illustrate the structure we’d like to model, we can visualize
the variation in scores for each sample and LLM similarly to before:

``` r

are_eval %>%
  ggplot(aes(x = epoch, y = id)) +
  geom_raster(aes(fill = score), alpha = 2 / 3) +
  facet_wrap(~ LLM, ncol = 3) +
  scale_fill_brewer(palette = "Set1") +
  labs(x = "Epoch", y = NULL) +
  theme(
    legend.position = "top",
    strip.text = element_text(size = 8)
  )
```

![](analysis_files/figure-html/multiple-sample-1.png)

With `epochs = 3`, each question appears nine times: once per model in
each of three epochs. Some questions may be easier than others, so
responses to the same question can be correlated.

We add a random intercept for each question:

``` math
\log\left(\frac{Pr[Y_{i} \le k]}{1 - Pr[Y_{i} \le k]}\right) = (\theta_k - \alpha_{\ell})- (\beta_2x_{i2} + \ldots +  \beta_{p}x_{ip})
```

Here $`\alpha_{\ell}`$ is the effect of question $`\ell`$, shared across
models and epochs. We assume independent question effects with
$`\alpha_{\ell} \sim N(0, \sigma^2)`$. A larger value means that a
higher grade is more likely for that question.

A more complex estimation method is needed to solve the maximum
likelihood equations. However, the model shown above is not overly
complex and, with more than two epochs, should not be difficult to
train. We can still conduct the same inferential methods as previously
shown, and, as a bonus, we can use our estimates of the
$`\alpha_{\ell}`$ to help us understand which samples are most difficult
for the LLMs to correctly solve.

To model this structure, we first fit two models. The first is as
before, additionally incorporating the random effect `(1|id)`. Note that
the random effect is for the question ID rather than the epoch. The
second, null model does not account for the `LLM`.

``` r

multiple_mod <- clmm(score ~ LLM + (1|id), data = are_eval, Hess = TRUE)
multiple_null <- clmm(score ~ 1 + (1|id), data = are_eval, Hess = TRUE)
```

Comparing these two model fits, then, shows us the effect of
incorporating the `LLM` variable on the fit:

``` r

multiple_lrt <- anova(multiple_null, multiple_mod)

multiple_coef <- 
  multiple_mod %>% 
  tidy(conf.int = TRUE, conf.level = 0.9) %>% 
  mutate(
    LLM = gsub("LLM", "", term),
    parameter = ifelse(coef.type == "intercept", "theta", "beta")
  ) 
```

| LLM               | parameter | estimate | std.error |
|-------------------|-----------|----------|-----------|
| I\|P              | theta     | −9.86    | 2.02      |
| P\|C              | theta     | −7.36    | 1.87      |
| Claude Sonnet 5.5 | beta      | 0.288    | 0.658     |
| Gemini 4 Neon     | beta      | 1.48     | 0.746     |

With all three epochs and a random intercept for each question, the
likelihood ratio test for the overall effect of `LLM` gives a p-value of
0.095.

Gemini 4 Neon received full credit on 81 of 87 responses, Claude Sonnet
5.5 on 76, and GPT 6.2 Sol on 75. All three models earned full credit on
every attempt for 21 of the 29 questions, so most of what we learn about
differences comes from just eight questions.

The odds ratios below compare models on the same question, with GPT 6.2
Sol as the reference. Gemini’s 90% interval lies above one, while
Claude’s includes one. These are individual comparisons, not adjusted
for multiple comparisons. The overall test falls short of the usual 5%
significance threshold, so we’d treat the apparent advantage for Gemini
as tentative.

| LLM               | estimate | lower | upper |
|-------------------|----------|-------|-------|
| Claude Sonnet 5.5 | 1.33     | 0.452 | 3.93  |
| Gemini 4 Neon     | 4.40     | 1.29  | 15.0  |

Running this evaluation across multiple epochs also allows us to ask
more interesting questions about the evaluation itself (rather than
LLMs’ performance on it alone), too. **Are some questions harder than
others?**

Since we included `(1|id)` in our model structure, the model estimates
random effects $`\widehat{\alpha}_{\ell}`$ for each question.

``` r

multiple_intercepts <- 
  ordinal::ranef(multiple_mod)$id %>%
  rownames_to_column("id") %>%
  rename(effect = `(Intercept)`) %>%
  mutate(
    # reorder the ids by the magnitude of the effect associated with them
    id = factor(id),
    id = reorder(id, effect)
  )
```

``` r

effect_range <- max(extendrange(abs(multiple_intercepts$effect)))

multiple_intercepts %>% 
  ggplot(aes(x = effect, y = id)) + 
  geom_point() +
  labs(y = NULL, x = "Random Intercept Estimate\n(incorrect <----------------> correct)") +
  lims(x = c(-effect_range, effect_range))
```

![](analysis_files/figure-html/multiple-effects-1.png)

The distribution of these is assumed to be Gaussian-like, with smaller
values indicating that a sample is more difficult. For example, the most
challenging sample was “r6-locked-binding” where, across all LLMs and
epochs, 0 of 9 scores were categorized as correct.

## Bayesian Hierarchical Models

Previously, we estimated parameters for our cumulative logit model using
maximum likelihood. We assumed an ordinal likelihood for the outcome,
and in the case where there were additional hierarchies, we assumed the
normality of random effects. Once we make these probabilistic
assumptions, we can maximize the likelihood function to determine our
estimates of the $`\widehat{\theta}`$, $`\widehat{\beta}`$, and
potentially, $`\widehat{\alpha}`$ parameters. MLE finds point estimates
of the parameters to maximize the probability that our training set
occurred.

We can use Bayesian estimation to fit the model. This technique also
uses the likelihood but blends it with prior knowledge of the
parameters. For example, we previously assumed that our random effects
for questions would be normally distributed. What if we believe that the
results of our samples would have some other distribution? For example,
if we thought a symmetric distribution was still appropriate but
suspected some samples would be abnormally easy or difficult to solve?
That might lead us to a symmetric distribution like the *t*, which has
heavier tails. Alternatively, a skewed distribution is more appropriate
if our corpus of samples was mostly easy but some were exceedingly
difficult. Bayesian estimation could facilitate such assumptions.

It also lets us make more natural and straightforward statements
regarding our parameters. Instead of the convoluted interpretation for
confidence intervals, Bayesian methods allow us to create simple and
direct probabilistic statements regarding any function of one or more
parameters.

The downside to using these models is that they are more numerically
complex and computationally demanding. Unlike maximum likelihood
estimation, we are not seeking to solve for a specific parameter
estimate but a multivariate distribution of estimates. Additionally, the
diagnostic tools to understand if the training algorithm has converged
are not trivial.

We fit the same cumulative logit model with a random intercept for each
question. We specify a Student’s t prior with one degree of freedom,
centered at zero with scale one, for the thresholds and use the brms
defaults for the other parameters.

We run 10 Markov chains in parallel for 10,000 iterations each. The
first half of each chain is warmup, leaving 50,000 draws to summarize
the posterior.

``` r

multiple_bayes <-
  brm(
    score ~ LLM + (1|id),
    data = are_eval,
    family = cumulative(link = "logit", threshold = "flexible"),
    prior = c(set_prior(prior = "student_t(1, 0, 1)", class = "Intercept")),
    chains = 10,
    iter = 10000,
    cores = 10,
    seed = 410
  )
```

Formatting the results:

``` r

set.seed(280)

all_post <- as_draws_df(multiple_bayes)

bayes_regression_param <- 
  all_post %>%
  select(contains("b_LLM")) %>% 
  pivot_longer(
    cols = c(everything()),
    names_to = "param_name",
    values_to = "value"
  ) %>% 
  mutate(
    LLM = leaders$LLM[match(param_name, paste0("b_LLM", gsub(" ", "", leaders$LLM)))]
  )

bayes_reg_summary <- 
  bayes_regression_param %>% 
  summarize(
    mean = mean(value),
    lower = quantile(value, 0.05),
    upper = quantile(value, 0.95),
    mean_odds = mean(exp(value)),
    lower_odds = quantile(exp(value), 0.05),
    upper_odds = quantile(exp(value), 0.95),
    .by = c(LLM)
  )
```

The model results in fitted distributions for each parameter (rather
than a single estimated value). The posterior distributions of our
regression model parameters can be visualized:

``` r

example_llm <- bayes_reg_summary$LLM[1]
near_zero <- mean(abs(bayes_regression_param$value[bayes_regression_param$LLM == example_llm]) < 0.05) * 100

bayes_regression_param %>% 
  ggplot(aes(x = value)) + 
  geom_vline(xintercept = 0, lty = 2, col = "red") +
  geom_density(aes(col = LLM), linewidth = 1, alpha = 1 / 2) +
  labs(x = expression(hat(beta))) +
  theme(legend.position = "top") + 
  scale_color_brewer(palette = "Set2")
```

![](analysis_files/figure-html/posterior-1.png)

Each curve shows the posterior distribution of a log odds ratio relative
to GPT 6.2 Sol. Values to the right of zero favor the model named in the
legend.

For example, 5.75% of the posterior draws for Claude Sonnet 5.5 fall
within $`\pm 0.05`$ of zero on the log-odds scale.

We can quantify the posteriors using standard summary statistics:

``` r

bayes_reg_summary
```

[TABLE]

The percentile columns are credible intervals which allow us to make
statements such as:

> Under this model, the odds ratio for a higher grade with Claude Sonnet
> 5.5 compared with GPT 6.2 Sol has a 90% posterior probability of
> falling between 0.474 and 3.64.

Claude’s interval spans one, so the posterior leaves room for either
model to do better. Gemini’s interval lies above one, favoring Gemini
over GPT, but the interval is wide. The size of that advantage is
uncertain.

Additionally, the model produces posterior distributions for each of the
random effects. We can repeat our earlier analysis to rank the
difficulty of each sample along with 90% credible intervals to aid
interpretability:

``` r

bayes_intercepts <- 
  all_post %>%
  select(contains("r_id")) %>%
  pivot_longer(
    cols = c(everything()),
    names_to = "sample",
    values_to = "value"
  ) %>%
  summarize(
    mean = mean(value),
    lower = quantile(value, prob = 0.05),
    upper = quantile(value, prob = 0.95),
    .by = c(sample)
  ) %>%
  mutate(
    id = gsub(",Intercept]", "", sample, fixed = TRUE),
    id = gsub("r_id[", "", id, fixed = TRUE),
    id = factor(id)
  ) %>%
  arrange(id) %>% 
  inner_join(
    are_eval %>% distinct(id), by = "id"
  ) %>% 
  mutate(
    id = as.character(id),
    id = reorder(id, mean)
  )

bayes_effect_range <- 
  bayes_intercepts %>% 
  select(lower, upper) %>% 
  unlist() %>% 
  abs() %>% 
  extendrange() %>% 
  max()

bayes_intercepts %>% 
  ggplot(aes(y = id)) +
  geom_point(aes(x = mean)) +
  geom_errorbar(aes(xmin = lower, xmax = upper), width = 1 / 2) +
  labs(y = NULL, x = "Random Intercept Estimate\n(incorrect <----------------> correct)") +
  lims(x = c(-bayes_effect_range, bayes_effect_range))
```

![](analysis_files/figure-html/bayes-effects-1.png)

## Extendability

Using a statistical regression model for the qualitative scores enables
a significant amount of flexibility that makes it robust to experimental
design changes. Adding new LLMs is trivial since the model has no
specific limit for regression parameters. Additionally, we may need to
analyze other systematic effects in the data, such as:

- Comparing various system prompts
- Evaluating multiple versions or parameter settings of a given LLM.

and so on. We can also add quantitative covariates, such as the allowed
number of characters on the LLM response to queries.

In particular, the Bayesian approach has more flexibility in terms of
how (and how many) random effects are required to accommodate the data
hierarchies in the experimental design.
