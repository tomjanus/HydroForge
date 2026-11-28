"""Example: finite conditional scenarios with IID and stratified weights.

The example uses a generic pipe-failure scenario.  A backend mapper must
translate the generic failure values below into simulator-specific pipes or
components; HydroForge keeps that mapping out of the uncertainty definition.
"""

from __future__ import annotations

from collections import Counter

from rich import print as rprint

from hydroforge.sampling import SamplingPlan, SamplingStrategy
from hydroforge.uncertainty.specification import UncertaintySpecification


def _specification() -> UncertaintySpecification:
    return UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                "demand": {
                    "nominal_value": 100.0,
                    "type": "NUMERICAL",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 0.0, "std_dev": 10.0},
                            }
                        },
                    },
                },
                "failure_state": {
                    "nominal_value": 0,
                    "type": "DISCRETE",
                    "uncertainty": {"type": "NoUncertainty"},
                },
            },
            "scenarios": [
                {
                    "name": "intact",
                    "probability": 0.9,
                    "values": {"failure_state": 0},
                },
                {
                    "name": "failed",
                    "probability": 0.1,
                    "values": {"failure_state": 1},
                    "overrides": {
                        "demand": {
                            "nominal_value": 100.0,
                            "type": "NUMERICAL",
                            "uncertainty": {
                                "type": "Additive",
                                "parameters": {
                                    "distribution": {
                                        "type": "Normal",
                                        "parameters": {
                                            "mean": 0.0,
                                            "std_dev": 25.0,
                                        },
                                    }
                                },
                            },
                        }
                    },
                },
            ],
        }
    )


def main() -> None:
    rprint("[bold blue]Finite conditional scenarios (pipe failure)[/bold blue]")
    rprint(
        "Generic failure_state values require a backend mapper to target "
        "simulator-specific pipes/components."
    )
    spec = _specification()

    # IID mixture interpretation.
    plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=11)
    n = 1000
    iid = list(plan.generate(spec, n=n, branch_allocation="iid"))
    counts = Counter(s.metadata["branch"] for s in iid)
    rprint(f"\nIID mode: {len(iid)} scenarios, weights = 1/{n}")
    for name in ("intact", "failed"):
        rprint(f"  {name}: count={counts[name]}, weight={iid[0].weight:.6f}")
    rprint("  (a finite run may omit a low-probability branch)")

    # Branch-stratified interpretation.
    counts_map = {"intact": 9, "failed": 1}
    stratified = list(
        plan.generate(
            spec,
            branch_allocation="stratified",
            branch_counts=counts_map,
        )
    )
    rprint(f"\nStratified mode: {len(stratified)} scenarios")
    for name in ("intact", "failed"):
        branch_scenarios = [s for s in stratified if s.metadata["branch"] == name]
        p = 0.9 if name == "intact" else 0.1
        k = counts_map[name]
        rprint(f"  {name}: count={k}, weight={p / k:.6f} each")
    weighted_mean_state = sum(s.weight * s.values["failure_state"] for s in stratified)
    rprint(f"  weighted mean failure_state = {weighted_mean_state:.4f} (target 0.1)")


if __name__ == "__main__":
    main()
