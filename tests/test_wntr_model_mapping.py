"""Tests for the WNTR Stage 3 model mapper."""

import copy

import pytest
import wntr

from hydroforge.sampling import Scenario
from hydroforge.uncertainty.specification import UncertaintySpecification
from hydroforge.wdn_modelling.uncertainty import (
    WNTRModelMapper,
)
from hydroforge.wdn_modelling.uncertainty.parameters import ParameterApplicationError


def _make_model() -> wntr.network.WaterNetworkModel:
    model = wntr.network.WaterNetworkModel()
    model.add_reservoir("R1", base_head=30.0)
    model.add_junction("J1", base_demand=2.0, elevation=10.0)
    model.add_pipe("P1", "R1", "J1", length=100.0, diameter=0.2, roughness=100.0)
    pass
    return model


def _make_model_with_tank() -> wntr.network.WaterNetworkModel:
    model = _make_model()
    model.add_tank(
        "T1",
        elevation=12.0,
        init_level=5.0,
        min_level=2.0,
        max_level=8.0,
        diameter=10.0,
    )
    return model


def test_wntr_mapper_applies_realized_values_to_fresh_model():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    bindings = [
        WNTRParameterBinding("P1", "diameter", "diameter"),
        WNTRParameterBinding("P1", "initial_status", "status"),
    ]
    mapper = WNTRModelMapper(parameter_bindings=bindings)
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    uncertain_model = mapper.map(specification, model)
    realized = uncertain_model.realize(
        Scenario(values={"diameter": 0.35, "status": "CLOSED"}, id="scenario")
    ).model

    assert realized.get_link("P1").diameter == pytest.approx(0.35)
    assert realized.get_link("P1").initial_status.name.upper() == "CLOSED"
    assert model.get_link("P1").diameter == pytest.approx(0.2)
    assert model.get_link("P1").initial_status.name.upper() == "OPEN"


def test_wntr_mapper_realizations_are_isolated_and_order_independent():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    bindings = [WNTRParameterBinding("P1", "diameter", "diameter")]
    mapper = WNTRModelMapper(parameter_bindings=bindings)
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    first_values = [0.25, 0.4]
    second_values = [0.4, 0.25]
    first_results = [
        uncertain_model.realize(
            Scenario(values={"diameter": value}, id=f"first-{value}")
        )
        .model.get_link("P1")
        .diameter
        for value in first_values
    ]
    second_results = [
        uncertain_model.realize(
            Scenario(values={"diameter": value}, id=f"second-{value}")
        )
        .model.get_link("P1")
        .diameter
        for value in second_values
    ]

    assert first_results == pytest.approx(first_values)
    assert second_results == pytest.approx(second_values)
    assert model.get_link("P1").diameter == pytest.approx(0.2)


