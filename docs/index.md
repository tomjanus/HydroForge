# HydroForge documentation

HydroForge provides uncertainty definitions, sampling designs, sensor
imperfection models, and adapters for water-network modelling and simulation.
The generic uncertainty and sampling APIs can also be used without running a
water-network simulator.

HydroForge is alpha software. The documentation describes the current public
API and its implemented limitations; it does not imply that every optional
solver integration has been exercised in every environment.

```{toctree}
:maxdepth: 2
:caption: Get started

installation
```

```{toctree}
:maxdepth: 2
:caption: Tutorials

tutorials/index
tutorials/user-defined-model
tutorials/simulation-examples
```

```{toctree}
:maxdepth: 2
:caption: How-to guides

how-to
uncertainty-to-simulation
```

```{toctree}
:maxdepth: 2
:caption: Theory and methods

theory
sampling-strategies
```

```{toctree}
:maxdepth: 2
:caption: API reference

api/index
```

```{toctree}
:maxdepth: 1
:caption: Further information

references
future-planned-work
```

The project [README](https://github.com/tomjanus/HydroForge) provides
the overview and development commands. The guides linked above retain their source location under `docs/`;
the [uncertainty-to-simulation workflow](uncertainty-to-simulation.md) and
[sampling strategy guide](sampling-strategies.md) are the detailed references
for those topics.
