"""Tests for the Monte Carlo SamplingPlan (issue #73)."""

from __future__ import annotations

import numpy as np
import pytest

from hydroforge.sampling import (
    DeterministicHashGenerator,
    SamplingPlan,
    SamplingStrategy,
    Scenario,
)
from hydroforge.uncertainty.specification import (
    UncertaintySpecification,
)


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


def test_import_sampling_plan():
    assert SamplingPlan is not None


def test_basic_generation_weight_and_count():
    spec = _spec()
    plan = SamplingPlan(strategy=SamplingStrategy.MONTE_CARLO, seed=1)
    scenarios = list(plan.generate(spec, n=16))
    assert len(scenarios) == 16
    for sc in scenarios:
        assert isinstance(sc, Scenario)
        assert set(sc.values) == {"x", "y", "z"}
        assert sc.weight == pytest.approx(1.0 / 16.0)
        assert sc.design_weight == pytest.approx(1.0 / 16.0)


def test_zero_correlation_independence():
    spec = _spec(rho=0.0)
    plan = SamplingPlan(seed=2)
    scenarios = list(plan.generate(spec, n=2000))
    xs = np.array([s.values["x"] for s in scenarios])
    ys = np.array([s.values["y"] for s in scenarios])
    r = np.corrcoef(xs, ys)[0, 1]
    assert abs(r) < 0.15


def test_latent_correlation_diagnostic():
    rho = 0.8
    spec = _spec(rho=rho)
    plan = SamplingPlan(seed=3)
    scenarios = list(plan.generate(spec, n=4000))
    xs = np.array([s.values["x"] for s in scenarios])
    ys = np.array([s.values["y"] for s in scenarios])
    r = np.corrcoef(xs, ys)[0, 1]
    assert r > 0.5


def test_independent_outside_group_not_constant():
    spec = _spec()
    plan = SamplingPlan(seed=4)
    scenarios = list(plan.generate(spec, n=8))
    zs = [s.values["z"] for s in scenarios]
    assert all(z == 5.0 for z in zs)


def test_replay_fixed_seed():
    spec = _spec()
    a = list(SamplingPlan(seed=7).generate(spec, n=12))
    b = list(SamplingPlan(seed=7).generate(spec, n=12))
    assert [s.values for s in a] == [s.values for s in b]
    assert [s.weight for s in a] == [s.weight for s in b]
    assert a[0].metadata["effective_seed"] == b[0].metadata["effective_seed"]


def test_seed_none_records_effective_seed():
    spec = _spec()
    first = list(SamplingPlan(seed=None).generate(spec, n=8))
    eff = first[0].metadata["effective_seed"]
    assert isinstance(eff, int)
    second = list(SamplingPlan(seed=eff).generate(spec, n=8))
    assert [s.values for s in first] == [s.values for s in second]


def test_n_discrete_binary():
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "d": {
                "nominal_value": 0,
                "type": "DISCRETE",
                "uncertainty": {
                    "type": "Additive",
                    "parameters": {
                        "distribution": {
                            "type": "DiscreteNormal",
                            "parameters": {"mean": 0, "std_dev": 2.0},
                        }
                    },
                },
            },
            "b": {
                "nominal_value": "OPEN",
                "type": "BINARY",
                "uncertainty": {
                    "type": "BinaryStateFlip",
                    "parameters": {"flip_prob": 0.3, "states": ["OPEN", "CLOSED"]},
                },
            },
        },
        "dependence": {
            "g": {
                "parameters": ["d", "b"],
                "correlation": [[1.0, 0.5], [0.5, 1.0]],
            }
        },
    }
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=5)
    scenarios = list(plan.generate(spec, n=64))
    assert len(scenarios) == 64
    assert all(isinstance(s.values["d"], (int, np.integer)) for s in scenarios)
    assert all(s.values["b"] in ("OPEN", "CLOSED") for s in scenarios)


def test_reject_nominal_categorical_in_group():
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "c": {
                "nominal_value": "A",
                "type": "CATEGORICAL",
                "uncertainty": {
                    "type": "CategoricalRandomReplacement",
                    "parameters": {
                        "distribution": {
                            "type": "CategoricalUniform",
                            "parameters": {"categories": ["A", "B"]},
                        }
                    },
                },
            },
        },
        "dependence": {
            "g": {
                "parameters": ["c"],
                "correlation": [[1.0]],
            }
        },
    }
    with pytest.raises(Exception):
        spec = UncertaintySpecification.from_dict(doc)
        plan = SamplingPlan(seed=1)
        list(plan.generate(spec, n=4))


