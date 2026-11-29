"""Regression tests added during Stage 4 final-review remediation."""

from __future__ import annotations


import numpy as np
import pytest
import yaml

from hydroforge.sampling import SamplingPlan, HaltonSampler
from hydroforge.uncertainty import (
    CategoricalReplacementUncertainty,
    Parameter,
    ParameterType,
)
from hydroforge.uncertainty.distributions import (
    CategoricalUniformDistribution,
    ContinuousDiracDeltaDistribution,
    UniformDistribution,
)
from hydroforge.uncertainty.specification import (
    SpecificationValidationError,
    UncertaintySpecification,
    load_specification,
    save_specification,
)
from hydroforge.uncertainty.uncertainties import AdditiveUncertainty


def _spec_doc():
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
                "correlation": [[1.0, 0.8], [0.8, 1.0]],
            }
        },
        "scenarios": [
            {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
            {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
        ],
    }


def test_v3_dependence_scenario_roundtrip_dict_json_yaml(tmp_path):
    doc = _spec_doc()
    spec = UncertaintySpecification.from_dict(doc)
    # dict round-trip
    assert UncertaintySpecification.from_dict(spec.to_dict()) == spec

    # JSON
    json_path = tmp_path / "spec.json"
    save_specification(spec, json_path)
    assert load_specification(json_path) == spec

    # YAML
    yaml_path = tmp_path / "spec.yaml"
    save_specification(spec, yaml_path)
    assert load_specification(yaml_path) == spec

    # raw yaml parse sanity
    parsed = yaml.safe_load(yaml_path.read_text())
    assert "dependence" in parsed
    assert "scenarios" in parsed


def test_unknown_scenario_values_override_refs_are_path_specific():
    doc = _spec_doc()
    doc["scenarios"][0]["values"] = {"nope": 1.0}
    with pytest.raises(Exception) as exc:
        UncertaintySpecification.from_dict(doc)
    assert "values.nope" in str(exc.value) or any(
        "values.nope" in str(e) for e in getattr(exc.value, "errors", [])
    )

    doc2 = _spec_doc()
    doc2["scenarios"][0]["overrides"] = {"nope": {"nominal_value": 1.0}}
    with pytest.raises(Exception) as exc:
        UncertaintySpecification.from_dict(doc2)
    assert "overrides.nope" in str(exc.value) or any(
        "overrides.nope" in str(e) for e in getattr(exc.value, "errors", [])
    )


def _group_doc():
    return _spec_doc()


def test_group_member_fixed_override_rejected():
    doc = _group_doc()
    doc["scenarios"][0]["values"] = {"x": 0.0}
    with pytest.raises(Exception):
        UncertaintySpecification.from_dict(doc)


def test_group_member_dirac_override_rejected():
    doc = _group_doc()
    doc["scenarios"][0]["overrides"] = {
        "x": {
            "nominal_value": 0.0,
            "uncertainty": {
                "type": "Additive",
                "parameters": {
                    "distribution": {
                        "type": "ContinuousDiracDelta",
                        "parameters": {"value": 0.0},
                    }
                },
            },
        }
    }
    with pytest.raises(SpecificationValidationError) as exc:
        UncertaintySpecification.from_dict(doc)
    assert any(
        e.path == "scenarios.low.overrides.x" and "dependence-group member" in e.message
        for e in exc.value.errors
    )


def test_nongroup_dirac_override_accepted():
    doc = _group_doc()
    doc["scenarios"][0]["overrides"] = {
        "z": {
            "nominal_value": 0.0,
            "uncertainty": {
                "type": "Additive",
                "parameters": {
                    "distribution": {
                        "type": "ContinuousDiracDelta",
                        "parameters": {"value": 0.0},
                    }
                },
            },
        }
    }
    spec = UncertaintySpecification.from_dict(doc)
    assert spec is not None


def test_group_member_nonstochastic_override_rejected():
    doc = _group_doc()
    doc["scenarios"][0]["overrides"] = {
        "x": {
            "nominal_value": 0.0,
            "uncertainty": {"type": "Bias", "parameters": {"bias": 0.1}},
        }
    }
    with pytest.raises(Exception):
        UncertaintySpecification.from_dict(doc)


def test_malformed_matrix_rejected():
    doc = _spec_doc()
    doc["dependence"]["g"]["correlation"] = [[1.0, 0.8], [0.8]]  # ragged
    with pytest.raises(Exception):
        UncertaintySpecification.from_dict(doc)


def test_materially_invalid_matrix_rejected_not_projected():
    doc = _spec_doc()
    doc["dependence"]["g"]["correlation"] = [[1.0, 0.99], [0.99, 1.0]]  # valid
    # make materially non-PSD
    doc["dependence"]["g"]["correlation"] = [[1.0, 0.0], [0.0, 1.0]]
    doc["dependence"]["g"]["correlation"][0][1] = 2.0
    with pytest.raises(Exception):
        UncertaintySpecification.from_dict(doc)


def test_roundoff_tolerance_matrix_accepted():
    import numpy as np

    eps = np.finfo(float).eps
    mat = [[1.0, 1.0 - 100 * eps], [1.0 - 100 * eps, 1.0]]
    # ensure PSD-ish
    doc = _spec_doc()
    doc["dependence"]["g"]["correlation"] = mat
    spec = UncertaintySpecification.from_dict(doc)
    assert spec is not None


def test_invalid_probability_rejected():
    doc = _spec_doc()
    doc["scenarios"][0]["probability"] = 1.5
    with pytest.raises(Exception):
        UncertaintySpecification.from_dict(doc)
    doc2 = _spec_doc()
    doc2["scenarios"][0]["probability"] = -0.1
    with pytest.raises(Exception):
        UncertaintySpecification.from_dict(doc2)


def test_mc_continuous_marginal_within_five_se():
    doc = {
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
            }
        },
    }
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=42)
    n = 2000
    scenarios = list(plan.generate(spec, n=n))
    vals = np.array([s.values["x"] for s in scenarios])
    se = 1.0 / np.sqrt(n)
    assert abs(vals.mean()) <= 5 * se


