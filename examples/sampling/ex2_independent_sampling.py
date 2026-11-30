"""Example: independent sampling of generic continuous and discrete parameters.

This example is simulator-agnostic.  It builds an uncertainty specification
with one continuous and one discrete parameter, samples them independently
through a Monte Carlo SamplingPlan, and prints the resulting scenarios.
"""

from __future__ import annotations

from rich import print as rprint

from hydroforge.sampling import SamplingPlan, SamplingStrategy
from hydroforge.uncertainty.specification import UncertaintySpecification


def _specification() -> UncertaintySpecification:
    return UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                "pipe_diameter_mm": {
                    "nominal_value": 150.0,
                    "type": "NUMERICAL",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 0.0, "std_dev": 5.0},
                            }
                        },
                    },
                },
                "pump_count": {
                    "nominal_value": 2,
                    "type": "DISCRETE",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "DiscreteUniform",
                                "parameters": {"lower": -1, "upper": 1},
                            }
                        },
                    },
                },
            },
        }
    )


def main() -> None:
    rprint("[bold blue]Independent continuous + discrete sampling[/bold blue]")
    spec = _specification()
    plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=42)
    n = 8
    scenarios = list(plan.generate(spec, n=n))
    rprint(f"Generated {len(scenarios)} scenarios (weight = 1/{n} each)")
    for scenario in scenarios:
        rprint(
            f"{scenario.id[:12]}  diameter={scenario.values['pipe_diameter_mm']:.2f}  "
            f"pumps={scenario.values['pump_count']}  weight={scenario.weight:.4f}"
        )


if __name__ == "__main__":
    main()
