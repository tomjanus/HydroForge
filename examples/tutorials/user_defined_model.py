"""Simulator-independent example of HydroForge's generic model mapping API.

Run from the repository root with ``PYTHONPATH=src``. The tiny arithmetic
model demonstrates the API only; it is not a hydraulic model.
"""

from __future__ import annotations

import copy
from typing import Any

from hydroforge.sampling import SamplingPlan, SamplingStrategy
from hydroforge.uncertainty.specification import UncertaintySpecification
from hydroforge.wdn_modelling import GenericModelMapper


def build_specification() -> UncertaintySpecification:
    """Create a schema 3.0 specification with one uncertain gain."""
    return UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                "gain": {
                    "nominal_value": 1.0,
                    "type": "NUMERICAL",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 0.0, "std_dev": 0.1},
                            }
                        },
                    },
                }
            },
        }
    )


def apply_scenario(
    model: dict[str, float], scenario: Any, specification: UncertaintySpecification
) -> None:
    """Apply the sampled gain to this realization's copied model."""
    model["gain"] = float(scenario.values["gain"])


def run_model(model: dict[str, float]) -> dict[str, float]:
    """Run a deterministic toy calculation, not a simulator."""
    return {"output": model["gain"] * model["input"]}


def main() -> None:
    specification = build_specification()
    plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=42)
    scenarios = plan.generate(specification, n=4)

    mapper = GenericModelMapper(
        clone_model=copy.deepcopy,
        apply_parameters=apply_scenario,
        run_model=run_model,
    )
    uncertain_model = mapper.map(
        specification,
        {"gain": 1.0, "input": 2.0},
    )

    for scenario in scenarios:
        result = uncertain_model.realize(scenario).run()
        print(
            f"{scenario.id}: gain={scenario.values['gain']:.6f}, "
            f"output={result.raw_results['output']:.6f}"
        )


if __name__ == "__main__":
    main()
