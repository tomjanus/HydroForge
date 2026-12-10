# Uncertainty-to-simulation workflow

HydroForge connects a simulator-independent uncertainty specification to
backend-specific mappings, deterministic sampling, model runs, and sensor
measurements. The [WNTR static](tutorials/simulation-examples.md#wntr-static-uncertainty),
[WNTR extended-period](tutorials/simulation-examples.md#wntr-extended-period-synthetic-uncertainty),
and [PTSNET dynamic](tutorials/simulation-examples.md#ptsnet-dynamic-uncertainty) pages
provide repository-root commands, linked [scripts](https://github.com/tomjanus/HydroForge/tree/main/examples),
notebooks, requirements, and results interpretation.

## Water-distribution-system uncertainty categories

Hutton et al. (2014) discuss structural uncertainty, parameter uncertainty,
uncertainty in initial conditions, uncertainty in model inputs (including
demand), and measurement/data uncertainty. HydroForge can sample supported
inputs for a chosen WNTR model and can apply measurement models to simulation
outputs. These are separate operations: output noise is not uncertainty in the
hydraulic model input. The [extended-period example](tutorials/simulation-examples.md#wntr-extended-period-synthetic-uncertainty)
uses synthetic illustrative inputs and correlation assumptions; it is not an
empirical demand study or a validated uncertainty model.

## 1. Define uncertainty and sensors

Specifications are backend-independent. A version 3.0 document keeps uncertain
parameters, sensor definitions, and optional dependence and scenario sections,
but leaves component identifiers, result quantities, and measurement locations
to a typed backend mapper. Versions 1.0 and 2.0 remain loadable; canonical
saves use version 3.0.

```python
specification = UncertaintySpecification.from_dict(
    {
        "schema_version": "3.0",
        "parameters": {
            "pipe_diameter": {
                "nominal_value": 0.30,
                "uncertainty": {
                    "type": "Additive",
                    "parameters": {
                        "distribution": {
                            "type": "Normal",
                            "parameters": {"mean": 0.0, "std_dev": 0.02},
                        }
                    },
                },
            },
            "sensor_sigma": {"nominal_value": 0.05},
        },
        "sensors": {
            "flow_sensor": {
                "type": "Composite",
                "parameters": {
                    "sensors": [
                        {
                            "type": "RandomNoise",
                            "parameters": {
                                "sigma": {"$parameter": "sensor_sigma"}
                            },
                        }
                    ]
                },
            }
        },
    }
)
```

`$parameter` references are resolved from each sampled scenario before sensor
construction. Versions 1.0 and 2.0 remain loadable; canonical saves write
version 3.0. A version 1.0
document that still embeds `SensorDefinition.location` is rejected with
migration guidance. Parameter values use model-native units; there is no
automatic unit conversion.

## 2. Sample reproducible scenarios

Keep sampler choice, sample count, and seed separate from the specification.
Direct sampler constructors are available for independent designs:

```python
diameter = specification.create_parameter("pipe_diameter")
sampler = SobolSampler([diameter], seed=42)
scenarios = list(sampler.generate(8))
```

For version 3.0 specifications, use `SamplingPlan` so dependence groups,
scenario branches, allocation mode, weights, and provenance are handled in one
place:

```python
from hydroforge.sampling import SamplingPlan, SamplingStrategy

plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=42)
scenarios = list(plan.generate(specification, n=128))
```

Supported parameter domains include continuous, discrete, categorical, and
binary parameters. Distribution-domain inference takes precedence when the
domain is informative; nominal-value inference is the fallback. An explicitly
conflicting type is rejected.

Specifications without `dependence` or `scenarios` sections retain independent
marginal behavior. Version 3.0 specifications can also define Gaussian-copula
dependence groups and finite conditional scenario branches. See
[sampling-strategies.md](sampling-strategies.md) for latent-correlation
semantics, supported and unsupported combinations, allocation weights, and
objective-specific budget guidance.

## 3. Map each scenario to a fresh model

Use a backend mapper to keep simulator-specific targets out of the
specification. `map(specification, model)` returns an uncertain model;
`realize(scenario)` creates an isolated, simulation-ready instance. Invalid or
unmapped values fail before application instead of being silently ignored.

Examples of typed configuration are:

```python
WNTRParameterBinding("P1", "diameter", "pipe_diameter")
PTSNetWaveSpeedBinding(parameter_key="wave_speed", pipes=None)
PTSNetInteriorSensorBinding(
    pipe_id="P1",
    sensor_key="flow_sensor",
    quantity="flowrate",
    fraction=0.5,
)
```

The implemented model parameter targets are:

| Backend | Supported parameter targets |
| --- | --- |
| WNTR | Pipe diameter/diameter multiplier/roughness/status; junction base demand, base-demand multiplier, and selection of a complete named demand pattern; pump speed/status and existing HEAD-curve head multiplier; tank initial level; supported valve setting/status |
| TSNetPlus | Shared/per-pipe wave speed and fixed-node open/closed surge-tank settings |
| PTSNET | Shared/per-pipe wave speed and fixed-node open/closed surge protection |

For WNTR models, including those loaded from EPANET INP files, parameter
bindings currently target pipe diameter, diameter multiplier,
roughness, and initial status; junction base demand or a scalar multiplier; a
complete named demand pattern; pump speed, initial status, or a common multiplier
on existing pump HEAD-curve head ordinates; tank initial level; and supported
valve settings and initial statuses. Supported valve types are PRV, PSV, FCV,
TCV, GPV, and PBV. A junction base-demand binding requires exactly one demand
timeseries on that junction. Pattern selection uses a complete pattern already
present on the model; it does not fit, generate, or reconstruct a profile.

Initial pipe, pump, and valve status mappings set input state only and do not
rewrite existing WNTR control rules; a control may subsequently override an
initial state. A closed link is an operational or asset-state scenario on the
selected model, not a topology change. Skeletonization, demand-model-form choice
(including DD/PDD), and other structural alternatives are not selected or
applied by these mappings.

Surge topology is fixed in the mapping; sampled parameters may control supported
physical values such as tank area, height, or initial level. A fresh model is
loaded or cloned for each realization to prevent parameter compounding.

## 4. Run sensors against supported results

Each `SimulationInstance.run()` returns raw backend results, measured outputs,
and scenario/sensor-seed provenance. Sensor processing uses copied series and
does not mutate backend raw tables.

| Backend | Currently mapped result quantities |
| --- | --- |
| WNTR | Node pressure and link flowrate |
| TSNetPlus | Node head; selected pipe-interior head, velocity, and flowrate |
| PTSNET | Node head, emitter discharge, and demand discharge; selected pipe-interior head and flowrate |

PTSNET and TSNetPlus capture only requested interior locations, not the full
interior mesh history. A physical fraction is measured from the pipe's declared
start and interpolated between adjacent computational points. A mesh index is
mesh-relative and is validated against the current pipe discretization; it is
not stable if the mesh changes. PTSNET's index is zero-based among the pipe's
interior points and excludes endpoints. The PTSNET interior API currently
supports `head` and `flowrate`; `velocity` is not available there.

Sensor definitions may be composites. A new sensor instance is created for
each realization and measurement. Random streams are derived from the
realization seed and sensor name; a seed explicitly supplied in a sensor
definition takes precedence. The effective sensor seeds are kept in result
provenance. `DriftSensor` advances its offset using elapsed simulation time and
has isolated state per measurement.

`FirstOrderLowPassSensor` adds a causal first-order response approximation
that can be composed with static effects. Configure `sampling_interval_s` in
seconds and `cutoff_frequency_hz` in hertz; the cutoff must be below the
sampling Nyquist frequency. The corresponding time constant is
`1 / (2 pi cutoff_frequency_hz)`. The filter assumes uniformly spaced samples
and uses an exact, stable zero-order-hold discretization. Pressure and other
signal values retain their input units. By default, its first output starts at
the first input sample; `initial_value` can instead set the pre-record output
state. Each call is an independent record, so filter state is not carried
across calls. This generic model is not calibrated to a specific transducer
and adds no noise or quantization.

For example, the dynamic response can be chained with a separate noise model:

```python
from hydroforge.measurements import (
    CompositeSensor,
    FirstOrderLowPassSensor,
    RandomNoiseSensor,
)

sensor = CompositeSensor(
    FirstOrderLowPassSensor(
        sampling_interval_s=0.1,
        cutoff_frequency_hz=1.0,
    ),
    RandomNoiseSensor(sigma=0.05, seed=7),
)
```

## 5. Save and reload a realization

`save_realization(instance, directory)` writes a per-realization bundle with a
native `model.inp` artifact and `manifest.json`. The manifest records the
specification, sampled values, scenario metadata, typed mappings, backend
settings, and sensor setup. Existing non-empty bundles are not silently
overwritten. The loader checks manifest fields and artifact paths before
loading.

`load_realization(directory)` returns a simulation-ready instance that can be
run again. It restores dynamic wave-speed/surge configuration, PTSNET selected
interior requests, sensor definitions, deterministic sensor seeds, and
provenance without applying sampled parameters twice. Simulation output files
are separate from the model artifact and manifest.

PTSNET and TSNetPlus require their optional solver dependencies. The PTSNET
extra installs the published PTSNET distribution, while selected interior
capture specifically requires the
[`tomjanus/ptsnet` development branch](https://github.com/tomjanus/ptsnet/tree/development),
which provides `add_pipe_output` and `interior_results`. Without that API the
mapper fails with an actionable compatibility error.

The updated source checkout has both required APIs, and the PTSNET module
imported in the latest NumPy 2.2.6 scratch attempt; this did not complete a
simulation. The run stopped before simulation because PTSNET requested
`wntr/epanet/Linux/libepanet.so`, absent from installed WNTR 1.5.0 (which has
`libepanet/linux-x64/libepanet2.so`). The default project environment also has
an incompatible NumPy 2.5.4 / Numba 0.61.2 combination. No successful PTSNET
run or verified repair is claimed. See the detailed
[simulation-example status](tutorials/simulation-examples.md#current-execution-status-and-limitations)
and [installation requirements](installation.md).

## Limitations

- Values are assumed to use the units represented by the mapped WNTR model
  properties; HydroForge does not convert units. Confirm the WNTR model's unit
  convention before assigning values; an EPANET INP file's declared units do
  not imply that HydroForge will convert mapped values.
- This workflow does not provide model calibration, posterior inference,
  observation-data assimilation, state estimation, forecasting, control
  optimization, or model-structure selection.
- Demand-profile inputs must be supplied as complete named WNTR patterns.
  Automatic profile fitting, reconstruction, and profile-generation methods
  are outside the current implementation; candidate methods are recorded in
  [future planned work](future-planned-work.md).
- Parameter correlations and dependent marginals are supported through version
  3.0 dependence groups and `SamplingPlan`; specifications without those
  sections retain independent marginals. See
  [sampling-strategies.md](sampling-strategies.md).
- Mesh-index measurements are tied to the selected backend's discretization.
- PTSNET interior measurements currently support only `head` and `flowrate`.
- Optional dynamic solver integration depends on upstream solver versions and
  native EPANET/MPI dependencies. The PTSNET example tests skip only when the
  optional solver/API cannot initialize.
- Result tables and workspace files are backend outputs, not part of a saved
  model bundle.