def test_wntr_mapper_applies_tank_initial_level_in_native_units_to_isolated_models():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_tank()
    mapper = WNTRModelMapper(
        parameter_bindings=[WNTRParameterBinding("T1", "initial_level", "tank_level")]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    first = uncertain_model.realize(
        Scenario(values={"tank_level": 2.0}, id="first")
    ).model
    second = uncertain_model.realize(
        Scenario(values={"tank_level": 8.0}, id="second")
    ).model

    assert first is not model
    assert second is not model
    assert second is not first
    assert first.get_node("T1").init_level == pytest.approx(2.0)
    assert second.get_node("T1").init_level == pytest.approx(8.0)
    assert first.get_node("T1").init_level == pytest.approx(2.0)
    assert model.get_node("T1").init_level == pytest.approx(5.0)


@pytest.mark.parametrize("tank_level", [1.99, 8.01])
def test_invalid_tank_level_fails_before_any_model_mutation(tank_level):
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_tank()
    realized_models = []

    def clone_model(baseline):
        realized_model = copy.deepcopy(baseline)
        realized_models.append(realized_model)
        return realized_model

    mapper = WNTRModelMapper(
        parameter_bindings=[
            WNTRParameterBinding("P1", "roughness", "roughness"),
            WNTRParameterBinding("T1", "initial_level", "tank_level"),
        ],
        clone_model=clone_model,
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    with pytest.raises(ValueError, match="between 2.0 and 8.0"):
        uncertain_model.realize(
            Scenario(
                values={"roughness": 150.0, "tank_level": tank_level},
                id=f"invalid-{tank_level}",
            )
        )

    assert model.get_link("P1").roughness == pytest.approx(100.0)
    assert model.get_node("T1").init_level == pytest.approx(5.0)
    assert realized_models[0].get_link("P1").roughness == pytest.approx(100.0)
    assert realized_models[0].get_node("T1").init_level == pytest.approx(5.0)


def test_non_tank_target_fails_before_any_model_mutation():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_tank()
    realized_models = []

    def clone_model(baseline):
        realized_model = copy.deepcopy(baseline)
        realized_models.append(realized_model)
        return realized_model

    mapper = WNTRModelMapper(
        parameter_bindings=[
            WNTRParameterBinding("P1", "roughness", "roughness"),
            WNTRParameterBinding("J1", "initial_level", "tank_level"),
        ],
        clone_model=clone_model,
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    with pytest.raises(ValueError, match="expected Tank"):
        uncertain_model.realize(
            Scenario(
                values={"roughness": 150.0, "tank_level": 4.0},
                id="wrong-target",
            )
        )

    assert model.get_link("P1").roughness == pytest.approx(100.0)
    assert realized_models[0].get_link("P1").roughness == pytest.approx(100.0)


def test_initial_status_open_and_closed_are_applied():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    bindings = [WNTRParameterBinding("P1", "initial_status", "status")]
    mapper = WNTRModelMapper(parameter_bindings=bindings)
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    for status in ("OPEN", "CLOSED"):
        realized = uncertain_model.realize(
            Scenario(values={"status": status}, id=status)
        ).model
        assert realized.get_link("P1").initial_status.name.upper() == status
    assert model.get_link("P1").initial_status.name.upper() == "OPEN"


def test_malformed_binding_raises_before_mutation():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
    )

    adapter = WNTRParameterAdapter([object()])  # type: ignore[list-item]
    with pytest.raises(ParameterApplicationError):
        adapter.apply(model, {})
    assert model.get_link("P1").initial_status.name.upper() == "OPEN"


def test_protocol_conforming_binding_is_accepted():
    model = _make_model()
    from dataclasses import dataclass

    from hydroforge.wdn_modelling.uncertainty.parameters import (
        WNTRParameterAdapter,
    )

    @dataclass
    class ProtocolBinding:
        component_id: str
        property: str
        parameter_key: str

    binding = ProtocolBinding("P1", "diameter", "diameter")
    adapter = WNTRParameterAdapter([binding])  # type: ignore[list-item]
    adapter.apply(model, {"diameter": 0.3})
    assert model.get_link("P1").diameter == pytest.approx(0.3)


def test_binding_with_missing_or_wrong_typed_attributes_raises():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
    )

    class MissingAttributeBinding:
        component_id = "P1"
        property = "diameter"

    class WrongTypedBinding:
        component_id = 1
        property = "diameter"
        parameter_key = "diameter"

    for binding in (MissingAttributeBinding(), WrongTypedBinding()):
        adapter = WNTRParameterAdapter([binding])  # type: ignore[list-item]
        with pytest.raises(ParameterApplicationError):
            adapter.apply(model, {"diameter": 0.3})
    assert model.get_link("P1").diameter == pytest.approx(0.2)


def test_initial_status_invalid_value_fails_before_mutation():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
        WNTRParameterBinding,
    )

    adapter = WNTRParameterAdapter(
        [WNTRParameterBinding("P1", "initial_status", "status")]
    )
    with pytest.raises(ParameterApplicationError):
        adapter.apply(model, {"status": "ACTIVE"})
    assert model.get_link("P1").initial_status.name.upper() == "OPEN"


def test_duplicate_initial_status_target_fails_before_mutation():
    model = _make_model()
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
        WNTRParameterBinding,
    )

    adapter = WNTRParameterAdapter(
        [
            WNTRParameterBinding("P1", "initial_status", "first"),
            WNTRParameterBinding("P1", "initial_status", "second"),
        ]
    )
    with pytest.raises(ParameterApplicationError, match="duplicates"):
        adapter.apply(model, {"first": "OPEN", "second": "CLOSED"})
    assert model.get_link("P1").initial_status.name.upper() == "OPEN"


