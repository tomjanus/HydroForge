# HydroForge

<p align="center">
  <img src="assets/banner.png" alt="hydroforge-banner" width="100%">
</p>

[![License: GPL-3.0](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://opensource.org/licenses/GPL-3.0)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![Status: Alpha](https://img.shields.io/badge/status-Alpha-orange.svg)](https://github.com/tomjanus/HydroForge)

**HydroForge** is a toolkit for uncertainty injection and scenario generation in
water distribution network (WDN) simulations. It provides probability
distributions and uncertain parameters, sampling strategies, sensor-imperfection
models, network modifiers, EPANET file I/O, graph analysis, sensor placement, and
a common simulation-backend facade.

## Project status

HydroForge is alpha software. `hydroforge.wdn_modelling.backends` is the
supported simulation entry point and sole supported implementation.
The legacy `hydroforge.simulation`, `hydroforge.scenario_generation`,
`hydroforge.topology`, and `hydroforge.uncertainty_sampling` packages have been
retired in favour of `hydroforge.wdn_modelling.backends` and
`hydroforge.sampling`.

## Installation

HydroForge requires Python 3.10 or newer. After a release is available on
PyPI, install the distribution with:

```bash
pip install hydroforge-tools
```

For an editable development installation, use a source checkout:

```bash
git clone https://github.com/tomjanus/HydroForge.git
cd HydroForge

# Runtime installation
pip install -e .

# Development installation (black, flake8, mypy, pytest)
pip install -e ".[dev]"
```

The core dependencies are declared in `pyproject.toml` and include NumPy, SciPy,
pandas, NetworkX, Matplotlib, PyYAML, Rich, pygad, cloudpickle, SALib, and WNTR.

Transient solver backends are optional extras. Install only the backend you
need:

| Backend | Solver package |
| --- | --- |
| `wntr` | WNTR (core dependency) |
| `tsnet` | `pip install "git+https://github.com/glorialulu/TSNet.git"` |
| `tsnetplus` | `pip install "git+https://github.com/tomjanus/TSNetPlus.git"` |
| `ptsnet` | `pip install "hydroforge-tools[ptsnet]"` |

TSNet and TSNetPlus are installed directly from GitHub because PyPI does not
allow direct URL requirements in published package metadata. The `ptsnet`
extra installs the published PTSNET package. If code requests a transient
backend whose package is missing, HydroForge explains which package is
required and asks whether to install it. Installation happens only after an
explicit `y` or `yes`; pressing Enter (or answering `n`) leaves the environment
unchanged.

PTSNET selected interior-pipe outputs require the `tomjanus/ptsnet` fork's
`development` branch, which provides both `add_pipe_output` and
`interior_results`. Install that branch when using selected outputs:

```bash
pip install "git+https://github.com/tomjanus/ptsnet.git@development"
```

HydroForge declares Python `>=3.10` and classifiers for Python 3.10–3.13. Its
CI test matrix covers those versions; CI lint/type-check and package-build jobs
run on Python 3.12. WNTR is a core dependency, and `pyproject.toml` declares
`wntr>=1.0.0` in this branch.
EPANET execution also requires a compatible native EPANET library available to
WNTR.

## Quick start

```python
from hydroforge import __version__
from hydroforge.measurements import RandomNoiseSensor

print(f"HydroForge version {__version__}")

sensor = RandomNoiseSensor(sigma=0.05, seed=42)
measurement = sensor.measure(1.0)
```

The command-line interface is currently a placeholder. `hydroforge --version`
works, but `run-analysis`, `localize`, and `sensor-placement` report that they
are not implemented and exit with a non-zero status.

## Package layout

### Generic (domain-agnostic, importable without any WDN modelling package dependencies)

| Package | Purpose | Current state |
| --- | --- | --- |
| `hydroforge.uncertainty` | Distributions, uncertainty transforms, parameters, CDFs | Supported |
| `hydroforge.sampling` | Monte Carlo, LHS, Sobol, Halton, stratified, conditional, nested, scenario-tree and mixed sampling | Supported (SALib is a core dependency) |
| `hydroforge.measurements` | Imperfect-sensor models and window averaging (renamed from `sensors`) | Supported |
| `hydroforge.auxiliary` | Configuration I/O, logging, exceptions, utility helpers | Supported |

### WDN / EPANET-specific modelling

| Package | Purpose | Current state |
| --- | --- | --- |
| `hydroforge.wdn_modelling.backends` | Common backend facade for WNTR, EPANET, TSNet, TSNetPlus, and PTSNet | Supported; optional solvers required |
| `hydroforge.wdn_modelling.epanetfile_io` | Typed EPANET `.inp` parsing, editing, and writing without WNTR | Supported |
| `hydroforge.wdn_modelling.graphs` | EPANET network graph analysis and visualization | Supported |
| `hydroforge.wdn_modelling.networks` | Model/graph selectors and `JunctionLeaks` | Supported |
| `hydroforge.wdn_modelling.modifiers` | WNTR model and graph modifiers | Supported |
| `hydroforge.wdn_modelling.uncertainty` | Apply realized parameters and sensors to WNTR, TSNetPlus, and PTSNET realizations | Supported; dynamic solvers are optional |
| `hydroforge.wdn_modelling.measurement_placement` | Sensor placement and sensor-network graph (depends on `graphs`) | Supported |

## API overview

### Uncertainty distributions and parameters

```python
from hydroforge.uncertainty import (
    NormalDistribution,
    UniformDistribution,
    AdditiveUncertainty,
    Parameter,
    ParameterType,
)

diameter = Parameter(
    name="diameter",
    nominal_value=200.0,
    uncertainty=AdditiveUncertainty(NormalDistribution(mean=0.0, std_dev=2.5)),
    type=ParameterType.NUMERICAL,
)

value = diameter.sample()
controlled = diameter.sample_from_unit(0.5)
cdf_at_200 = diameter.cdf(200.0)
```

Available distributions include `NormalDistribution`, `UniformDistribution`,
`DiscreteNormalDistribution`, `DiscreteUniformDistribution`,
`DiscreteHistogramDistribution`, `DiracDeltaDistribution`, the categorical
variants, and `DistributionChecker`.

### Sampling

```python
from hydroforge.sampling import MonteCarloSampler, LatinHypercubeSampler

sampler = LatinHypercubeSampler([diameter], seed=42)
for scenario in sampler.generate(100):
    print(scenario.id, scenario.values)
```

The sampling package also exports `SobolSampler`, `HaltonSampler`,
`StratifiedSampler`, `ConditionalMonteCarloSampler`,
`NestedMonteCarloSampler`, `ScenarioTreeSampler`, `MixedStrategySampler`,
`GibbsSampler` (deprecated legacy independent marginal resampler, not MCMC;
retained for compatibility), and supporting specification types. See
[`src/hydroforge/sampling/README.md`](src/hydroforge/sampling/README.md) for the
statistical assumptions and current limitations.

### Sensors and sensor placement

```python
from hydroforge.measurements import (
    FixedPrecisionSensor,
    RandomNoiseSensor,
    CompositeSensor,
    WindowAverager,
)

sensor = CompositeSensor(
    FixedPrecisionSensor(delta_y=0.01),
    RandomNoiseSensor(sigma=0.005, seed=42),
)
measured = sensor.measure(1.234)

averager = WindowAverager(window_size=3)
averaged = averager.average([1.0, 1.1, 0.9, 1.2, 1.0, 1.1])
```

Placement strategies are available through `hydroforge.wdn_modelling.measurement_placement`:
`GreedySensorPlacement`, `KCentreSensorPlacement`, `RandomSensorPlacement`,
`CentralityBasedSensorPlacement`, `CoverageBasedSensorPlacement`,
`DominatingSetBasedSensorPlacement`, and `FixedLocationSensorPlacement`, all
orchestrated by `SensorPlacer`.

### Applying realized parameters to a WNTR model

WDN parameter bindings connect a component property to a named value in a
caller-owned mapping. The adapter does not sample or run the simulator; it
preflights the complete binding set, updates the supplied model in place, and
returns an ordered audit report.

Supported properties are `diameter`, `diameter_multiplier`, and `roughness` on
pipes; `base_demand` on a junction with exactly one demand timeseries; and
`valve_setting`. PRV/PSV/FCV settings must be positive numbers, TCV settings
must be non-negative, GPV settings reference an existing `HEADLOSS` curve, and
PBV settings are `OPEN` or `CLOSED`. Multiple junction demand entries are
rejected rather than partially updated.

```python
from hydroforge.wdn_modelling.uncertainty import (
    WNTRParameterAdapter,
    WNTRParameterBinding,
)

adapter = WNTRParameterAdapter(
    [WNTRParameterBinding("P1", "diameter", "pipe_diameter")]
)
audit = adapter.apply(model, {"pipe_diameter": 0.25})
```

After running WNTR, bind generic sensor definitions to selected points and
variables. Only the bound result columns are measured; the raw results are left
unchanged. The example assumes `specification`, `model`, and `results` have
already been created by the caller.

```python
from hydroforge.wdn_modelling.uncertainty import (
    WNTRSensorAdapter,
    WNTRSensorBinding,
)

sensor_adapter = WNTRSensorAdapter(
    [WNTRSensorBinding("J1", "pressure_sensor", "pressure")],
    specification.sensors,
)
measured = sensor_adapter.apply(model, results)
```

### Simulation backends

```python
from hydroforge.wdn_modelling.backends import get_backend

backend = get_backend("wntr")
model = backend.load_model("tests/base_networks/Net1_shortened.inp")
results = backend.create_simulator().run(model)

pressure = results.get_node_variable(
    "pressure",
    list(model.junction_name_list)[:3],
    as_dataframe=True,
)
```

Backend configuration is split into persistent model options
(`backend.apply_config(...)`) and simulator runtime options
(`backend.create_simulator(...)`). WNTR uses `WNTRConfig`,
`WNTRSimulatorConfig`, and `EPANETSimulatorConfig`; the transient backends
currently use one configuration type for both scopes.

### Uncertainty-to-simulation workflow

The uncertain-model workflow, supported quantities, reproducibility rules,
persistence format, and limitations are documented in
[`docs/uncertainty-to-simulation.md`](docs/uncertainty-to-simulation.md).
The complete [published Sphinx documentation site](https://tomjanus.github.io/HydroForge/)
includes installation, tutorials, how-to guides, theory, and API reference. Its
[source index](docs/index.md) links to the buildable documentation source.
Runnable examples are paired as
[`WNTR Python`](examples/wntr_static_uncertainty.py) /
[`WNTR notebook`](examples/wntr_static_uncertainty.ipynb) and
[`PTSNET Python`](examples/ptsnet_dynamic_uncertainty.py) /
[`PTSNET notebook`](examples/ptsnet_dynamic_uncertainty.ipynb).

### EPANET file I/O

```python
from hydroforge.wdn_modelling.epanetfile_io import EPANETNetworkModelIO

network = EPANETNetworkModelIO.from_inp_file("network.inp")
network.junctions.modify_by_field("id", "J1", elevation=105.0)
EPANETNetworkModelIO.to_inp_file(network, "modified.inp")
```

### Graphs

```python
from hydroforge.wdn_modelling.graphs.graph import EPANETNetworkGraph
from hydroforge.wdn_modelling.graphs.visualization import EPANETGraphPlotter

network = EPANETNetworkGraph.from_epanet_file("network.inp")
print(network.find_total_length())
print(network.find_bridges())

EPANETGraphPlotter(network).plot(title="Water network")
```

## Examples

Examples are grouped under `examples/`. The following example is verified to run
with the core dependencies:

```bash
PYTHONPATH=src python examples/measurements/ex1_sensors.py
```

Other examples demonstrate the backend registry, EPANET file I/O, graph
analysis, sampling, uncertainty distributions, and sensor placement. Some
examples require optional solvers or `SALib`; those are only runnable when the
corresponding dependency is installed.

## Configuration

`hydroforge.auxiliary.load_config()` reads YAML with `yaml.safe_load`. The
repository contains legacy configuration files under `data/config/`; they
reference retired modules and are not working templates.

## Development

```bash
# Formatting
black --check .

# Linting
flake8 --config=.flake8 .

# Type checking
mypy .

# Tests
pytest

# Documentation (from the repository root)
python -m pip install -e '.[docs]'
python -m sphinx -n -W --keep-going -b html docs docs/_build/html
```

The CI workflow runs the same commands on Python 3.12 and builds the package.

Repository conventions and the development workflow are described in
[`WORKFLOW_GUIDELINES.md`](WORKFLOW_GUIDELINES.md). Domain terminology is in
[`GLOSSARY.md`](GLOSSARY.md).

## Agentic development with OpenCode

Agentic development is optional. The shared agent setup in this repository is
for [OpenCode](https://opencode.ai/docs/); normal development does not require
these tools.

### Set up

1. Install OpenCode using its
   [installation instructions](https://opencode.ai/docs/). On Linux or macOS,
   the official install script is:

   ```bash
   curl -fsSL https://opencode.ai/v2/install | bash
   ```

   Start OpenCode from the repository root and connect a model provider.
2. From the repository root, optionally install the skill collections used by
   the workflow:

   ```bash
   npx skills@latest add mattpocock/skills -a opencode
   npx skills@latest add addyosmani/agent-skills -a opencode
   ```

   These skills are installed locally and are not tracked by Git. The
   repository-owned `ci-gate-local` skill is at
   `.opencode/skills/ci-gate-local/SKILL.md`.

   Agent profiles also reference skills that are not part of those two
   collections, such as `scientific-python`, `scientific-research`,
   `water-distribution`, `publication-writing`, `documentation`,
   `sphinx-docs`, `unslop`, and
   `python-repository-exploration`. Those are optional: install them
   separately if you want that guidance, or let the agent continue with the
   repository instructions in its profile.
3. Run `opencode` in the repository. OpenCode reads the shared agent and
   command definitions from `.opencode/agents/` and `.opencode/commands/`.

### Repository guidance and workflow

- Read `AGENTS.md` for repository-specific agent instructions.
- Follow `WORKFLOW_GUIDELINES.md` for the development process and conventions.
- Check `docs/agents/` for issue-tracker, triage-label, and domain guidance.
- Update tests and documentation when behaviour changes. Run the formatting,
  lint, type-check, and test commands listed under [Development](#development).
- Use the role-specific profiles in `.opencode/agents/` when appropriate.
  Serena is optional; without it, use the available code-navigation tools.

### Repository file map

| Path | Purpose |
| --- | --- |
| `AGENTS.md` | Repository-specific agent instructions and delegation rules |
| `WORKFLOW_GUIDELINES.md` | Development process, conventions, and skill integration |
| `docs/agents/` | Issue-tracker, triage-label, and domain guidance |
| `.opencode/opencode.json` | Shared OpenCode configuration (Serena disabled by default) |
| `.opencode/agents/*.md` | Role-specific agent profiles and model escalation notes |
| `.opencode/commands/*.md` | Worker command definitions |
| `.opencode/skills/ci-gate-local/SKILL.md` | Repository-owned local CI gate skill |
| `.no-mistakes.yaml` | Optional local validation gates |

### Typical workflow

1. Read `AGENTS.md`, `WORKFLOW_GUIDELINES.md`, and `docs/agents/`.
2. Start from the issue tracker and create or update a spec when needed.
3. Implement with the appropriate agent profile, preferring TDD.
4. Run the formatting, lint, type-check, and test commands from
   [Development](#development).
5. Run the local CI gate from `ci-gate-local` before pushing.
6. Optionally run `no-mistakes` for additional agent-driven validation.
7. Commit only the files intended for the contribution; keep personal model
   or tool edits out of the commit.

### Optional tools

**Serena.** The OpenCode MCP entry is disabled by default. To enable it, install
[Serena](https://oraios.github.io/serena/02-usage/010_installation.html) with
`uv tool install -p 3.13 serena-agent`, then set `"enabled": true` for Serena
in `.opencode/opencode.json` and restart OpenCode. Keep this personal change
local.

**no-mistakes.** The repository includes `.no-mistakes.yaml` for its optional
local gates. To use the recommended agent-driven validation workflow, install
and initialize the CLI:

```bash
curl -fsSL https://raw.githubusercontent.com/kunchenguid/no-mistakes/main/docs/install.sh | sh
no-mistakes doctor
no-mistakes init
```

On a committed feature branch, run `/no-mistakes` in OpenCode or push the branch
to the `no-mistakes` remote, as described in the
[quick start](https://kunchenguid.github.io/no-mistakes/start-here/quick-start/).
This is not required for every PR and can consume model tokens. Review its
configuration before running it because the workflow may perform Git and PR
operations.

### Model routing

The shared agents currently use OpenCode Go models: `opencode-go/beam-free`,
`opencode-go/mimo-v2.6-flash`, and `opencode-go/gpt-6-luna` (including the
`#high` variant). You need access to those models through OpenCode Go to use the
default routing.

To use another provider locally, edit the `model:` value in the frontmatter of
the relevant `.opencode/agents/<agent>.md` file. Also update that agent's
`Model escalation` section at the end of the file so its prompt matches the
models you have configured. For the `/luna-worker` command, change the
`model:` value in `.opencode/commands/luna-worker.md` as well. OpenCode model
IDs use the `provider/model` form and may include a `#variant`.

Keep personal routing edits out of contributions: do not stage or commit those
agent or command changes. When preparing a PR, stage only the files intended
for that contribution.

## Citation

If you use HydroForge in research, cite the HydroForge repository and record the
version or commit used. A formal archived citation and DOI have not yet been
assigned for this project, so no DOI is provided here.

## License

HydroForge is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.

HydroForge is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the GNU General Public License for more details.

You should have received a copy of the GNU General Public License along with
HydroForge. If not, see <https://www.gnu.org/licenses/>.

## Contributing

Bug reports and feature requests can be opened on the GitHub issue tracker.
Contributions should follow the repository style checks (`black`, `flake8`,
`mypy`) and include tests for new behaviour. Do not open a pull request that
claims validation for a backend or optional dependency that was not actually
exercised.
