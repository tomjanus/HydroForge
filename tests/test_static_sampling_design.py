"""Tests for the static sampling design protocol (issue #77)."""

from __future__ import annotations

import pytest

from hydroforge.sampling import (
    StaticSamplingDesign,
    Scenario,
    consume_static_design,
    StaticSamplingPlan,
)


def test_protocol_runtime_checkable():
    class Good:
        def generate(self, n):
            return []

    assert isinstance(Good(), StaticSamplingDesign)


def test_custom_design_completeness_and_weight():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield Scenario(
                    values={"x": float(i), "y": float(i + 1)},
                    id=f"s-{i}",
                    metadata={
                        "effective_seed": 42,
                        "provenance": {"sampler": "custom"},
                    },
                    weight=1.0 / n,
                )

    design = Design()
    scenarios = consume_static_design(design, n=4, expected_parameter_names=["x", "y"])
    assert len(scenarios) == 4
    for sc in scenarios:
        assert set(sc.values) == {"x", "y"}
        assert sc.weight == pytest.approx(1.0 / 4.0)
        assert sc.design_weight == pytest.approx(1.0 / 4.0)
        assert sc.metadata["effective_seed"] == 42
        assert "provenance" in sc.metadata


def test_invalid_incomplete_scenario_fails():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield Scenario(
                    values={"x": float(i)},
                    id=f"s-{i}",
                    metadata={"effective_seed": 1, "provenance": {}},
                    weight=1.0 / n,
                )

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_invalid_weight_fails():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield Scenario(
                    values={"x": float(i), "y": float(i)},
                    id=f"s-{i}",
                    metadata={"effective_seed": 1, "provenance": {}},
                    weight=float("nan"),
                )

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_plan_generate():
    class Design:
        def generate(self, specification=None, n=1):
            for i in range(n):
                yield Scenario(
                    values={"x": float(i)},
                    id=f"s-{i}",
                    metadata={"seed": 7, "provenance": {}},
                    weight=1.0 / n,
                )

    plan = StaticSamplingPlan(
        design=Design(), specification=None, expected_parameters=["x"]
    )
    scenarios = list(plan.generate(n=3))
    assert len(scenarios) == 3


def test_non_scenario_fails():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield {"values": {"x": i}}

    design = Design()
    with pytest.raises(TypeError):
        consume_static_design(design, n=1, expected_parameter_names=["x"])


def test_metadata_missing_fails():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield Scenario(
                    values={"x": float(i)},
                    id=f"s-{i}",
                    metadata=None,
                    weight=1.0 / n,
                )

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=1, expected_parameter_names=["x"])