def _mapper_with_random_noise():
    from hydroforge.wdn_modelling.uncertainty import WNTRModelMapper, WNTRSensorBinding

    model = _make_model()
    node = model.junction_name_list[0]
    pipe = model.pipe_name_list[0]
    spec = UncertaintySpecification.from_dict(
        {
            "schema_version": "1.0",
            "parameters": {"sigma": {"nominal_value": 0.1}},
            "sensors": {
                "noise": {
                    "type": "RandomNoise",
                    "parameters": {"sigma": {"$parameter": "sigma"}},
                },
                "composite": {
                    "type": "Composite",
                    "parameters": {
                        "sensors": [
                            {
                                "type": "RandomNoise",
                                "parameters": {"sigma": {"$parameter": "sigma"}},
                            }
                        ]
                    },
                },
            },
        }
    )
    bindings = [
        WNTRSensorBinding(node, "noise", "pressure"),
        WNTRSensorBinding(pipe, "composite", "flowrate"),
    ]
    mapper = WNTRModelMapper(sensor_bindings=bindings, sensor_definitions=spec.sensors)
    return model, spec, mapper, node, pipe


def test_random_noise_seeds_derive_from_realization_seed_and_sensor_name():
    model, spec, mapper, node, pipe = _mapper_with_random_noise()
    from hydroforge.sampling import Scenario

    scenario = Scenario(
        values={"sigma": 0.1}, id="scenario", metadata={"effective_seed": 7}
    )
    uncertain_model = mapper.map(spec, model)
    result = uncertain_model.realize(scenario).run()

    seeds = result.provenance["sensor_seeds"]
    assert set(seeds) == {"noise", "composite"}
    # Reproducibility: same seed gives same derived seeds.
    scenario2 = Scenario(
        values={"sigma": 0.1}, id="scenario2", metadata={"effective_seed": 7}
    )
    result2 = mapper.map(spec, model).realize(scenario2).run()
    assert result2.provenance["sensor_seeds"] == seeds
    # Independent sensor names get distinct derived seeds.
    assert seeds["noise"] != seeds["composite"]


def test_explicit_random_noise_seed_overrides_derivation():
    model, spec, mapper, node, pipe = _mapper_with_random_noise()
    spec.sensors["noise"].parameters["seed"] = 99
    from hydroforge.sampling import Scenario

    scenario = Scenario(
        values={"sigma": 0.1}, id="scenario", metadata={"effective_seed": 7}
    )
    uncertain_model = mapper.map(spec, model)
    result = uncertain_model.realize(scenario).run()

    assert result.provenance["sensor_seeds"]["noise"] == 99


def test_nested_composite_random_noise_seed_is_derived():
    model, spec, mapper, node, pipe = _mapper_with_random_noise()
    from hydroforge.sampling import Scenario

    scenario = Scenario(
        values={"sigma": 0.1}, id="scenario", metadata={"effective_seed": 11}
    )
    uncertain_model = mapper.map(spec, model)
    result = uncertain_model.realize(scenario).run()

    composite_seed = result.provenance["sensor_seeds"]["composite"]
    assert isinstance(composite_seed, list)
    assert composite_seed[0] is not None


def test_each_measurement_uses_a_fresh_sensor_instance():
    model, spec, mapper, node, pipe = _mapper_with_random_noise()
    from hydroforge.sampling import Scenario

    captured: list[int] = []

    def measure(model, raw_results, scenario, spec, definitions):
        first = definitions["noise"].create_sensor()
        second = definitions["noise"].create_sensor()
        captured.extend([id(first), id(second)])
        return {}

    mapper._measure = measure  # type: ignore[attr-defined]
    mapper.map(spec, model).realize(
        Scenario(values={"sigma": 0.1}, id="scenario", metadata={"effective_seed": 1})
    ).run()
    assert len(captured) == 2
    assert captured[0] != captured[1]


