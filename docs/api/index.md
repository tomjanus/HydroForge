# Public API reference

This page documents selected public exports only. The `:members:` lists match
package or module `__all__` exports in HydroForge; private helpers and
implementation details are intentionally omitted. Optional transient backends
have additional requirements; see [installation](../installation.md) and the
[simulation tutorials](../tutorials/simulation-examples.md).

## Uncertainty, distributions, and transforms

The root `hydroforge.uncertainty` package exports `Parameter`,
`ParameterType`, the uncertainty transforms, supported distributions, and
specification helpers.

```{automodule} hydroforge.uncertainty
:members: Parameter, ParameterType, NoUncertainty, AdditiveUncertainty, MultiplicativeUncertainty, BiasUncertainty, CategoricalRandomReplacementUncertainty, CategoricalReplacementUncertainty, BinaryStateFlipUncertainty, Distribution, NormalDistribution, UniformDistribution, ContinuousDiracDeltaDistribution, DiracDeltaDistribution, DiscreteNormalDistribution, DiscreteUniformDistribution, DiscreteHistogramDistribution, CategoricalNormalDistribution, CategoricalUniformDistribution, CategoricalHistogramDistribution, DistributionChecker, TheoreticalCDFAbsent, SensorDefinition, ParameterDefinition, UncertaintySpecification, SpecificationError, SpecificationFormatError, SpecificationValidationError, load_specification, save_specification
:imported-members:
:undoc-members:
```

The specification package also exports dependence and finite-scenario
definition types, schema validation exceptions, and sensor-registry lookups:

```{automodule} hydroforge.uncertainty.specification
:members: DependenceGroupDefinition, DependenceGroup, DependenceDefinition, GaussianCopulaDependenceGroup, ScenarioBranchDefinition, ScenarioBranch, ScenarioDefinition, ConditionalScenarioDefinition, ScenarioBranchSpec, SpecificationIssue, lookup_sensor_type, resolve_sensor_type, sensor_type_names
:imported-members:
:undoc-members:
```

### Additional distribution-module exports

The root `hydroforge.uncertainty` package does not re-export every name in
`hydroforge.uncertainty.distributions.__all__`. The following additional
public module exports are documented at their module path:

```{automodule} hydroforge.uncertainty.distributions
:members: DistributionDomain, DistributionFamily, DistributionBoundsType, DistributionProperties, DiscreteDiracDeltaDistribution, CategoricalDiracDeltaDistribution
:imported-members:
:undoc-members:
```

## Sampling designs, plans, and the static protocol

`hydroforge.sampling` exports direct sampler classes, the runtime
`SamplingPlan`, and the static custom-design protocol. A static design is
programmatic and does not provide an adaptive simulator-feedback interface.

```{automodule} hydroforge.sampling
:members: SamplingStrategy, Scenario, MonteCarloSampler, LatinHypercubeSampler, SobolSampler, HaltonSampler, ConditionalMonteCarloSampler, NestedMonteCarloSampler, StratifiedSampler, Stratum, GibbsSampler, ScenarioTreeSampler, MixedStrategySampler, ConditionalLayer, ParameterGroup, NestedSamplingSpec, ScenarioTreeNode, DeterministicHashGenerator, SamplingPlan, MonteCarloSamplingPlan, StaticSamplingDesign, StaticSamplingPlan, consume_static_design, iter_static_design, validate_scenario, validate_static_design_output, is_static_sampling_design, nearest_power_of_2
:imported-members:
:undoc-members:
```

## Generic measurement models

```{automodule} hydroforge.measurements
:members: Sensor, PerfectSensor, FixedPrecisionSensor, RandomNoiseSensor, OffsetSensor, SensitivityErrorSensor, DeadBandSensor, SaturationSensor, DriftSensor, CompositeSensor, BaseWindowAverager, WindowAverager, MovingWindowAverager
:imported-members:
:undoc-members:
```

## WDN mapping and backend interfaces

The generic mapper is backend-independent and is exported from
`hydroforge.wdn_modelling`. The backend registry resolves the WNTR, TSNet,
TSNetPlus, and PTSNET adapters lazily.

```{automodule} hydroforge.wdn_modelling
:members: EPANETNetworkGraph, EPANETNetworkModelIO, GenericModelMapper, ModelMapper, SimulationInstance, SimulationResult, UncertainModel, resolve_sensor_parameter_references
:imported-members:
:undoc-members:
```

```{automodule} hydroforge.wdn_modelling.backends
:members: Backend, BackendName, get_backend
:imported-members:
:undoc-members:
```

WNTR-specific parameter and sensor adapters are public in the
`hydroforge.wdn_modelling.uncertainty` package:

```{automodule} hydroforge.wdn_modelling.uncertainty
:members: ParameterApplicationError, ParameterApplicationRecord, ParameterApplicationReport, WNTRParameterAdapter, WNTRParameterBinding, WNTRParameterBindingProtocol, WNTRParameterProperty, SensorApplicationError, WNTRSensorAdapter, WNTRSensorBinding, WNTRSensorVariable, WNTRModel, WNTRModelMapper
:imported-members:
:undoc-members:
```

### Optional TSNetPlus mapping exports

These are the names listed by
`hydroforge.wdn_modelling.uncertainty.tsnetplus_mapping.__all__`. The mapping
module catches missing optional solver imports, so its public bindings and
mapper can be documented without requiring a working TSNetPlus runtime.

```{automodule} hydroforge.wdn_modelling.uncertainty.tsnetplus_mapping
:members: TSNetPlusModelMapper, TSNetPlusSensorBinding, TSNetPlusSurgeTankBinding, TSNetPlusWaveSpeedBinding
:imported-members:
:undoc-members:
```

### Optional PTSNET mapping exports

These are the names listed by
`hydroforge.wdn_modelling.uncertainty.ptsnet_mapping.__all__`. The updated
PTSNET module also catches optional backend import failures, allowing this
reference to build without a working PTSNET solver installation.

```{automodule} hydroforge.wdn_modelling.uncertainty.ptsnet_mapping
:members: PTSNetModel, PTSNetModelMapper, PTSNetSensorBinding, PTSNetSurgeProtectionBinding, PTSNetWaveSpeedBinding
:imported-members:
:undoc-members:
```

**API-surface discrepancy:** the module defines `PTSNetInteriorSensorBinding`,
and the current PTSNET example imports it directly, but that name is absent
from `ptsnet_mapping.__all__`. It is therefore not documented above as an
exported public symbol. Treat its export status as unresolved pending separate
API approval; this documentation change does not alter source exports.