def test_reject_constant_in_group():
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "x": {
                "nominal_value": 1.0,
                "type": "NUMERICAL",
                "uncertainty": {"type": "NoUncertainty"},
            },
        },
        "dependence": {"g": {"parameters": ["x"], "correlation": [[1.0]]}},
    }
    with pytest.raises(Exception):
        spec = UncertaintySpecification.from_dict(doc)
        plan = SamplingPlan(seed=1)
        list(plan.generate(spec, n=4))


def test_reject_unsupported_strategy():
    spec = _spec()
    plan = SamplingPlan(strategy=SamplingStrategy.LATIN_HYPERCUBE, seed=1)
    with pytest.raises(Exception):
        list(plan.generate(spec, n=4))


def test_scenario_branch_basic():
    doc = _continuous_spec_doc()
    doc["scenarios"] = [{"name": "base", "probability": 1.0, "values": {"z": 1.0}}]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    scenarios = list(plan.generate(spec, n=4))
    assert len(scenarios) == 4
    assert all(s.values["z"] == 1.0 for s in scenarios)


def test_reject_overlapping_groups():
    doc = _continuous_spec_doc()
    doc["dependence"]["g2"] = {"parameters": ["x"], "correlation": [[1.0]]}
    with pytest.raises(Exception):
        spec = UncertaintySpecification.from_dict(doc)
        plan = SamplingPlan(seed=1)
        list(plan.generate(spec, n=4))


def test_fail_before_yield():
    doc = _continuous_spec_doc()
    doc["dependence"]["g2"] = {"parameters": ["x"], "correlation": [[1.0]]}
    with pytest.raises(Exception):
        spec = UncertaintySpecification.from_dict(doc)
        plan = SamplingPlan(seed=1)
        gen = plan.generate(spec, n=4)
        next(gen)


def test_provenance_present():
    spec = _spec()
    plan = SamplingPlan(seed=9, options={"foo": "bar"})
    sc = list(plan.generate(spec, n=4))[0]
    md = sc.metadata
    assert "provenance" in md
    prov = md["provenance"]
    assert prov["requested_seed"] == 9
    assert "effective_seed" in prov
    assert "library_versions" in prov
    assert "numpy" in prov["library_versions"]


def test_generate_accepts_count_alias():
    spec = _spec()
    plan = SamplingPlan(seed=1)
    scenarios = list(plan.generate(spec, count=5))
    assert len(scenarios) == 5


def test_generate_with_stored_spec():
    spec = _spec()
    plan = SamplingPlan(spec, seed=1)
    scenarios = list(plan.generate(n=6))
    assert len(scenarios) == 6


def test_instance_hash_generator_uses_each_generated_scenario_values():
    spec = _spec()
    generator = DeterministicHashGenerator(
        scenario={"construction_time_values": True},
        prefix="realization",
        hash_len=7,
    )
    plan = SamplingPlan(seed=12, id_generator=generator)

    scenarios = list(plan.generate(spec, n=8))

    assert len({scenario.id for scenario in scenarios}) > 1
    for scenario in scenarios:
        expected_id = DeterministicHashGenerator(
            scenario=scenario.values, prefix="realization", hash_len=7
        ).generate()
        assert scenario.id == expected_id
        assert scenario.id.startswith("realization-")
        assert len(scenario.id.removeprefix("realization-")) == 7

    replay = list(
        SamplingPlan(
            seed=12,
            id_generator=DeterministicHashGenerator(
                scenario={}, prefix="realization", hash_len=7
            ),
        ).generate(spec, n=8)
    )
    assert [(scenario.values, scenario.id) for scenario in replay] == [
        (scenario.values, scenario.id) for scenario in scenarios
    ]


def test_class_hash_generator_still_hashes_generated_scenario_values():
    scenarios = list(
        SamplingPlan(seed=12, id_generator=DeterministicHashGenerator).generate(
            _spec(), n=4
        )
    )

    for scenario in scenarios:
        expected_id = DeterministicHashGenerator(scenario=scenario.values).generate()
        assert scenario.id == expected_id
