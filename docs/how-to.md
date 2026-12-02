# How-to: choose a design for your objective

Sampling design, estimand, and estimator are separate decisions. The recipes
below show implemented workflows and their assumptions; none gives a universal
sample count or an accuracy ranking. Keep model-input uncertainty separate
from [measurement uncertainty](theory.md#model-uncertainty-and-measurement-uncertainty).

## Before choosing a design

`SamplingPlan` currently accepts `SamplingStrategy.MONTE_CARLO` and
`SamplingStrategy.SOBOL`. Both can use supported schema 3.0 Gaussian-copula
groups and finite scenario branches. Finite branches can use IID selection or
explicit branch-stratified counts with either base design. Unsupported
combinations fail validation rather than being silently reinterpreted.

The direct sampler APIs additionally provide independent Monte Carlo, Latin
hypercube, scrambled Sobol, and Halton designs. LHS with Gaussian-copula
dependence is unsupported. The generic `SobolSampler` is an exact-count
scrambled QMC sequence, not a Saltelli sensitivity design. `MixedStrategySampler`
joins disjoint child groups by row and gives no general whole-design,
independence, or low-discrepancy guarantee. Read the
[sampling guide](sampling-strategies.md) before using callback-based
conditional/nested samplers, `StratifiedSampler`, scenario trees, or the
deprecated `GibbsSampler`.

In all recipes, a *run budget* is the number of model evaluations you can
afford. Choose it from computational cost and decision needs, then report it;
HydroForge does not select a budget or provide automatic stopping rules.

## Estimate an expected output

**Objective.** Estimate \(\mu=\mathbb{E}[Y]\) under a specified joint input
distribution.

**Assumptions.** For the usual IID sample-mean interpretation, scenarios must
be independent draws from the target law and \(Y\) must have finite variance.
The estimated standard error \(s_Y/\sqrt{N}\) is justified under these
assumptions; it is not an automatic property of an arbitrary design.

**Workflow.** Define the uncertainty distribution, choose Monte Carlo for an
IID design, run the model for each scenario, and compute the sample mean.
`SamplingPlan` records design provenance. For a finite scenario mixture, use
the branch-specific recipe below and its emitted weights.

**Budget.** Allocate a finite number \(N\) of evaluations based on available
resources. If you use a pilot to estimate variability or execution cost,
record whether those pilot runs are included in the final estimator.

**Interpretation.** The mean is conditional on the specified model and input
law. Report the estimator, \(N\), seed/effective seed, units, and any standard
error assumptions. A mean is not a calibration result.

**Limitations.** Heavy-tailed outputs with infinite variance invalidate the
usual standard-error formula. A single scrambled Sobol design is not IID; use
independently seeded scrambles for a replication-based assessment rather than
an IID interval for one QMC sequence.

Minimal design setup:

```python
from hydroforge.sampling import SamplingPlan, SamplingStrategy

plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=42)
scenarios = list(plan.generate(specification, n=budget))
```

`budget` is a positive integer chosen by the caller. The plan generates
scenarios; it does not run the model or calculate the output mean.

## Estimate a quantile or a tail probability

**Objective.** Estimate an output quantile \(q_\alpha\), or the probability of
exceeding a chosen threshold \(c\).

**Assumptions.** The empirical output distribution represents the target input
law. For an IID threshold estimate, the indicator observations are IID
Bernoulli variables. Quantile uncertainty depends on the density and
regularity near the target quantile; it is not summarized by the mean's
standard-error formula.

**Workflow.** Generate scenarios from the target law, run the model, then
calculate the quantile or event indicator with a separately selected
statistical estimator. For IID Monte Carlo,

$$
\hat{p}_c=\frac{1}{N}\sum_{i=1}^{N}\mathbf{1}\{Y_i>c\}.
$$

For weighted designs, use a weighted estimator consistent with the design
weights and target. HydroForge emits scenario weights but does not implement a
general weighted quantile or tail estimator.

**Budget.** Spend evaluations where they can inform the target tail. Record the
number of observations at or beyond the threshold, not only the total number
of runs. Do not select a universal \(N\) from this guide.

**Interpretation.** State the quantile convention or threshold, the estimator,
and design assumptions. Under IID sampling, the event estimator has variance
\(p_c(1-p_c)/N\). This formula is not a confidence interval for weighted or
single-sequence QMC output.

**Limitations.** If the empirical tail contains few observations, the result
can be highly uncertain. Zero observed exceedances does not establish zero
event probability. A quantile or exceedance estimate does not explain which
inputs drive the tail.

## Estimate a rare-event probability under a constrained budget

**Objective.** Estimate \(P(Y\in A)\) for an event \(A\) that may occur
infrequently.

**Assumptions.** Direct Monte Carlo uses the target input law and the event
indicator. The binomial estimator and variance formula in
[theory](theory.md#design-attribution-calibration-and-estimator-uncertainty)
require IID scenarios. Importance sampling and subset simulation require their
own valid proposal/weighting or conditional-sampling assumptions.

**Workflow.** Start by defining the event precisely. Under a small budget,
direct Monte Carlo remains an honest baseline, but inspect the hit count.
If the event is a known finite branch in schema 3.0, use explicit stratified
branch counts and the branch-mixture estimator below. For other rare-event
methods, implement and validate the design/estimator externally; the static
custom-sampling protocol can pass a user-generated fixed design into HydroForge
but does not implement or validate importance sampling, subset simulation, or
adaptive proposals.

**Budget.** For an explicit branch mixture, reserve positive counts for every
positive-probability branch included in the target. For other rare events,
choose runs based on event structure, model cost, and the estimator's
requirements. There is no universal threshold or count that makes a rare event
resolved.

**Interpretation.** Report the event definition, observed hits, target law,
design weights, estimator, and uncertainty method. A zero-hit direct Monte
Carlo result is an upper-resolution limitation, not evidence that the event is
impossible.

**Limitations.** HydroForge does not adapt proposals based on previous
simulation outputs, compute rare-event uncertainty intervals, or provide an
automatic stopping rule.

## Estimate a mean for finite scenario branches

Let branch \(b\) have probability \(p_b\), conditional output mean
\(\mu_b=\mathbb{E}[Y\mid b]\), and conditional sample mean
\(\bar{Y}_b\). The target mixture mean and stratified estimator are

$$
\mu=\sum_b p_b\mu_b,\qquad
\hat{\mu}_{\mathrm{strat}}=\sum_b p_b\bar{Y}_b.
$$

HydroForge assigns each realization in branch \(b\) the design weight
\(p_b/n_b\). For independently sampled branches with finite conditional
variances, the estimator variance is
\(\sum_b p_b^2\sigma_b^2/n_b\). The library emits weights but does not calculate
this variance.

**Objective.** Estimate an expectation over the declared finite mixture,
possibly ensuring representation of a low-probability branch.

**Assumptions.** Branch probabilities sum to one; within each branch, generated
scenarios follow that branch's conditional law. The variance expression
additionally assumes independent branch samples and finite conditional
variances.

**Workflow.** Define branch probabilities, fixed values, and any conditional
marginal overrides in the specification. Use
`SamplingPlan.generate(..., branch_allocation="stratified",
branch_counts=counts)` for explicit counts. By default,
`complete_mixture=True` rejects a zero allocation to any positive-probability
branch. Use IID allocation when random branch selection itself is intended;
each IID scenario then has weight \(1/N\).

**Budget.** Choose integer counts \(n_b\) within the total model-run budget.
The code does not choose an allocation or promise optimality. Document
counts, weights, and why that allocation matches the study objective.

**Interpretation.** For IID mixture sampling, \(\bar{Y}\) estimates the mixture
mean under IID draws. For branch-stratified sampling, use
\(\sum_b p_b\bar{Y}_b\), not the unweighted mean of all runs when counts vary.
With a finite IID run, a low-probability branch may not appear even though the
estimator is unbiased under its sampling assumptions.

**Limitations.** Design weights alone are not a variance estimate or interval.
The incomplete-mixture option can omit positive-probability branches; estimates
that omit such a branch do not represent the full declared mixture.

## Sample dependent inputs

**Objective.** Generate model inputs with a specified Gaussian-copula
dependence structure.

**Assumptions.** The matrix specifies latent-normal correlations; the
transformed observed correlation may differ, especially for discrete
marginals. Group members must use supported continuous, ordered-discrete, or
binary domains. The model's units and marginal distributions must be
meaningful to the caller.

**Workflow.** Define disjoint schema 3.0 dependence groups with valid
correlation matrices, then use a Monte Carlo or scrambled Sobol
`SamplingPlan`. Inspect emitted provenance and, when needed, diagnose
transformed-scale association separately.

**Budget.** Select the run count from the downstream estimator and compute
budget. For QMC, keep power-of-two design properties in mind; HydroForge returns
the requested count and warns when it is not a power of two. Do not read this
warning as an accuracy guarantee.

**Interpretation.** Report both the specified latent matrix and the observed
sample diagnostics. Discrete transforms can cause ties. The underlying
Gaussian copula has zero asymptotic upper and lower tail-dependence
coefficients for a non-degenerate pair with \(|\rho|<1\). At the degenerate
boundary \(\rho=1\), the pair is identical and has tail-dependence coefficients
of one; see
[Nelsen (2006)](references.md#dependence-and-copula-background).

**Limitations.** Nominal categorical dependence and LHS-plus-copula are
unsupported. Other copulas and rank-reordering methods require a custom
design/estimator; HydroForge does not guarantee their statistical validity.

## Plan later sensitivity analysis without claiming indices

**Objective.** Prepare model evaluations for a later sensitivity study.

**Assumptions.** First select the estimand and estimator. Classical Sobol
variance indices assume independent inputs; dependent inputs require an
attribution method with an appropriate dependence-aware estimand. Sensitivity
attribution is not the same as a global input design.

**Workflow.** Define the output of interest and input law, choose a design
compatible with the intended estimator, and retain scenario provenance and
model outputs. For classical Saltelli estimators, use a Saltelli design and
matching estimator from an appropriate external tool; HydroForge's
`SobolSampler` does not generate that design or calculate indices. For
dependent inputs, select and validate a dependence-aware method before
sampling.

**Budget.** Derive the budget from the chosen estimator, model cost, and
analysis plan. Do not infer a sensitivity budget from a generic number of
scenarios or the sample count in an example.

**Interpretation.** A generated design is not a sensitivity result. Report the
estimator and its assumptions separately from the design.

**Limitations.** HydroForge does not compute sensitivity indices. A single
scrambled Sobol sequence also does not provide an IID standard error; use
independent scrambles if replication-based QMC uncertainty is part of the
external estimator.

## Calibrate a model from observations

**Objective.** Estimate model parameters from measured data.

**Assumptions.** Calibration requires an observation model and a specified
fitting criterion, such as a likelihood or loss, along with assumptions about
measurement error and model adequacy.

**Workflow.** HydroForge can represent uncertain model parameters, map them to
supported model properties, and process selected sensor outputs. Use a
separate calibration package or caller-owned optimizer/inference procedure to
compare predictions with observations; document the objective and pass
calibrated values back explicitly.

**Budget.** Follow the external optimizer or inference method's evaluation
requirements. HydroForge does not prescribe an evaluation count or stopping
rule.

**Interpretation.** Calibration estimates depend on observations, the
observation model, priors or constraints, and the chosen objective. Do not
interpret a prior/uncertainty sample or an output mean as a calibrated
parameter.

**Limitations.** HydroForge has no calibration, posterior inference, or
observation-likelihood API.

## Use a custom or external adaptive method

**Objective.** Use a design not provided by the built-in samplers, or a method
that chooses new inputs based on prior simulator outputs.

**Assumptions.** The caller is responsible for a valid design, weights,
reproducibility metadata, estimator, and any adaptive decision rule.

**Workflow.** For a static design, implement the public
`StaticSamplingDesign` protocol and consume its complete `Scenario` values
through `StaticSamplingPlan` or `consume_static_design`. For output-driven
adaptation, orchestrate an external loop: propose inputs, map/run them, retain
results and provenance, and decide the next inputs with the external method.
See the [static custom sampler example](https://github.com/tomjanus/HydroForge/blob/main/examples/sampling/ex5_static_custom_sampler.py).

**Budget.** Keep an explicit evaluation ledger, including pilot/adaptive runs
and retries, and apply stopping rules from the external method.

**Interpretation.** Explain how custom weights map to the target estimand and
how adaptive selection affects uncertainty estimates. HydroForge preserves
scenario metadata; it does not certify external statistical procedures.

**Limitations.** The protocol is static and programmatic. It does not import
user code from a specification, implement plugins, or provide a
simulation-feedback callback.
