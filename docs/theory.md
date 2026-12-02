# Theory and implementation scope

HydroForge separates uncertainty descriptions, finite sampling designs, model
mapping, and simulation. The library produces scenarios and forwards them to
the caller's model/backend; it does not, by sampling alone, establish that a
model is calibrated, that an estimator is accurate, or that a sensitivity
index has been computed.

## Parameter domains and quantile transformations

The public parameter domains are:

- **Numerical**: continuous-valued numerical parameters.
- **Discrete**: integer-valued parameters.
- **Categorical**: labels with no implied numeric order.
- **Binary**: two-state parameters.

`ParameterType.UNDEFINED` is a type-inference sentinel, not a sampled domain.
The specification can declare a type. When a type must be inferred, HydroForge
uses an informative uncertainty/distribution domain first and the nominal
value as a fallback; a conflicting explicit type is rejected. A categorical
label is not converted to an arbitrary number to make it fit a numerical
sampler.

Unit-space designs provide values \(u_j\in[0,1]\). For a parameter with
cumulative distribution function \(F_j\), its quantile mapping is
\(x_j=F_j^{-1}(u_j)\). In the parameter API, the unit coordinate is passed
through the configured uncertainty transform around the nominal value. For
example, an additive transform applies a sampled offset to that nominal value.
Non-stochastic parameters remain fixed; discrete transforms map intervals of
unit space to the same value and therefore can produce ties.

For a Gaussian-copula dependence group, the implementation uses

$$
Z\sim\mathcal{N}(0,R),\qquad U_j=\Phi(Z_j),\qquad X_j=F_j^{-1}(U_j),
$$

where \(R\) is the supplied latent-normal correlation matrix. It is not, in
general, the Pearson or rank-correlation matrix of the transformed values.
Supported group members are continuous numerical, ordered discrete, and
binary parameters. Nominal categorical parameters are unsupported. For
discrete/binary marginals, several latent values can map to the same state.
For a bivariate Gaussian copula with non-degenerate pairwise latent
correlation \(|\rho|<1\), the asymptotic upper and lower tail-dependence
coefficients are both zero. The degenerate boundary \(\rho=1\) is an exception:
the two uniform variables coincide and both coefficients are one. See
[Nelsen (2006)](references.md#dependence-and-copula-background). See the
[sampling guide](sampling-strategies.md) for matrix validation and the exact
supported combinations.

## Model uncertainty and measurement uncertainty

Model/input uncertainty is represented by named parameter definitions. A
sampler draws those parameter values, and a backend mapper applies supported
values to the model. The mapping is explicit: a parameter definition does not
by itself identify a pipe, node, or backend-specific property.

Measurement uncertainty is represented separately by sensor definitions and
generic sensor models such as random noise, offset, drift, dead band, and
saturation. The mapper selects which result columns are measured. Measurement
processing is applied to simulation outputs; it does not change the simulated
hydraulic state. Raw and measured outputs are kept separately by the current
simulation-result interface.

The user must keep units consistent across nominal values, uncertainty
distributions, sensor settings, model properties, and result quantities.
HydroForge does not perform unit conversion. Neither parameter sampling nor
sensor models constitute model calibration or an observation likelihood.

## Design, attribution, calibration, and estimator uncertainty

These are separate tasks:

1. **Sampling design** chooses input realizations to run through a model.
2. **Sensitivity attribution** defines how output variation is attributed to
   inputs and needs an estimator/design compatible with the input-dependence
   assumptions.
3. **Calibration** estimates model parameters from observations using a
   likelihood or other fitting criterion.
4. **Estimator uncertainty** describes finite-run uncertainty in an estimated
   mean, probability, quantile, or attribution.

HydroForge implements sampling and model mapping, not a calibration workflow or
sensitivity-index estimator. Its generic `SobolSampler` creates scrambled
Sobol quasi-Monte Carlo points; it is not a Saltelli design and does not
compute Sobol indices. Classical Sobol variance decompositions assume
independent inputs. For dependent inputs, an attribution estimand designed for
dependence, such as a Shapley effect, may be appropriate, but that analysis is
external to HydroForge.

For IID Monte Carlo samples \(Y_1,\ldots,Y_N\) from a target distribution, the
sample mean

$$
\bar{Y}=\frac{1}{N}\sum_{i=1}^{N}Y_i
$$

is unbiased for \(\mathbb{E}[Y]\). If the samples are independent and
identically distributed and \(Y\) has finite variance, the estimated standard
error is \(s_Y/\sqrt{N}\), where \(s_Y\) is the sample standard deviation.
These assumptions do not apply automatically to arbitrary weighted, nested,
stratified, or single-sequence QMC designs.

For an event \(A\), the IID indicator estimator is

$$
\hat{p}=\frac{1}{N}\sum_{i=1}^{N}\mathbf{1}\{Y_i\in A\}.
$$

Under IID sampling, its variance is \(p(1-p)/N\). A zero event count does not
prove that \(p=0\). Rare events can be poorly resolved by direct Monte Carlo
under a limited run budget.

For a finite mixture with branches \(b\), branch probabilities \(p_b\), and
conditional means \(\mu_b=\mathbb{E}[Y\mid b]\), the target is

$$
\mu=\sum_b p_b\mu_b.
$$

With independent conditional samples \(Y_{b,1},\ldots,Y_{b,n_b}\) in each
represented branch, the branch-stratified estimator is

$$
\hat{\mu}_{\mathrm{strat}}
=\sum_b p_b\bar{Y}_b,\qquad
\bar{Y}_b=\frac{1}{n_b}\sum_{i=1}^{n_b}Y_{b,i}.
$$

Its design weights are \(p_b/n_b\). If the conditional variances are finite,
and branch samples are independent, its variance is
\(\sum_b p_b^2\sigma_b^2/n_b\); estimating that variance requires the
within-branch sample variances and positive allocation to the branches included
in the target. HydroForge emits scenario weights but does not calculate this
variance or a confidence interval.

## Replay and provenance

The built-in samplers use local random generators. A `SamplingPlan` records the
requested and effective seed, design name/options, specification schema and
parameter names, dependence/branch configuration, and relevant library
versions. If the seed is `None`, the effective seed in scenario metadata can
be supplied to replay values under the same specification, design, count, and
dependency versions. Exact replay across changed libraries or platforms is
not promised. Scenario IDs are UUID-based by default; use the public
deterministic ID generator when stable IDs are needed.

The static custom-design protocol accepts a user-written, non-adaptive design
that yields complete `Scenario` values with weights and reproducibility
metadata. It does not import plugin code from serialized specifications or
provide an adaptive simulator-feedback loop. For adaptive methods, the caller
must own the outer loop, estimator, and provenance.

See the [sampling guide](sampling-strategies.md) for implementation details
and the [how-to recipes](how-to.md) for objective-specific workflows and
limitations.
