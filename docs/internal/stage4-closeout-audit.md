# Stage 4 closeout audit (internal)

This audit is excluded from Sphinx by `docs/conf.py` and is not included in
the public documentation index. **The Markdown source remains visible in the
public GitHub repository** at
[`docs/internal/stage4-closeout-audit.md`](https://github.com/tomjanus/HydroForge/blob/main/docs/internal/stage4-closeout-audit.md).
Exclusion from the rendered site is not access control.

## GitHub closeout evidence

The GitHub records were checked:

- PR [#82](https://github.com/tomjanus/HydroForge/pull/82) is merged as
  `4d2b039` (`4d2b039769ad13e7b8ee36a0a4d4aed65de2d19a`).
- Issues [#72](https://github.com/tomjanus/HydroForge/issues/72) through
  [#81](https://github.com/tomjanus/HydroForge/issues/81) are all **CLOSED**.
- The six PR checks passed: lint/type check, tests on Python 3.10, 3.11, 3.12,
  and 3.13, and package build.
- The acceptance checkboxes in the issue bodies remain unchecked. Closed
  status is therefore not evidence that the maintainers checked those boxes.
- PR review records are empty and `reviewDecision` is blank. Explicit prior
  approval of the standalone Stage 4 proposal is **NOT VERIFIED**; this audit
  does not infer that approval from the PR merge or passing checks.

## Capability traceability

| Capability / issue | Implementation and tests | Examples and user documentation | Commits | Status | Deviations / limits |
| --- | --- | --- | --- | --- | --- |
| Version 3.0 dependence and scenario definitions (#72) | `src/hydroforge/uncertainty/specification/models.py`, `src/hydroforge/uncertainty/correlation.py`; `tests/test_uncertainty_specification_validation.py`, `test_uncertainty_specification_io.py`, `test_uncertainty_specification_parameters_guarantees.py`, `test_stage4_review_regression.py` | `examples/sampling/ex3_gaussian_copula.py`, `ex4_conditional_scenarios.py`; uncertainty and sampling guides | `089bbf7`, `4d2b039` | complete | Versions 1.0/2.0 load and normalize to 3.0; nominal categorical dependence is unsupported. |
| Monte Carlo Gaussian-copula plan (#73) | `src/hydroforge/sampling/plans.py`; `tests/test_sampling_plan.py`, `test_sampling_plan_branch_regression.py` | `examples/sampling/ex3_gaussian_copula.py`; sampling guide | `18f26ff`, `5bcb182`, `4d2b039` | complete | Correlations are latent-normal; transformed discrete values may have ties. |
| Finite scenario mixture and weighted allocation (#74) | `plans.py`; `tests/test_sampling_plan.py`, `test_sampling_plan_branch_regression.py` | `examples/sampling/ex4_conditional_scenarios.py`; sampling guide | `dbb2dee`, `d826683`, `4d2b039` | complete | Weights are emitted; HydroForge does not compute estimator variance or confidence intervals. |
| Exact-count scrambled Sobol sampler (#75) | `src/hydroforge/sampling/strategies.py`; `tests/test_sampling_strategies.py`, `test_stage4_review_regression.py` | Sampling examples and guide | `93c425e`, `4d2b039` | complete | This is generic QMC, not Saltelli expansion or an index estimator; non-power-of-two counts warn. |
| Sobol `SamplingPlan` with dependence/branches (#76) | `plans.py`; `tests/test_sampling_plan_sobol.py` | `examples/sampling/ex3_gaussian_copula.py`, `ex4_conditional_scenarios.py`; sampling guide | `c05fc5f`, `14a834b`, `4d2b039` | complete | Tests use independent scrambles and predeclared diagnostic bands; one sequence is not an IID uncertainty estimate. |
| Static custom-design protocol (#77) | `src/hydroforge/sampling/protocol.py`; `tests/test_static_sampling_design.py` | `examples/sampling/ex5_static_custom_sampler.py`; sampling guide | `e7e0d73`, `137f4fe`, `f6ca2a7`, `4d2b039` | complete | Programmatic static designs only; no plugin loading or adaptive simulator feedback. |
| Mixed-strategy group validation (#78) | `strategies.py`; `tests/test_mixed_strategy_group_validation.py`, `test_stage4_review_regression.py` | Sampling guide | `cfeb81c`, `92afa6b`, `4d2b039` | complete | Child designs join by row and do not themselves apply a dependence matrix or promise whole-design properties. |
| Gibbs sampler deprecation (#79) | `strategies.py`; `tests/test_gibbs_sampler_deprecation.py`, `test_sampling_strategies.py` | Sampling guide | `5497a2a`, `4d2b039` | complete | Retained for compatibility; it independently resamples marginals and is not Gibbs sampling/MCMC. |
| Sampling and objective guidance (#80) | Documentation; statistical implementation limits cross-checked against source/tests above | `docs/sampling-strategies.md`, `docs/uncertainty-to-simulation.md`, `docs/theory.md`, `docs/how-to.md` | `3e1c77d`, `695464c`, `b2cc656`; current revision is committed in this branch | complete | Sampling designs are documented; sensitivity estimation, calibration, rare-event algorithms, and adaptive feedback remain outside HydroForge. |
| Executable sampling examples (#81) | `tests/test_stage4_examples.py` runs four scripts as subprocesses | `examples/sampling/ex2_independent_sampling.py` through `ex5_static_custom_sampler.py`; sampling guide | `e87d514`, `1864bd4`, `4d2b039` | complete | Examples are small demonstrations, not sample-budget recommendations or scientific validation. |
| Sensitivity-index estimation, calibration, adaptive sampling | No such public implementation or tests in this scope | Boundaries and external-workflow guidance in theory/how-to pages | None | not implemented | HydroForge generates scenarios and maps models; it does not calculate indices, fit parameters to observations, or reactively choose new samples. |
| Standalone Stage 4 proposal approval | No approval record was identified in the PR review metadata | Internal audit only | None | not verified | PR review list is empty and `reviewDecision` is blank; approval must not be inferred. |

The per-issue status column is this source/test/documentation audit, not a
replacement for the unchecked GitHub acceptance boxes or an approval record.

## Runtime and documentation verification limits

- The latest recorded PTSNET attempt used a temporary NumPy 2.2.6 environment
  and imported the updated PTSNET module/API, then stopped before simulation
  when PTSNET requested `wntr/epanet/Linux/libepanet.so`. The updated source
  checkout contains `add_pipe_output` and `interior_results`, but API presence
  and import are not evidence of a completed simulation. The requested path
  is absent from installed WNTR 1.5.0, which contains
  `libepanet/linux-x64/libepanet2.so`. No PTSNET simulation completed.
- The default environment has NumPy 2.5.4 and Numba 0.61.2, an incompatible
  combination that also prevents PTSNET import. Neither mismatch has a
  verified repair in this audit.
- PTSNET's development `environment.yml` lists Python 3.9, NumPy 1.23.0,
  `mpi4py`, MPI-enabled `h5py` (`h5py>=2.9=mpi*`), and WNTR 0.5.0. Its README
  recommends Conda to manage dependencies such as OpenMPI. This is an upstream
  reference environment, not a verified HydroForge compatibility matrix;
  Python 3.9 differs from HydroForge's declared `>=3.10` range.
- `pyproject.toml` declares `wntr>=1.0.0` and provides a `[docs]` extra in
  this branch. These packaging edits are committed in this branch.
- The exact warnings-as-errors build command documented for use returned
  successfully with Sphinx 9.1.1 and no warnings. The assigned user-defined
  tutorial ran; the WNTR static example ran and saved its figure; 90 focused
  Stage 4/example/specification tests passed.
- `.github/workflows/ci.yml` contains a docs job and `.no-mistakes.yaml`
  contains a docs-build gate in this branch. Both are committed in this branch. The
  local strict docs build is verified above; no remote CI result is claimed.