def test_wntr_mapper_run_preserves_raw_results_and_provenance():
    model, spec, mapper, node, pipe = _mapper_with_random_noise()
    from hydroforge.sampling import Scenario

    scenario = Scenario(
        values={"sigma": 0.1}, id="scenario", metadata={"effective_seed": 5}
    )
    uncertain_model = mapper.map(spec, model)
    instance = uncertain_model.realize(scenario)
    result = instance.run()

    assert result.raw_results is not None
    assert set(result.measured_outputs) == {"pressure", "flowrate"}
    for frame in result.measured_outputs.values():
        assert frame.index.equals(
            result.raw_results.raw.node["pressure"].index
        ) or frame.index.equals(result.raw_results.raw.link["flowrate"].index)
    assert result.provenance["scenario_id"] == "scenario"
    assert result.provenance["metadata"] == {"effective_seed": 5}
    assert "sensor_seeds" in result.provenance


def test_pump_and_valve_states_and_settings_map_to_isolated_models():
    from wntr.network.base import LinkStatus
    from wntr.network.controls import Control, ControlAction, SimTimeCondition

    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model()
    model.add_junction("J2", base_demand=1.0, elevation=10.0)
    model.add_curve("pump_curve", "HEAD", [(0.0, 20.0), (1.0, 10.0)])
    model.add_pump(
        "PU1", "R1", "J1", pump_type="HEAD", pump_parameter="pump_curve", speed=1.0
    )
    model.add_valve("V1", "J1", "J2", valve_type="PRV", initial_setting=5.0)
    model.add_control(
        "close_pump_at_one_hour",
        Control(
            SimTimeCondition(model, "=", 3600),
            ControlAction(model.get_link("PU1"), "status", LinkStatus.Closed),
        ),
    )
    original_control = str(model.get_control("close_pump_at_one_hour"))
    mapper = WNTRModelMapper(
        parameter_bindings=[
            WNTRParameterBinding("PU1", "pump_speed", "speed"),
            WNTRParameterBinding("PU1", "initial_status", "pump_status"),
            WNTRParameterBinding("V1", "initial_status", "valve_status"),
            WNTRParameterBinding("V1", "valve_setting", "setting"),
        ]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    def realize(scenario_id, speed, pump_status, valve_status, setting):
        return uncertain_model.realize(
            Scenario(
                values={
                    "speed": speed,
                    "pump_status": pump_status,
                    "valve_status": valve_status,
                    "setting": setting,
                },
                id=scenario_id,
            )
        ).model

    first = realize("first", 1.5, "CLOSED", "CLOSED", 15.0)
    second = realize("second", 0.5, "OPEN", "ACTIVE", 10.0)

    assert first is not second
    assert first.get_link("PU1").speed_timeseries.base_value == pytest.approx(1.5)
    assert first.get_link("PU1").initial_status == LinkStatus.Closed
    assert first.get_link("V1").initial_status == LinkStatus.Closed
    assert first.get_link("V1").initial_setting == pytest.approx(15.0)
    assert second.get_link("PU1").speed_timeseries.base_value == pytest.approx(0.5)
    assert second.get_link("PU1").initial_status == LinkStatus.Open
    assert second.get_link("V1").initial_status == LinkStatus.Active
    assert second.get_link("V1").initial_setting == pytest.approx(10.0)
    assert model.get_link("PU1").speed_timeseries.base_value == pytest.approx(1.0)
    assert model.get_link("PU1").initial_status == LinkStatus.Open
    assert model.get_link("V1").initial_status == LinkStatus.Active
    assert str(first.get_control("close_pump_at_one_hour")) == original_control
    assert str(second.get_control("close_pump_at_one_hour")) == original_control
    assert str(model.get_control("close_pump_at_one_hour")) == original_control


def test_pump_curve_head_multiplier_maps_to_isolated_realizations():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model()
    points = [(0.0, 30.0), (1.0, 20.0), (2.0, 8.0)]
    model.add_curve("pump_curve", "HEAD", points)
    model.add_pump("PU1", "R1", "J1", pump_type="HEAD", pump_parameter="pump_curve")
    original_points = list(model.get_curve("pump_curve").points)

    mapper = WNTRModelMapper(
        parameter_bindings=[
            WNTRParameterBinding("PU1", "pump_curve_head_multiplier", "curve_scale")
        ]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )
    uncertain_model = mapper.map(specification, model)

    first = uncertain_model.realize(
        Scenario(values={"curve_scale": 1.5}, id="scaled-up")
    ).model
    second = uncertain_model.realize(
        Scenario(values={"curve_scale": 0.5}, id="scaled-down")
    ).model

    assert first is not second
    assert first.get_curve("pump_curve").points == [
        (0.0, 45.0),
        (1.0, 30.0),
        (2.0, 12.0),
    ]
    assert second.get_curve("pump_curve").points == [
        (0.0, 15.0),
        (1.0, 10.0),
        (2.0, 4.0),
    ]
    assert first.get_curve("pump_curve") is not second.get_curve("pump_curve")
    assert model.get_curve("pump_curve").points == original_points


def _make_model_with_demand_profiles() -> wntr.network.WaterNetworkModel:
    model = _make_model()
    model.options.time.duration = 2 * 3600
    model.options.time.pattern_timestep = 3600
    model.options.time.hydraulic_timestep = 900
    model.add_pattern("baseline", [1.0, 0.5])
    model.add_pattern("weekend", [0.75, 1.25])
    model.get_node("J1").demand_timeseries_list[0].pattern_name = "baseline"
    return model


def test_demand_multiplier_preserves_junction_pattern_and_scenario_provenance():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_demand_profiles()
    original_pattern = list(model.get_pattern("baseline").multipliers)
    scenario = Scenario(
        values={"demand_scale": 1.5},
        id="demand-sample",
        metadata={"branch": "synthetic-high"},
        weight=0.125,
    )
    mapper = WNTRModelMapper(
        parameter_bindings=[
            WNTRParameterBinding("J1", "base_demand_multiplier", "demand_scale")
        ]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    realized = mapper.map(specification, model).realize(scenario)
    demand = realized.model.get_node("J1").demand_timeseries_list[0]

    assert demand.base_value == pytest.approx(3.0)
    assert demand.pattern_name == "baseline"
    assert list(realized.model.get_pattern("baseline").multipliers) == original_pattern
    assert realized.scenario is scenario
    assert realized.scenario.weight == pytest.approx(0.125)
    assert realized.scenario.metadata == {"branch": "synthetic-high"}
    assert model.get_node("J1").demand_timeseries_list[0].base_value == pytest.approx(
        2.0
    )


def test_sampling_plan_dependence_and_design_weights_survive_wntr_mapping():
    from hydroforge.sampling import SamplingPlan
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    specification = UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                key: {
                    "nominal_value": 1.0,
                    "type": "NUMERICAL",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 0.0, "std_dev": 0.05},
                            }
                        },
                    },
                }
                for key in ("demand_scale", "correlated_factor")
            },
            "dependence": {
                "demand_factors": {
                    "parameters": ["demand_scale", "correlated_factor"],
                    # Synthetic assumption for test coverage; not empirical.
                    "correlation": [[1.0, 0.8], [0.8, 1.0]],
                }
            },
        }
    )
    scenarios = list(SamplingPlan(seed=31).generate(specification, n=8))
    model = _make_model_with_demand_profiles()
    model.add_junction("J2", base_demand=3.0, elevation=10.0)
    model.add_pipe("P2", "R1", "J2", length=100.0, diameter=0.2, roughness=100.0)
    uncertain_model = WNTRModelMapper(
        parameter_bindings=[
            WNTRParameterBinding("J1", "base_demand_multiplier", "demand_scale"),
            WNTRParameterBinding("J2", "base_demand_multiplier", "correlated_factor"),
        ]
    ).map(specification, model)

    assert all(
        scenario.weight == pytest.approx(1.0 / len(scenarios)) for scenario in scenarios
    )
    for scenario in scenarios:
        realization = uncertain_model.realize(scenario)
        assert realization.scenario is scenario
        assert realization.scenario.values == scenario.values
        assert realization.scenario.weight == scenario.weight
        assert realization.model.get_node("J1").demand_timeseries_list[
            0
        ].base_value == pytest.approx(2.0 * scenario.values["demand_scale"])
        assert realization.model.get_node("J2").demand_timeseries_list[
            0
        ].base_value == pytest.approx(3.0 * scenario.values["correlated_factor"])