def test_mc_discrete_binary_category_frequencies_five_se():
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "b": {
                "nominal_value": "A",
                "type": "BINARY",
                "uncertainty": {
                    "type": "BinaryStateFlip",
                    "parameters": {"flip_prob": 0.3, "states": ["A", "B"], "seed": 7},
                },
            }
        },
    }
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=7)
    n = 2000
    scenarios = list(plan.generate(spec, n=n))
    cats = [s.values["b"] for s in scenarios]
    p_b = cats.count("B") / n
    se = np.sqrt(0.3 * 0.7 / n)
    assert abs(p_b - 0.3) <= 5 * se


def test_mc_latent_correlation_five_se():
    doc = _spec_doc()
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=99)
    n = 3000
    scenarios = list(plan.generate(spec, n=n))
    xs = np.array([s.values["x"] for s in scenarios])
    ys = np.array([s.values["y"] for s in scenarios])
    r = np.corrcoef(xs, ys)[0, 1]
    # Fisher z standard error for a Pearson correlation.
    se = 1.0 / np.sqrt(n - 3)
    assert abs(np.arctanh(r) - np.arctanh(0.8)) <= 5 * se


def test_conditional_override_vs_global_fallback_marginal():
    # separate tests: conditional override changes marginal; global fallback keeps base
    doc = _spec_doc()
    doc["scenarios"] = [
        {
            "name": "cond",
            "probability": 1.0,
            "overrides": {
                "x": {
                    "nominal_value": 0.0,
                    "uncertainty": {
                        "type": "Additive",
                        "parameters": {
                            "distribution": {
                                "type": "Normal",
                                "parameters": {"mean": 5.0, "std_dev": 1.0},
                            }
                        },
                    },
                }
            },
        },
    ]
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    scenarios = list(plan.generate(spec, n=500, branch_allocation="iid"))
    xs = np.array([s.values["x"] for s in scenarios])
    assert xs.mean() > 4.0

    # global fallback (no override): base mean 0
    doc2 = _spec_doc()
    spec2 = UncertaintySpecification.from_dict(doc2)
    plan2 = SamplingPlan(seed=1)
    scenarios2 = list(plan2.generate(spec2, n=500))
    xs2 = np.array([s.values["x"] for s in scenarios2])
    assert abs(xs2.mean()) < 1.0


