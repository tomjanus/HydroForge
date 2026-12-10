# Future planned work

This page records deferred topics for separate design and implementation work.
It is a planning note, not a commitment, method selection, implementation, or
validation result. No work below is added to the current WNTR example.

## Deferred backend mappings

The current ticket adds no TSNet, TSNetPlus, or PTSNET parameter mappings.
Existing backend behavior remains as documented in the
[uncertainty-to-simulation workflow](uncertainty-to-simulation.md); any
additional mappings require backend-specific scope, tests, and dependency-aware
verification.

- **TSNet:** Defer additional model-input and parameter mappings. A future
  proposal should define supported component properties, unit conventions,
  control interactions, failure behavior, and runtime coverage before coding.
- **TSNetPlus:** Defer mappings beyond the currently documented shared/per-pipe
  wave speed and fixed-node surge-tank settings. Future additions need a
  separate property inventory and verification plan.
- **PTSNET:** Defer mappings beyond the currently documented shared/per-pipe
  wave speed and fixed-node surge-protection settings. Future additions need a
  separate property inventory and a working, documented optional-solver setup.

These entries do not imply that every listed backend or candidate property has
been validated in a runtime environment.

## Structural-model alternatives

Structural uncertainty concerns alternative model structures, not merely
different values or operating states in one selected structure. Potentially
separate future topics include network skeletonization, alternative topology or
component representations, demand-model-form choices such as demand-driven
(DD) versus pressure-dependent demand (PDD), and model-discrepancy treatment.
No model-structure selector, skeletonizer, DD/PDD selector, or discrepancy model
is implemented or selected here.

Changing a link's initial status to CLOSED represents an operational or
asset-state scenario on the chosen model. It does not remove that link from the
model or stand in for skeletonization or another structural alternative.

## Open demand-profile method comparison

Complete named demand profiles can currently be supplied and selected; HydroForge
does not fit or reconstruct profiles. If profile construction or interpolation
is proposed later, the following remain candidates for an open comparison, not
selected methods:

| Candidate family | Questions for a future evaluation |
| --- | --- |
| PCHIP or cyclic Hermite approaches | How should shape preservation, cyclic endpoint conditions, smoothness, and any physical constraints be specified and assessed? |
| Periodic Fourier representations or constrained splines | What periodicity and smoothness conditions are needed, and how should constraints or behavior near sharp changes be evaluated? |
| Radial basis function (RBF) approaches | Which kernel, smoothing or regularization choices, boundary treatment, and constraints would be appropriate for the intended data and task? |

A future study should first define its inputs and objective, then compare the
candidate families against explicit criteria such as non-negativity, periodic
closure, peak timing, total demand over a cycle, behavior with sparse or noisy
observations, and computational cost. These are evaluation questions, not
claims about results. No PCHIP, cyclic Hermite, Fourier, spline, or RBF profile
fitting, generation, reconstruction, or validation is implemented by this
ticket, and no candidate is recommended as validated.