def test_profile_alignment_uses_effective_wntr_hydraulic_timestep():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_demand_profiles()
    model.options.time.duration = 3600
    model.options.time.pattern_timestep = 900
    model.options.time.hydraulic_timestep = 3600
    model.options.time.report_timestep = 900
    model.add_pattern("quarter_hour", [1.0, 0.9, 0.8, 0.7])
    mapper = WNTRModelMapper(
        parameter_bindings=[WNTRParameterBinding("J1", "demand_profile", "profile")]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    realized = (
        mapper.map(specification, model)
        .realize(Scenario(values={"profile": "quarter_hour"}, id="quarter-hour"))
        .model
    )

    assert (
        realized.get_node("J1").demand_timeseries_list[0].pattern_name == "quarter_hour"
    )
    assert list(realized.get_pattern("quarter_hour").multipliers) == [
        1.0,
        0.9,
        0.8,
        0.7,
    ]


def test_non_wrapping_single_multiplier_demand_profile_remains_constant_through_endpoint():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_demand_profiles()
    model.options.time.duration = 48 * 3600
    model.options.time.pattern_timestep = 3600
    model.options.time.hydraulic_timestep = 3600
    model.options.time.report_timestep = 3600
    model.add_pattern("constant", [1.25])
    model.get_pattern("constant").wrap = False
    mapper = WNTRModelMapper(
        parameter_bindings=[WNTRParameterBinding("J1", "demand_profile", "profile")]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    realized = (
        mapper.map(specification, model)
        .realize(Scenario(values={"profile": "constant"}, id="constant-profile"))
        .model
    )
    pattern = realized.get_pattern("constant")

    assert realized.get_node("J1").demand_timeseries_list[0].pattern_name == "constant"
    assert pattern.wrap is False
    assert list(pattern.multipliers) == pytest.approx([1.25])
    assert [pattern.at(time) for time in (0, 24 * 3600, 48 * 3600)] == pytest.approx(
        [1.25, 1.25, 1.25]
    )


def test_wrapped_daily_demand_profile_can_cover_a_two_day_simulation():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_demand_profiles()
    model.options.time.duration = 48 * 3600
    model.options.time.pattern_timestep = 3600
    model.options.time.hydraulic_timestep = 3600
    model.options.time.report_timestep = 3600
    daily_multipliers = [1.0 + hour / 24 for hour in range(24)]
    model.add_pattern("daily", daily_multipliers)
    mapper = WNTRModelMapper(
        parameter_bindings=[WNTRParameterBinding("J1", "demand_profile", "profile")]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    realized = (
        mapper.map(specification, model)
        .realize(Scenario(values={"profile": "daily"}, id="daily-profile"))
        .model
    )
    pattern = realized.get_pattern("daily")

    assert realized.get_node("J1").demand_timeseries_list[0].pattern_name == "daily"
    assert pattern.wrap is True
    assert list(pattern.multipliers) == pytest.approx(daily_multipliers)
    assert pattern.at(0) == pytest.approx(pattern.at(24 * 3600))
    assert pattern.at(0) == pytest.approx(pattern.at(48 * 3600))


def test_non_wrapping_demand_profile_must_cover_the_simulation_horizon():
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
        WNTRParameterBinding,
    )

    model = _make_model_with_demand_profiles()
    model.options.time.duration = 48 * 3600
    model.options.time.pattern_timestep = 3600
    model.options.time.hydraulic_timestep = 3600
    model.options.time.report_timestep = 3600
    model.add_pattern("one_day", [1.0] * 24)
    model.get_pattern("one_day").wrap = False
    adapter = WNTRParameterAdapter(
        [WNTRParameterBinding("J1", "demand_profile", "profile")]
    )

    with pytest.raises(
        ParameterApplicationError, match="cover the simulation duration"
    ):
        adapter.apply(model, {"profile": "one_day"})


def test_public_mapper_rejects_non_wrapping_profile_short_at_pattern_start_endpoint():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_demand_profiles()
    model.options.time.duration = 3600
    model.options.time.pattern_timestep = 3600
    model.options.time.hydraulic_timestep = 3600
    model.options.time.report_timestep = 3600
    model.options.time.pattern_start = 3600
    model.add_pattern("shifted_two_step", [1.0, 0.75])
    model.get_pattern("shifted_two_step").wrap = False
    mapper = WNTRModelMapper(
        parameter_bindings=[WNTRParameterBinding("J1", "demand_profile", "profile")]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    # WNTR looks up demand at sim_time + pattern_start, including duration.
    assert (
        model.get_pattern("shifted_two_step").at(
            model.options.time.duration + model.options.time.pattern_start
        )
        == 0.0
    )
    with pytest.raises(ParameterApplicationError, match="expected at least 3"):
        mapper.map(specification, model).realize(
            Scenario(values={"profile": "shifted_two_step"}, id="shifted-profile")
        )


def test_scenario_selects_a_complete_named_demand_profile():
    from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding

    model = _make_model_with_demand_profiles()
    mapper = WNTRModelMapper(
        parameter_bindings=[WNTRParameterBinding("J1", "demand_profile", "profile")]
    )
    specification = UncertaintySpecification.from_dict(
        {"schema_version": "1.0", "sensors": {}}
    )

    realized = (
        mapper.map(specification, model)
        .realize(Scenario(values={"profile": "weekend"}, id="weekend-profile"))
        .model
    )
    demand = realized.get_node("J1").demand_timeseries_list[0]

    assert demand.pattern_name == "weekend"
    assert list(realized.get_pattern("weekend").multipliers) == [0.75, 1.25]
    assert model.get_node("J1").demand_timeseries_list[0].pattern_name == "baseline"


def test_invalid_demand_profile_alignment_fails_before_model_mutation():
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
        WNTRParameterBinding,
    )

    model = _make_model_with_demand_profiles()
    model.options.time.hydraulic_timestep = 1000
    adapter = WNTRParameterAdapter(
        [
            WNTRParameterBinding("J1", "base_demand_multiplier", "scale"),
            WNTRParameterBinding("J1", "demand_profile", "profile"),
        ]
    )

    with pytest.raises(ParameterApplicationError, match="hydraulic timestep"):
        adapter.apply(model, {"scale": 2.0, "profile": "weekend"})

    assert model.get_node("J1").demand_timeseries_list[0].base_value == pytest.approx(
        2.0
    )
    assert model.get_node("J1").demand_timeseries_list[0].pattern_name == "baseline"


def test_invalid_demand_profile_length_and_multiplier_fail_atomically():
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
        WNTRParameterBinding,
    )

    model = _make_model_with_demand_profiles()
    model.add_pattern("too_short", [1.0, 0.5])
    model.get_pattern("too_short").wrap = False
    adapter = WNTRParameterAdapter(
        [
            WNTRParameterBinding("J1", "base_demand_multiplier", "scale"),
            WNTRParameterBinding("J1", "demand_profile", "profile"),
        ]
    )
    demand = model.get_node("J1").demand_timeseries_list[0]

    with pytest.raises(ParameterApplicationError, match="expected at least 3"):
        adapter.apply(model, {"scale": 2.0, "profile": "too_short"})
    assert demand.base_value == pytest.approx(2.0)
    assert demand.pattern_name == "baseline"

    with pytest.raises(ParameterApplicationError, match="non-negative"):
        adapter.apply(model, {"scale": -1.0, "profile": "weekend"})
    assert demand.base_value == pytest.approx(2.0)
    assert demand.pattern_name == "baseline"

    with pytest.raises(ParameterApplicationError, match="unknown demand profile"):
        adapter.apply(model, {"scale": 2.0, "profile": "missing"})
    assert demand.base_value == pytest.approx(2.0)
    assert demand.pattern_name == "baseline"


def test_demand_profile_requires_a_junction_target_before_mutation():
    from hydroforge.wdn_modelling.uncertainty.parameters import (
        ParameterApplicationError,
        WNTRParameterAdapter,
        WNTRParameterBinding,
    )

    model = _make_model_with_demand_profiles()
    adapter = WNTRParameterAdapter(
        [
            WNTRParameterBinding("J1", "base_demand_multiplier", "scale"),
            WNTRParameterBinding("P1", "demand_profile", "profile"),
        ]
    )

    with pytest.raises(ParameterApplicationError, match="expected Junction"):
        adapter.apply(model, {"scale": 2.0, "profile": "weekend"})

    assert model.get_node("J1").demand_timeseries_list[0].base_value == pytest.approx(
        2.0
    )
    assert model.get_node("J1").demand_timeseries_list[0].pattern_name == "baseline"