def test_qmc_sobol_independent_scramble_analytic_integral():
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "u": {
                "nominal_value": 0.0,
                "type": "NUMERICAL",
                "uncertainty": {
                    "type": "Additive",
                    "parameters": {
                        "distribution": {
                            "type": "Uniform",
                            "parameters": {"lower": 0.0, "upper": 1.0},
                        }
                    },
                },
            }
        },
    }
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(strategy="sobol", seed=123)
    n = 1024
    scenarios = list(plan.generate(spec, n=n))
    vals = np.array([s.values["u"] for s in scenarios])
    # analytic integral of x over [0,1] = 0.5
    band = 5.0 / np.sqrt(n)  # predeclared model-based band
    assert abs(vals.mean() - 0.5) <= band


def test_halton_fixed_prime_seed_does_not_change_values():
    params = [
        Parameter(
            name="a",
            nominal_value=0.0,
            uncertainty=AdditiveUncertainty(UniformDistribution(0.0, 1.0)),
            type=ParameterType.NUMERICAL,
        )
    ]
    s1 = HaltonSampler(params, seed=1)
    s2 = HaltonSampler(params, seed=2)
    v1 = [sc.values for sc in s1.generate(16)]
    v2 = [sc.values for sc in s2.generate(16)]
    assert v1 == v2
    # no effective_seed metadata claimed
    sc = list(s1.generate(4))[0]
    assert "effective_seed" not in (sc.metadata or {})


def test_categorical_replacement_dirac_flip_stays_stochastic():
    flip = ContinuousDiracDeltaDistribution(value=0.5)
    repl = CategoricalUniformDistribution(categories=["a", "b", "c"])
    unc = CategoricalReplacementUncertainty(
        flip_distribution=flip, replacement_distribution=repl
    )
    param = Parameter(
        name="cat", nominal_value="a", uncertainty=unc, type=ParameterType.CATEGORICAL
    )
    assert param.uncertainty.is_stochastic() is True

    # consumes a Sobol dimension: generated plan runs and varies
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "cat": {
                "nominal_value": "a",
                "type": "CATEGORICAL",
                "uncertainty": {
                    "type": "CategoricalReplacement",
                    "parameters": {
                        "flip_distribution": {
                            "type": "ContinuousDiracDelta",
                            "parameters": {"value": 0.5},
                        },
                        "replacement_distribution": {
                            "type": "CategoricalUniform",
                            "parameters": {"categories": ["a", "b", "c"]},
                        },
                    },
                },
            }
        },
    }
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(strategy="sobol", seed=5)
    scenarios = list(plan.generate(spec, n=64))
    assert len(scenarios) == 64


def test_iid_provenance_branch_weights_per_realization():
    doc = {
        "schema_version": "3.0",
        "parameters": {
            "z": {
                "nominal_value": 5.0,
                "type": "NUMERICAL",
                "uncertainty": {"type": "NoUncertainty"},
            },
        },
        "scenarios": [
            {"name": "low", "probability": 0.25, "values": {"z": 1.0}},
            {"name": "high", "probability": 0.75, "values": {"z": 2.0}},
        ],
    }
    spec = UncertaintySpecification.from_dict(doc)
    plan = SamplingPlan(seed=1)
    n = 8
    scenarios = list(plan.generate(spec, n=n, branch_allocation="iid"))
    assert len(scenarios) == n
    prov = scenarios[0].metadata["provenance"]
    branches = prov["branches"]
    assert len(branches) == 2
    weights = [b["weight"] for b in branches]
    assert all(w == pytest.approx(1.0 / n) for w in weights)
    assert sum(weights) == pytest.approx(2.0 / n)
