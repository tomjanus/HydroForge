#!/usr/bin/env python3
"""Run a bounded, synthetic extended-period WNTR uncertainty example."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Any

import wntr

from hydroforge.sampling import SamplingPlan
from hydroforge.uncertainty.specification import UncertaintySpecification
from hydroforge.wdn_modelling.uncertainty.parameters import WNTRParameterBinding
from hydroforge.wdn_modelling.uncertainty.wntr_mapping import WNTRModelMapper

SCENARIO_COUNT = 4
RANDOM_SEED = 2026


def _numerical_parameter(
    nominal_value: float, standard_deviation: float
) -> dict[str, Any]:
    return {
        "nominal_value": nominal_value,
        "type": "NUMERICAL",
        "uncertainty": {
            "type": "Additive",
            "parameters": {
                "distribution": {
                    "type": "Normal",
                    "parameters": {"mean": 0.0, "std_dev": standard_deviation},
                }
            },
        },
    }


def build_specification() -> UncertaintySpecification:
    """Define synthetic inputs; assumptions are illustrative, not empirical."""
    return UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                "tank_initial_level": _numerical_parameter(36.5, 0.3),
                "pump_head_multiplier": _numerical_parameter(1.0, 0.01),
                "valve_setting": _numerical_parameter(30.48, 0.25),
                "junction_10_factor": _numerical_parameter(1.0, 0.04),
                "junction_11_factor": _numerical_parameter(1.0, 0.04),
                "demand_profile": {
                    "nominal_value": "weekday_profile",
                    "type": "CATEGORICAL",
                },
                "valve_status": {"nominal_value": "ACTIVE", "type": "CATEGORICAL"},
            },
            "dependence": {
                "junction_demand_factors": {
                    "parameters": ["junction_10_factor", "junction_11_factor"],
                    # Synthetic illustrative latent correlation; not empirically fitted.
                    "correlation": [[1.0, 0.6], [0.6, 1.0]],
                }
            },
            "scenarios": [
                {
                    "name": "weekday_valve_active",
                    "probability": 0.25,
                    "values": {
                        "demand_profile": "weekday_profile",
                        "valve_status": "ACTIVE",
                    },
                },
                {
                    "name": "weekday_valve_closed",
                    "probability": 0.25,
                    "values": {
                        "demand_profile": "weekday_profile",
                        "valve_status": "CLOSED",
                    },
                },
                {
                    "name": "weekend_valve_active",
                    "probability": 0.25,
                    "values": {
                        "demand_profile": "weekend_profile",
                        "valve_status": "ACTIVE",
                    },
                },
                {
                    "name": "weekend_valve_closed",
                    "probability": 0.25,
                    "values": {
                        "demand_profile": "weekend_profile",
                        "valve_status": "CLOSED",
                    },
                },
            ],
        }
    )


def build_model() -> wntr.network.WaterNetworkModel:
    """Load the repository fixture and configure a two-hour synthetic run."""
    repository_root = (
        Path(__file__).resolve().parents[1] if "__file__" in globals() else Path.cwd()
    )
    model_path = repository_root / "tests" / "base_networks" / "Net1.inp"
    model = wntr.network.WaterNetworkModel(str(model_path))
    model.options.time.duration = 2 * 60 * 60
    model.options.time.hydraulic_timestep = 15 * 60
    model.options.time.pattern_timestep = 60 * 60
    model.options.time.pattern_start = 0

    model.add_pattern("weekday_profile", [1.0, 1.15])
    model.add_pattern("weekend_profile", [0.85, 0.95])
    for junction_name in model.junction_name_list:
        for demand in model.get_node(junction_name).demand_timeseries_list:
            demand.pattern_name = "weekday_profile"

    # Add a PRV in parallel with a fixture pipe so valve state/settings are mapped.
    model.add_valve(
        "V1",
        "10",
        "11",
        valve_type="PRV",
        initial_setting=30.48,
    )
    return model


def _run_in_temporary_directory(realization: Any) -> Any:
    """Keep EPANET/WNTR runtime files out of the user's working directory."""
    original_directory = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="hydroforge-wntr-example-") as temp_dir:
        try:
            os.chdir(temp_dir)
            return realization.run()
        finally:
            os.chdir(original_directory)


def run_example() -> list[dict[str, object]]:
    """Sample and run four reproducible extended-period WNTR realizations."""
    specification = build_specification()
    scenarios = list(
        SamplingPlan(seed=RANDOM_SEED).generate(
            specification,
            n=SCENARIO_COUNT,
            branch_allocation="stratified",
            branch_counts={
                "weekday_valve_active": 1,
                "weekday_valve_closed": 1,
                "weekend_valve_active": 1,
                "weekend_valve_closed": 1,
            },
        )
    )
    bindings = [
        WNTRParameterBinding("2", "initial_level", "tank_initial_level"),
        WNTRParameterBinding("9", "pump_curve_head_multiplier", "pump_head_multiplier"),
        WNTRParameterBinding("V1", "initial_status", "valve_status"),
        WNTRParameterBinding("V1", "valve_setting", "valve_setting"),
        WNTRParameterBinding("10", "demand_profile", "demand_profile"),
        WNTRParameterBinding("10", "base_demand_multiplier", "junction_10_factor"),
        WNTRParameterBinding("11", "base_demand_multiplier", "junction_11_factor"),
    ]
    uncertain_model = WNTRModelMapper(parameter_bindings=bindings).map(
        specification, build_model()
    )

    results: list[dict[str, object]] = []
    for scenario in scenarios:
        realization = uncertain_model.realize(scenario)
        simulation = _run_in_temporary_directory(realization)
        pressure = simulation.raw_results.raw.node["pressure"]
        summary = {
            "scenario_id": scenario.id,
            "branch": scenario.metadata.get("branch"),
            "profile": scenario.values["demand_profile"],
            "pump_head_multiplier": scenario.values["pump_head_multiplier"],
            "valve_status": scenario.values["valve_status"],
            "valve_setting": scenario.values["valve_setting"],
            "tank_initial_level": scenario.values["tank_initial_level"],
            "junction_10_factor": scenario.values["junction_10_factor"],
            "junction_11_factor": scenario.values["junction_11_factor"],
            "junction_10_final_pressure": float(pressure["10"].iloc[-1]),
            "scenario_weight": scenario.weight,
        }
        results.append(summary)
        print(
            f"{summary['branch']}: profile={summary['profile']}, "
            f"pump curve head multiplier={summary['pump_head_multiplier']:.3f}, "
            f"valve={summary['valve_status']} (setting={summary['valve_setting']:.2f}), "
            f"junction factors=({summary['junction_10_factor']:.3f}, "
            f"{summary['junction_11_factor']:.3f}), "
            f"final pressure at node 10={summary['junction_10_final_pressure']:.3f}"
        )

    print(f"Completed {len(results)} bounded synthetic WNTR scenarios")
    return results


def main() -> None:
    global EXAMPLE_RESULTS
    EXAMPLE_RESULTS = run_example()


EXAMPLE_RESULTS: list[dict[str, object]] = []

if __name__ == "__main__":
    main()
