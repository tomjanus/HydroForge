# Sampling strategies, dependence, and objective-specific guidance

This guide explains the sampling designs available in HydroForge, their actual
implementation behavior, and the limits that apply when interpreting their
results. It complements
[uncertainty-to-simulation.md](uncertainty-to-simulation.md) and is linked from
the [Sphinx documentation index](index.md).

The guide describes the current code in `src/hydroforge/sampling/`. It does not
rank strategies universally. Suitability depends on the quantity of interest,
estimator, marginal distributions, dependence model, dimension, and model-run
budget.

## 1. Scope and separation of concerns

Three layers remain separate:

- The uncertainty specification describes uncertain quantities and their joint
  probability model.
- A sampler describes how to generate a finite design from that model.
- A backend mapper translates generic parameter values into simulator-specific
  model properties.

Sampler choice, sample count, and seed are not stored in the uncertainty
specification. Runtime designs are created with `SamplingPlan` or with direct
sampler constructors.

Stage 4 adds version 3.0 dependence and scenario sections to the specification.
Versions 1.0 and 2.0 continue to load, documents without a dependence section
retain independent marginal behavior, and canonical saves use version 3.0.

## 2. Independent sampling designs

HydroForge provides four built-in independent designs: Monte Carlo, Latin
Hypercube, scrambled Sobol, and Halton. `SamplingPlan` supports Monte Carlo and
scrambled Sobol. Latin Hypercube and Halton are direct sampler APIs
(`LatinHypercubeSampler` and `HaltonSampler`) and can also be used through
`MixedStrategySampler`.

### Monte Carlo

`MonteCarloSampler` draws each parameter independently from its marginal
distribution using a local NumPy generator. `SamplingPlan` with
`SamplingStrategy.MONTE_CARLO` uses the same independent marginal draws, and
adds dependence and scenario handling when the specification defines them.

Use Monte Carlo as a baseline for arbitrary supported marginals. Under standard
finite-variance assumptions, mean-estimator uncertainty decreases at the usual
`N^-1/2` rate.

Limitations:

- Random designs can leave regions of the input space sparsely represented.
- Convergence can require many model runs when the model is expensive.
- A seed makes the design reproducible; it does not create dependence between
  parameters.

### Latin Hypercube Sampling

`LatinHypercubeSampler` uses SALib to generate a Latin hypercube in
`[0, 1]^d`, then transforms each unit value through
`Parameter.sample_with_rng(rng, u=u)`. LHS stratifies each unit-space marginal.

LHS remains available for independent inputs only. Discrete transforms can
create ties, and LHS does not automatically provide a valid correlated design.
LHS plus the Gaussian copula is unsupported in this release because the
transformation does not preserve the ordinary LHS marginal-stratum property and
no correlation-adjusted LHS algorithm has been selected.

### Scrambled Sobol QMC

`SobolSampler` and `SamplingPlan(strategy=SamplingStrategy.SOBOL)` generate
exactly the requested number of points from a scrambled Sobol sequence using
`scipy.stats.qmc.Sobol`. The sampler is a generic quasi-Monte Carlo design
generator. It does not construct a Saltelli sensitivity design and does not
compute sensitivity indices. Any sensitivity-specific design or estimator,
including Saltelli row expansion and index computation, is separate from
`SobolSampler` and is not produced by it.

Behavior to note:

- The design is scrambled and seeded through a local NumPy generator.
- If `n` is not a power of two, HydroForge returns the requested count and
  warns that balance properties may degrade.
- `calc_second_order=True` is rejected. `calc_second_order=False` and an unset
  value are accepted; an explicit `calc_second_order` argument emits a
  deprecation warning.
- `skip_values` is an explicit offset into the sequence. It is applied with
  `fast_forward` and emits a warning.
- The corrected sampler does not reproduce values from the older truncated
  SALib design.

Powers of two retain the sequence's balance properties best. QMC performance
depends on the output integrand and effective dimension; it is not guaranteed
to outperform Monte Carlo.

### Halton

`HaltonSampler` implements the radical-inverse construction with a fixed list
of prime bases `[2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47]`.
It supports up to 15 dimensions unless custom primes are supplied. The
constructor accepts `seed` for composability, but the seed does not alter the
deterministic sequence and `HaltonSampler` emits no `effective_seed` metadata.
Each unit value is transformed with
`Parameter.sample_from_unit(u)`.

`skip_values` offsets the starting index. The sequence is deterministic and
reproducible for the same parameters, count, and offset.

