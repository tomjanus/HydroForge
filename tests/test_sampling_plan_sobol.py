"""Deterministic tests for SamplingPlan scrambled-Sobol paths (issue #76)."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest


from hydroforge.sampling import (
    SamplingPlan,
    SamplingStrategy,
    Scenario,
)
from hydroforge.uncertainty.specification import UncertaintySpecification

# Predeclared diagnostic bands / replicates (kept small and repeatable).
SOBOL_REPLICATES = 8
SOBOL_SAMPLES = 64
SOBOL_CORRELATION_BAND = (0.75, 0.85)


def _continuous_spec_doc(rho: float = 0.8, include_z: bool = True):
    parameters = {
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
    }
    if include_z:
        parameters["z"] = {
            "nominal_value": 5.0,
            "type": "NUMERICAL",
            "uncertainty": {"type": "NoUncertainty"},
        }
    doc = {
        "schema_version": "3.0",
        "parameters": parameters,
        "dependence": {
            "g": {
                "parameters": ["x", "y"],
                "correlation": [[1.0, rho], [rho, 1.0]],
            }
        },
    }
    return doc


def _spec(rho: float = 0.8, include_z: bool = True):
    return UncertaintySpecification.from_dict(
        _continuous_spec_doc(rho=rho, include_z=include_z)
    )


def _branch_spec():
    doc = _continuous_spec_doc(rho=0.8, include_z=True)
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    return UncertaintySpecification.from_dict(doc)


def test_sobol_plan_exact_count():
    spec = _spec()
    for n in (1, 2, 3, 5, 7, 13):
        scenarios = list(
            SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=19).generate(spec, n=n)
        )
        assert len(scenarios) == n
        for sc in scenarios:
            assert isinstance(sc, Scenario)
            assert set(sc.values) == {"x", "y", "z"}


def test_sobol_plan_warns_non_power_of_two():
    spec = _spec()
    plan = SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=1)
    with pytest.warns(UserWarning, match="power of 2"):
        list(plan.generate(spec, n=5))


def test_sobol_plan_dependent_copula_transform():
    spec = _spec(rho=0.8, include_z=True)
    correlations = []
    for seed in range(1, SOBOL_REPLICATES + 1):
        scenarios = list(
            SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=seed).generate(
                spec, n=SOBOL_SAMPLES
            )
        )
        xs = np.asarray([s.values["x"] for s in scenarios], dtype=float)
        ys = np.asarray([s.values["y"] for s in scenarios], dtype=float)
        correlations.append(float(np.corrcoef(xs, ys)[0, 1]))
        # Non-stochastic independent parameter keeps its nominal value.
        assert all(s.values["z"] == 5.0 for s in scenarios)
    for r in correlations:
        assert SOBOL_CORRELATION_BAND[0] <= r <= SOBOL_CORRELATION_BAND[1]


def test_sobol_plan_seed_none_effective_seed_replay():
    spec = _spec()
    first = list(
        SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=None).generate(spec, n=8)
    )
    eff = first[0].metadata["effective_seed"]
    assert isinstance(eff, int)
    second = list(
        SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=eff).generate(spec, n=8)
    )
    assert [s.values for s in first] == [s.values for s in second]


def test_sobol_plan_iid_scenario_behavior_and_weights():
    spec = _branch_spec()
    plan = SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=1)
    n = 8
    scenarios = list(plan.generate(spec, n=n, branch_allocation="iid"))
    assert len(scenarios) == n
    for sc in scenarios:
        assert sc.weight == pytest.approx(1.0 / n)
        assert sc.metadata["branch"] in ("low", "high")
        assert sc.values["z"] in (1.0, 2.0)
    assert all(sc.metadata["strategy"] == "sobol" for sc in scenarios)
    assert all(sc.metadata["sampler"] == "SobolSamplingPlan" for sc in scenarios)


def test_sobol_plan_stratified_scenario_behavior_and_weights():
    spec = _branch_spec()
    plan = SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=1)
    counts_map = {"low": 4, "high": 4}
    scenarios = list(
        plan.generate(spec, branch_allocation="stratified", branch_counts=counts_map)
    )
    assert len(scenarios) == 8
    counts = Counter(s.metadata["branch"] for s in scenarios)
    assert counts["low"] == 4
    assert counts["high"] == 4
    for sc in scenarios:
        name = sc.metadata["branch"]
        p = 0.25 if name == "low" else 0.75
        assert sc.weight == pytest.approx(p / counts_map[name])
        if name == "low":
            assert sc.values["z"] == 1.0
        else:
            assert sc.values["z"] == 2.0


def test_sobol_plan_rejects_lhs():
    spec = _spec()
    plan = SamplingPlan(strategy=SamplingStrategy.LATIN_HYPERCUBE, seed=1)
    with pytest.raises(ValueError):
        list(plan.generate(spec, n=4))


def test_sobol_plan_rejects_unsupported_strategy():
    spec = _spec()
    with pytest.raises(ValueError):
        SamplingPlan(strategy="not_a_strategy", seed=1)
    # Force an unsupported strategy value at generate time is not allowed;
    # instead ensure a non-Sobol/MC enum member is rejected.
    plan2 = SamplingPlan(strategy=SamplingStrategy.LATIN_HYPERCUBE, seed=1)
    with pytest.raises(ValueError):
        list(plan2.generate(spec, n=4))


def test_sobol_plan_nonstochastic_does_not_consume_dimension():
    spec_with = _spec(include_z=True)
    spec_without = _spec(include_z=False)
    with_z = list(
        SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=7).generate(spec_with, n=8)
    )
    without_z = list(
        SamplingPlan(strategy=SamplingStrategy.SOBOL, seed=7).generate(
            spec_without, n=8
        )
    )
    assert [s.values["x"] for s in with_z] == [s.values["x"] for s in without_z]
    assert [s.values["y"] for s in with_z] == [s.values["y"] for s in without_z]
