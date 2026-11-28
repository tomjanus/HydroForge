"""Example: two continuous parameters in a named Gaussian-copula group.

The correlation matrix is a *latent* normal correlation.  It is not promised
to equal the observed Pearson correlation after the marginal transforms.
"""

from __future__ import annotations

import numpy as np
from rich import print as rprint

from hydroforge.sampling import SamplingPlan, SamplingStrategy
from hydroforge.uncertainty.specification import UncertaintySpecification


def _specification() -> UncertaintySpecification:
    return UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                "x": {
                    "nominal_value": 0.0,
                    "type": "NUMERICAL",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 0.0, "std_dev": 1.0},
                            }
                        },
                    },
                },
                "y": {
                    "nominal_value": 0.0,
                    "type": "NUMERICAL",
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 0.0, "std_dev": 1.0},
                            }
                        },
                    },
                },
            },
            "dependence": {
                "latent": {
                    "parameters": ["x", "y"],
                    "correlation": [[1.0, 0.8], [0.8, 1.0]],
                }
            },
        }
    )


def main() -> None:
    rprint(
        "[bold blue]Gaussian-copula dependence (Monte Carlo SamplingPlan)[/bold blue]"
    )
    spec = _specification()
    plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=7)
    n = 128
    scenarios = list(plan.generate(spec, n=n))
    xs = np.asarray([s.values["x"] for s in scenarios])
    ys = np.asarray([s.values["y"] for s in scenarios])
    rprint(f"Generated {len(scenarios)} scenarios")
    rprint(f"Weight sum: {sum(s.weight for s in scenarios):.6f}")
    rprint("Latent correlation (input): 0.80")
    rprint(
        f"Observed sample correlation: {np.corrcoef(xs, ys)[0, 1]:.3f} (illustrative)"
    )
    rprint("Note: latent correlation is not an observed-correlation promise.")
    rprint("Note: n is illustrative only; not a statistically adequate sample.")


if __name__ == "__main__":
    main()