## 3. Dependent sampling with a Gaussian copula

Version 3.0 dependence groups define joint sampling through a Gaussian copula.
The transformation is:

`Z ~ Normal(0, R)`, `U_j = Phi(Z_j)`, `X_j = F_j^-1(U_j)`

Here `R` is the specified latent Gaussian correlation matrix. For continuous
marginals, the transform preserves each specified marginal distribution. For
ordered discrete and binary marginals, the quantile transform preserves their
marginal probabilities, but maps intervals of latent values to the same observed
category. Discrete margins therefore create ties.

Latent correlation semantics:

- Entries of `R` are latent normal correlations, not observed Pearson or rank
  correlations in the transformed values.
- Discrete margins change attainable observed associations.
- For a bivariate Gaussian copula with non-degenerate pairwise latent
  correlation \(|\rho|<1\), both asymptotic upper and lower tail-dependence
  coefficients are zero. At the degenerate boundary \(\rho=1\), the two
  uniform variables coincide and both coefficients are one. See
  [Nelsen (2006)](references.md#dependence-and-copula-background).
- The matrix separates dependence from the specified univariate marginals.

Supported marginal types in a dependence group:

- continuous or numerical parameters;
- ordered discrete parameters;
- binary parameters.

Nominal categorical parameters are not supported in dependence groups. They are
handled through explicit finite scenario branches, not by assigning arbitrary
numeric codes to categories.

Dependence groups are named and disjoint. Parameters outside a group, and
separate groups, are independent conditional on the selected scenario. Each
group uses a finite, symmetric, unit-diagonal, positive-semidefinite latent
correlation matrix. Matrices are validated with a dimension-scaled tolerance
`100 * eps * d * max(1, ||R||_2)`. Invalid matrices are rejected; they are
not projected or silently repaired.

Within scenario branches, the same dependence group and matrix apply. Branches
may override group-member marginals, but may not fix a group member or change
its group. Fixed values are permitted for parameters outside dependence groups.

## 4. Scenario-conditioned sampling

A scenario branch is a finite alternative with an explicit probability. It may
provide deterministic values and, or, conditional marginal overrides. A
conditional marginal replaces the global marginal for a named parameter within
that branch and does not change backend mapping. Scenario branches are distinct
from scenario trees, conditional callbacks, and nested Monte Carlo.

Branch probabilities must sum to one within the same scaled floating point
tolerance used for matrices.

Two allocation modes are supported:

1. IID mixture mode samples a branch according to its declared probability.
   Equal weights `1 / N` give an unbiased sample-average estimator when
   within-branch draws are IID from the declared conditional laws. A finite run
   may omit a low-probability branch.
2. Branch-stratified mode uses explicit `n(branch)` allocations and emits weight
   `p(branch) / n(branch)` for each realization in that branch. The weights sum
   to one when every positive-probability branch receives at least one run. The
   weighted sample average targets the mixture expectation when each conditional
   sample average is appropriate for its branch. The design weights do not by
   themselves provide a variance estimate or guarantee for every estimator.

When `complete_mixture` is true, a positive-probability branch with zero
allocation is rejected.

Supported strategy combinations in `SamplingPlan`:

- Monte Carlo and scrambled Sobol base designs with copula dependence.
- Conditional scenarios with either Monte Carlo or Sobol, in IID or stratified
  allocation.
- Mixed strategy groups with disjoint parameters; a dependence group may not be
  split across child groups.

Unsupported combinations:

- LHS with the Gaussian copula.
- Classical Saltelli or Sobol sensitivity designs from the generic
  `SobolSampler`.
- Splitting a dependence group across `MixedStrategySampler` groups.
- General nested conditional sampling and nested expectation estimation.
- Adaptive designs that require prior simulator outputs inside the static
  sampler protocol.

## 5. Actual behavior of legacy and composite samplers

The following descriptions reflect the implementation, not the method names.

### ConditionalMonteCarloSampler

This sampler samples parameters in user-defined layers. A `condition_func`
may return values that are used as direct overrides for named parameters in a
layer. It does not sample a conditional marginal itself, and arbitrary
callables are not serializable. It is a programmatic callback-based override
mechanism, not a serialized conditional-marginal sampler.

### NestedMonteCarloSampler

Outer parameters are sampled independently for each outer realization. A child
sampler is created with a derived seed and draws inner parameters independently.
Inner parameters are not conditioned on outer values beyond being combined in
the same scenario. The sampler does not implement a general conditional inner
distribution or a nested expectation estimator. `n` is the number of outer
samples; total generated scenarios are `n * n_inner`.

### StratifiedSampler

Strata bound existing marginals through their CDFs. For a bounded parameter,
sampling uses `F^-1(F(L) + u(F(U) - F(L)))`. The stratum `weight` controls
how runs are allocated, not the probability mass of a stratum or an estimator
weight. Unbounded parameters retain their original distributions.

Because `Scenario` has no `unit_values` field, bounded coordinates do not use
the base sampler's unit-space design. The implementation falls back to
independent uniform draws for those coordinates. CDFs are available for
numerical parameters with no uncertainty, additive uncertainty, and
multiplicative uncertainty. They are not available for categorical parameters or
bias uncertainty.

### ScenarioTreeSampler

This sampler traverses user-created finite paths. Each leaf path becomes one
scenario, with path probability equal to the product of node probabilities.
If `n` is smaller than the number of paths, paths are sampled with replacement
according to normalized path probabilities. Parameters not fixed along a path
are sampled independently.

The current implementation does not validate that sibling branch probabilities
sum to one. Probability validation is the caller's responsibility.

### GibbsSampler

`GibbsSampler` is deprecated and emits a `DeprecationWarning` at construction.
It performs independent marginal resampling, not Gibbs sampling or MCMC. It
does not use conditional distributions. `n_burn_in` and `n_thin` only cause
independent draws to be discarded. `initial_values` do not condition later
draws. Use `MonteCarloSampler` for independent marginal draws.

### MixedStrategySampler

Each parameter group receives its own design, and rows are joined by position.
The result has no general whole-design, independence, or low-discrepancy
guarantee. The `dependence_groups` argument validates that declared dependence
groups are not split across child groups, but does not apply correlation or
change generated values. Parameters must be disjoint across groups.

## 6. Seeds, provenance, and replay

Seeded samplers use local NumPy generators and do not alter NumPy's global RNG
state. If `seed` is omitted, the root creates an entropy-derived effective
seed and records it in scenario metadata as `effective_seed`. Pass that value as
`seed` with the same configuration to replay the run.

Composite samplers derive deterministic child seeds and record them in scenario
metadata. Scenario IDs are UUIDs by default and are not part of the replay
guarantee. Use `DeterministicHashGenerator` when stable IDs are required.

`SamplingPlan` records provenance containing:

- sampler and strategy names;
- options;
- requested and effective seeds;
- schema version, parameter names, and dependence group names;
- branch allocation mode, branch names, probabilities, counts, and weights;
  ``weight`` is the per-realization scenario weight for a branch
  (stratified: ``probability / count``; IID: ``1 / N`` total realizations),
  or ``null`` when a branch has no allocated realizations;
- NumPy, SciPy, and HydroForge versions.

Exact replay means the same ordered sampled values, weights, and provenance
under the same specification, sampler options, requested count, effective seed,
and relevant dependency versions. A run started with `seed=None` records its
effective entropy-derived seed for replay.

Exact bitwise replay across dependency versions or platforms is not promised.
Halton's seed is accepted for composability but does not alter its deterministic
sequence; `HaltonSampler` does not emit `effective_seed` metadata (its generated
`Scenario.metadata` is `None`).

## 7. Objective-specific budget guidance

No strategy has a universal minimum sample count. Adequacy depends on
representativeness, sample size, population variability, and desired precision.

Guidance by objective:

- For IID Monte Carlo estimates of means, report standard errors or confidence
  intervals only under stated assumptions, including finite variance.
- For probabilities of rare events, ordinary Monte Carlo may produce few or no
  event realizations. Importance sampling, subset simulation, and reliability
  methods are examples for custom workflows, not Stage 4 implementations.
- For quantiles and tail outputs, uncertainty depends on tail probability and
  distribution shape. Do not infer adequacy from a fixed run count.
- For randomized QMC, use independent scrambles to assess run-to-run
  variability. Do not apply IID confidence intervals to a single deterministic
  sequence.
- For branch-stratified designs, use emitted design weights when estimating a
  mixture expectation. The design weights do not by themselves provide an
  uncertainty interval.
- Automated stopping rules are not provided in Stage 4.

## 8. Sensitivity design versus sensitivity attribution

Generating a design is not sensitivity analysis. Stage 4 generates designs that
may be used for later analysis, but does not compute sensitivity indices.

Classical Sobol variance decompositions rely on independent inputs. With
dependent inputs, attribution questions need a method whose estimand and
dependence assumptions are appropriate, such as Shapley effects. The generic
`SobolSampler` is not a Saltelli design and should not be described as
performing sensitivity analysis by itself.

## 9. Adapters, custom designs, and adaptive loops

The Gaussian copula and finite scenario definitions are simulator-independent.
No simulator-specific uncertainty specification or backend change is needed.
The backend mapper converts generic parameter values to supported simulator
properties and rejects unmapped or invalid values.

Use the static sampler protocol for methods outside built-in scope, including
non-Gaussian or vine copulas, importance or rare-event sampling, and
specialized experimental designs. The protocol yields `Scenario` values with a
complete parameter-value mapping, a typed design weight, and reproducibility
metadata. User code is responsible for the statistical validity of custom
designs. HydroForge does not load custom code from a serialized specification.

Methods that need simulation outputs to choose subsequent inputs require an
external adaptive loop. The static sampler protocol does not promise that
feedback interface.

## 10. Examples

The following executable examples demonstrate the supported workflows:

- [Independent sampling](https://github.com/tomjanus/HydroForge/blob/main/examples/sampling/ex2_independent_sampling.py)
- [Gaussian copula dependence](https://github.com/tomjanus/HydroForge/blob/main/examples/sampling/ex3_gaussian_copula.py)
- [Finite conditional scenarios (pipe failure)](https://github.com/tomjanus/HydroForge/blob/main/examples/sampling/ex4_conditional_scenarios.py)
- [Static custom sampler](https://github.com/tomjanus/HydroForge/blob/main/examples/sampling/ex5_static_custom_sampler.py)

The pipe-failure example uses a generic failure state. A backend mapper must
translate those generic values into simulator-specific pipes or components.

## 11. Method sources

Established results and library contracts cited here:

- Murray, Dunson, Carin, and Lucas (2013), "Bayesian Gaussian Copula Factor
  Models for Mixed Data," *Journal of the American Statistical Association*,
  108(502), 656–665,
  [DOI 10.1080/01621459.2012.762328](https://doi.org/10.1080/01621459.2012.762328).
  Copulas separate marginal distributions from dependence; latent Gaussian
  correlation for mixed continuous and ordinal data need not equal observed
  correlation.
- Iman and Conover (1982), "A Distribution-Free Approach to Inducing Rank
  Correlation Among Input Variables," *Communications in Statistics -
  Simulation and Computation*, 11(3), 311–334,
  [DOI 10.1080/03610918208812265](https://doi.org/10.1080/03610918208812265).
  Rank reordering as a way to induce dependence while retaining sampled
  marginals.
- McKay, Beckman, and Conover (1979), "A Comparison of Three Methods for
  Selecting Values of Input Variables in the Analysis of Output from a Computer
  Code," *Technometrics*, 21(2), 239–245,
  [DOI 10.1080/00401706.1979.10489755](https://doi.org/10.1080/00401706.1979.10489755).
  Foundational LHS reference.
- Iooss and Prieur (2019), "Shapley effects for sensitivity analysis with
  correlated inputs: comparisons with Sobol’ indices, numerical estimation and
  applications," *International Journal for Uncertainty Quantification*,
  9(5), 493–514,
  [DOI 10.1615/Int.J.UncertaintyQuantification.2019028372](https://doi.org/10.1615/Int.J.UncertaintyQuantification.2019028372).
  Attribution with dependent inputs versus classical independent-input Sobol
  indices.
- NIST/SEMATECH e-Handbook, [“Choosing a Sampling Scheme”](https://www.itl.nist.gov/div898/handbook/ppc/section3/ppc332.htm)
  and [“Selecting Sample Sizes”](https://www.itl.nist.gov/div898/handbook/ppc/section3/ppc333.htm).
  Sampling plans should identify the estimand and account for precision,
  variability, randomization/stratification, cost, and practicality; sample
  sizes depend on the objective and assumptions rather than a universal count.
- [SciPy quasi-Monte Carlo guide](https://docs.scipy.org/doc/scipy/reference/stats.qmc.html).
  Discrepancy, power-of-two Sobol sample sizes, randomized replications, and
  conditions under which QMC can outperform ordinary Monte Carlo.
- [SALib Sobol sampler documentation](https://salib.readthedocs.io/en/latest/api/SALib.sample.html#SALib.sample.sobol.sample).
  Expanded Saltelli row counts and their use
  with sensitivity estimators; this identifies the HydroForge truncation problem
  that the corrected `SobolSampler` avoids by not being a Saltelli design.
