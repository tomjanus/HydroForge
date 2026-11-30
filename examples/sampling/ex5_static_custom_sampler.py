"""Example: a user-written static sampler using the public protocol.

No plugin loading or adaptive feedback is used.  The user is responsible for
the statistical validity of the design.
"""

from __future__ import annotations

from rich import print as rprint

from hydroforge.sampling import (
    Scenario,
    StaticSamplingPlan,
    consume_static_design,
)


class GridSampler:
    """A tiny deterministic static design (not a recommended production method)."""

    def generate(self, n, *, specification=None, parameters=None):
        for i in range(n):
            yield Scenario(
                values={"x": float(i), "y": float(i + 1)},
                id=f"grid-{i}",
                metadata={
                    "effective_seed": 0,
                    "provenance": {"sampler": "GridSampler"},
                },
                weight=1.0 / n,
            )


def main() -> None:
    rprint("[bold blue]Static custom sampler (public protocol)[/bold blue]")
    design = GridSampler()
    scenarios = consume_static_design(
        design,
        n=4,
        expected_parameter_names=["x", "y"],
    )
    rprint(f"Generated {len(scenarios)} scenarios")
    for scenario in scenarios:
        rprint(
            f"{scenario.id}  x={scenario.values['x']:.1f}  "
            f"y={scenario.values['y']:.1f}  weight={scenario.weight:.4f}"
        )

    # The same design can be wrapped in a plan for repeated use.
    plan = StaticSamplingPlan(design=design, expected_parameters=["x", "y"])
    replayed = list(plan.generate(n=2))
    rprint(f"Replayed {len(replayed)} scenarios through StaticSamplingPlan")


if __name__ == "__main__":
    main()
