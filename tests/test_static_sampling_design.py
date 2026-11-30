"""Tests for the static sampling design protocol (issue #77)."""

from __future__ import annotations

import pytest

from hydroforge.sampling import (
    StaticSamplingDesign,
    Scenario,
    consume_static_design,
    StaticSamplingPlan,
    iter_static_design,
    validate_scenario,
    validate_static_design_output,
    is_static_sampling_design,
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


def _scenario(i, n, weight=1.0, metadata=None):
    if metadata is None:
        metadata = {"seed": 1, "provenance": {}}
    return Scenario(
        values={"x": float(i), "y": float(i + 1)},
        id=f"s-{i}",
        metadata=metadata,
        weight=weight if weight is not None else 1.0 / n,
    )


def test_import_export_parity():
    import hydroforge.sampling as pkg
    import hydroforge.sampling.protocol as proto

    assert set(proto.__all__).issubset(set(pkg.__all__))
    for name in pkg.__all__:
        assert hasattr(pkg, name), name
    for name in proto.__all__:
        assert hasattr(proto, name), name


def test_removed_alias_modules_cannot_be_imported():
    import importlib

    for mod in (
        "custom",
        "design",
        "designs",
        "protocols",
        "sampling_design",
        "static",
        "static_design",
    ):
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(f"hydroforge.sampling.{mod}")


def test_protocol_runtime_checkable_callable():
    class Good:
        def generate(self, n):
            return []

    assert isinstance(Good(), StaticSamplingDesign)
    assert is_static_sampling_design(Good())


def test_count_mismatch_too_few():
    class Design:
        def generate(self, n):
            for i in range(n - 1):
                yield _scenario(i, n)

    design = Design()
    with pytest.raises(ValueError, match="yielded"):
        consume_static_design(design, n=3, expected_parameter_names=["x", "y"])


def test_count_mismatch_too_many():
    class Design:
        def generate(self, n):
            for i in range(n + 1):
                yield _scenario(i, n + 1)

    design = Design()
    with pytest.raises(ValueError, match="more than"):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_invalid_weight_negative():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield _scenario(i, n, weight=-1.0)

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_invalid_weight_nan():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield _scenario(i, n, weight=float("nan"))

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_invalid_weight_inf():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield _scenario(i, n, weight=float("inf"))

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_invalid_weight_non_numeric():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield _scenario(i, n, weight="bad")

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])


def test_validate_scenario_missing_metadata():
    sc = Scenario(
        values={"x": 1.0, "y": 2.0},
        id="s-0",
        metadata=None,
        weight=1.0,
    )
    with pytest.raises(ValueError):
        validate_scenario(sc, expected_parameter_names=["x", "y"])


def test_validate_static_design_output_count():
    scenarios = [_scenario(i, 2) for i in range(2)]
    out = validate_static_design_output(
        scenarios, expected_parameter_names=["x", "y"], n=2
    )
    assert len(out) == 2
    with pytest.raises(ValueError):
        validate_static_design_output(
            scenarios, expected_parameter_names=["x", "y"], n=3
        )


def test_iter_static_design_lazy_and_values():
    class Design:
        def generate(self, n):
            for i in range(n):
                yield _scenario(i, n)

    design = Design()
    gen = iter_static_design(design, n=3, expected_parameter_names=["x", "y"])
    first = next(gen)
    assert first.values["x"] == 0.0
    rest = list(gen)
    assert len(rest) == 2


def test_iter_static_design_count_mismatch():
    class Design:
        def generate(self, n):
            for i in range(n + 1):
                yield _scenario(i, n + 1)

    design = Design()
    gen = iter_static_design(design, n=2, expected_parameter_names=["x", "y"])
    with pytest.raises(ValueError):
        list(gen)


def test_user_code_typeerror_propagates():
    class Design:
        def generate(self, n):
            for i in range(n):
                if i == 1:
                    raise TypeError("user boom")
                yield _scenario(i, n)

    design = Design()
    with pytest.raises(TypeError, match="user boom"):
        consume_static_design(design, n=3, expected_parameter_names=["x", "y"])


def test_plan_generate_stored_spec():
    class Design:
        def generate(self, specification=None, n=1):
            for i in range(n):
                yield Scenario(
                    values={"x": float(i)},
                    id=f"s-{i}",
                    metadata={"seed": 7, "provenance": {}},
                    weight=1.0 / n,
                )

    plan = StaticSamplingPlan(design=Design(), expected_parameters=["x"])
    scenarios = list(plan.generate(n=3))
    assert len(scenarios) == 3


def test_is_static_sampling_design_false_for_plain():
    assert not is_static_sampling_design(42)


def test_positional_only_signature():
    class Design:
        def generate(self, n, /):
            for i in range(n):
                yield _scenario(i, n)

    design = Design()
    scenarios = consume_static_design(design, n=3, expected_parameter_names=["x", "y"])
    assert len(scenarios) == 3


def test_numpy_integer_count():
    import numpy as np

    class Design:
        def generate(self, n):
            for i in range(n):
                yield _scenario(i, n)

    design = Design()
    scenarios = consume_static_design(
        design, n=np.int64(3), expected_parameter_names=["x", "y"]
    )
    assert len(scenarios) == 3
    gen = iter_static_design(design, np.int64(2), expected_parameter_names=["x", "y"])
    assert len(list(gen)) == 2


def test_unknown_args_signature():
    class Design:
        def generate(self, *args):
            n = args[0]
            for i in range(n):
                yield _scenario(i, n)

    design = Design()
    scenarios = consume_static_design(design, n=2, expected_parameter_names=["x", "y"])
    assert len(scenarios) == 2


def test_ambiguous_signature_raises():
    class Design:
        def generate(self, a, b):
            return []

    design = Design()
    with pytest.raises(ValueError):
        consume_static_design(design, n=2, expected_parameter_names=["x", "y"])
