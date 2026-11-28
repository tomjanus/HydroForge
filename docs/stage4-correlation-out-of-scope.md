# Stage 4 scope: correlated uncertainty and scenario branches

Stage 3 samples each uncertain parameter from its own marginal distribution.
When a specification has no dependence section and no scenario section, the
Stage 3 independent marginal behavior remains the default: parameters are
sampled independently and scenarios are unconditioned.

Stage 4 does not replace that default. It adds two optional capabilities on top
of the independent Stage 3 workflow:

- Gaussian-copula dependence, declared through a version 3.0 dependence
  section. Parameters listed in a dependence group are sampled jointly through
  a latent Gaussian correlation matrix while each specified marginal
  distribution is preserved. Parameters outside any group, and separate groups,
  remain independent conditional on the selected scenario.
- Finite scenario branches, declared through a version 3.0 scenario section.
  Each branch is an explicit alternative with a probability and may provide
  deterministic values or conditional marginal overrides.

A seed makes the selected sampler reproducible; it does not create or imply
dependence between parameters. Versions 1.0 and 2.0 specifications continue to
load, and documents without a dependence or scenario section retain independent
marginal behavior. Canonical saves use version 3.0.

Until a dependence or scenario section is declared, users should continue to
interpret Stage 3 realizations as independent parameter scenarios. For the
supported copula and scenario-branch behavior, see
[sampling-strategies.md](sampling-strategies.md).
