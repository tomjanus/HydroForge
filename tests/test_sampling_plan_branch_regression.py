"""Regression tests for SamplingPlan branch sampling (issue #74 review)."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from hydroforge.sampling import SamplingPlan
from hydroforge.uncertainty.specification import UncertaintySpecification


def _continuous_spec_doc(rho: float = 0.8):
    return {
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
            "z": {
                "nominal_value": 5.0,
                "type": "NUMERICAL",
                "uncertainty": {"type": "NoUncertainty"},
            },
        },
        "dependence": {
            "g": {
                "parameters": ["x", "y"],
                "correlation": [[1.0, rho], [rho, 1.0]],
            }
        },
    }


def _spec(rho: float = 0.8):
    return UncertaintySpecification.from_dict(_continuous_spec_doc(rho))


def test_iid_branch_frequencies_five_se():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=12345)
    n = 4000
    scenarios = list(plan.generate(spec, n=n, branch_allocation="iid"))
    assert len(scenarios) == n
    counts = Counter(s.metadata["branch"] for s in scenarios)
    for name, prob in (("low", 0.25), ("high", 0.75)):
        expected = n * prob
        se = (n * prob * (1.0 - prob)) ** 0.5
        assert abs(counts[name] - expected) <= 5 * se


def test_stratified_exact_counts():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    counts_map = {"low": 3, "high": 7}
    scenarios = list(
        plan.generate(spec, branch_allocation="stratified", branch_counts=counts_map)
    )
    assert len(scenarios) == 10
    counts = Counter(s.metadata["branch"] for s in scenarios)
    assert counts["low"] == 3
    assert counts["high"] == 7


def test_stratified_weights_and_branch_constant_expectation():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=2)
    counts_map = {"low": 3, "high": 7}
    scenarios = list(
        plan.generate(spec, branch_allocation="stratified", branch_counts=counts_map)
    )
    for sc in scenarios:
        name = sc.metadata["branch"]
        p = 0.25 if name == "low" else 0.75
        n_branch = counts_map[name]
        assert sc.weight == pytest.approx(p / n_branch)
    expected_mean = 0.25 * 1.0 + 0.75 * 2.0
    actual_mean = sum(sc.weight * sc.values["z"] for sc in scenarios)
    assert actual_mean == pytest.approx(expected_mean)


def test_global_fallback_and_conditional_overrides():
    doc = _continuous_spec_doc()
    doc["parameters"]["a"] = {
        "nominal_value": 0.0,
        "type": "NUMERICAL",
        "uncertainty": {"type": "NoUncertainty"},
    }
    doc["scenarios"] = [
        {
            "name": "override",
            "probability": 0.5,
            "values": {"z": 1.0},
            "overrides": {
                "a": {
                    "nominal_value": 5.0,
                    "type": "NUMERICAL",
                    "uncertainty": {"type": "NoUncertainty"},
                }
            },
        },
        {"name": "fallback", "probability": 0.5, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=3)
    counts_map = {"override": 2, "fallback": 2}
    scenarios = list(
        plan.generate(spec, branch_allocation="stratified", branch_counts=counts_map)
    )
    for sc in scenarios:
        if sc.metadata["branch"] == "override":
            assert sc.values["a"] == 5.0
        else:
            assert sc.values["a"] == 0.0


def test_dependence_group_retention_per_branch():
    doc = _continuous_spec_doc(rho=0.8)
    doc["scenarios"] = [
        {"name": "only", "probability": 1.0, "values": {"z": 1.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=7)
    n = 2000
    scenarios = list(plan.generate(spec, n=n, branch_allocation="iid"))
    xs = np.array([s.values["x"] for s in scenarios])
    ys = np.array([s.values["y"] for s in scenarios])
    r = np.corrcoef(xs, ys)[0, 1]
    assert r > 0.5


def test_positive_probability_zero_allocation_rejected():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    with pytest.raises(ValueError):
        list(
            plan.generate(
                spec,
                branch_allocation="stratified",
                branch_counts={"low": 0, "high": 5},
            )
        )


def test_zero_allocation_allowed_when_complete_mixture_false():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    scenarios = list(
        plan.generate(
            spec,
            branch_allocation="stratified",
            branch_counts={"low": 0, "high": 5},
            complete_mixture=False,
        )
    )
    assert len(scenarios) == 5
    assert all(s.metadata["branch"] == "high" for s in scenarios)


def test_fail_before_first_yield_zero_allocation():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    gen = plan.generate(
        spec,
        branch_allocation="stratified",
        branch_counts={"low": 0, "high": 5},
    )
    with pytest.raises(ValueError):
        next(gen)


def test_iid_and_stratified_metadata_consistent():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    iid = list(plan.generate(spec, n=4, branch_allocation="iid"))
    strat = list(
        plan.generate(
            spec, branch_allocation="stratified", branch_counts={"low": 2, "high": 2}
        )
    )
    assert set(iid[0].metadata.keys()) == set(strat[0].metadata.keys())


def test_provenance_not_growing():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [
        {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
        {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    scenarios = list(plan.generate(spec, n=5, branch_allocation="iid"))
    # provenance should be stable and not contain a growing child_seeds list
    provs = [sc.metadata["provenance"] for sc in scenarios]
    for prov in provs:
        assert "child_seeds" not in prov
    assert all(p == provs[0] for p in provs)
