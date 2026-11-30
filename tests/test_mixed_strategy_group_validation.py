"""Focused tests for MixedStrategySampler group validation (issue #78)."""

import pytest

from hydroforge.sampling import (
    MixedStrategySampler,
    ParameterGroup,
    SamplingStrategy,
)
from hydroforge.uncertainty import (
    AdditiveUncertainty,
    NormalDistribution,
    Parameter,
)


def _make_parameter(name: str = "x") -> Parameter:
    return Parameter(
        name=name,
        nominal_value=0.0,
        uncertainty=AdditiveUncertainty(NormalDistribution(0.0, 1.0)),
    )


def test_mixed_strategy_valid_disjoint_groups_generate():
    sampler = MixedStrategySampler(
        [
            ParameterGroup([_make_parameter("a")], SamplingStrategy.MONTE_CARLO),
            ParameterGroup([_make_parameter("b")], SamplingStrategy.LATIN_HYPERCUBE),
        ],
        seed=1,
    )
    scenarios = list(sampler.generate(4))
    assert len(scenarios) == 4
    assert all(set(scenario.values) == {"a", "b"} for scenario in scenarios)


def test_mixed_strategy_rejects_overlapping_parameter_names():
    with pytest.raises(ValueError, match="overlap"):
        MixedStrategySampler(
            [
                ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO),
                ParameterGroup(
                    [_make_parameter("x")], SamplingStrategy.LATIN_HYPERCUBE
                ),
            ]
        )


def test_mixed_strategy_rejects_duplicate_parameter_within_group():
    parameter = _make_parameter("x")
    with pytest.raises(ValueError, match="overlap"):
        MixedStrategySampler(
            [
                ParameterGroup([parameter, parameter], SamplingStrategy.MONTE_CARLO),
            ]
        )


def test_mixed_strategy_rejects_split_dependence_group():
    with pytest.raises(ValueError, match="split"):
        MixedStrategySampler(
            [
                ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO),
                ParameterGroup([_make_parameter("y")], SamplingStrategy.MONTE_CARLO),
            ],
            dependence_groups=[["x", "y"]],
        )


def test_mixed_strategy_rejects_split_dependence_group_mapping_form():
    with pytest.raises(ValueError, match="split"):
        MixedStrategySampler(
            [
                ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO),
                ParameterGroup([_make_parameter("y")], SamplingStrategy.MONTE_CARLO),
            ],
            dependence_groups={
                "g": {
                    "parameters": ["x", "y"],
                    "correlation": [[1.0, 0.5], [0.5, 1.0]],
                }
            },
        )


def test_mixed_strategy_accepts_contained_dependence_group():
    sampler = MixedStrategySampler(
        [
            ParameterGroup(
                [_make_parameter("x"), _make_parameter("y")],
                SamplingStrategy.MONTE_CARLO,
            ),
        ],
        dependence_groups={"g": ["x", "y"]},
        seed=2,
    )
    scenarios = list(sampler.generate(5))
    assert len(scenarios) == 5
    assert all(set(scenario.values) == {"x", "y"} for scenario in scenarios)


def test_mixed_strategy_rejects_unknown_dependence_parameter():
    with pytest.raises(ValueError, match="unknown"):
        MixedStrategySampler(
            [
                ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO),
            ],
            dependence_groups=[["x", "z"]],
        )


def test_mixed_strategy_rejects_before_any_scenario_yielded():
    sampler = None
    try:
        sampler = MixedStrategySampler(
            [
                ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO),
                ParameterGroup([_make_parameter("y")], SamplingStrategy.MONTE_CARLO),
            ],
            dependence_groups=[["x", "y"]],
        )
    except ValueError:
        pass
    # If construction did not raise, generation must.
    if sampler is not None:
        with pytest.raises(ValueError):
            next(sampler.generate(3))


def test_mixed_strategy_rejects_empty_dependence_group_list():
    with pytest.raises(ValueError, match="empty"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups=[[]],
        )


def test_mixed_strategy_rejects_empty_dependence_group_mapping():
    with pytest.raises(ValueError, match="empty"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups={"g": []},
        )


def test_mixed_strategy_rejects_duplicate_dependence_group_members():
    with pytest.raises(ValueError, match="duplicate"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups=[["x", "x"]],
        )


def test_mixed_strategy_rejects_overlapping_dependence_groups():
    with pytest.raises(ValueError, match="overlap"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups=[["x"], ["x"]],
        )


def test_mixed_strategy_rejects_top_level_string():
    with pytest.raises(ValueError, match="string"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups="x",
        )


def test_mixed_strategy_rejects_dependence_group_unknown_member():
    with pytest.raises(ValueError, match="unknown"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups=["xy"],
        )


def test_mixed_strategy_rejects_unknown_mapping_shape():
    with pytest.raises(ValueError, match="parameters"):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_groups=[{"foo": ["x"]}],
        )


def test_mixed_strategy_rejects_misspelled_keyword():
    with pytest.raises(TypeError):
        MixedStrategySampler(
            [ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO)],
            dependence_gropus=[["x"]],
        )


def test_mixed_strategy_preyield_rejection_via_generate():
    sampler = None
    try:
        sampler = MixedStrategySampler(
            [
                ParameterGroup([_make_parameter("x")], SamplingStrategy.MONTE_CARLO),
                ParameterGroup([_make_parameter("y")], SamplingStrategy.MONTE_CARLO),
            ],
            dependence_groups=[["x", "y"]],
        )
    except ValueError:
        pass
    if sampler is not None:
        with pytest.raises(ValueError):
            next(sampler.generate(3))


def test_mixed_strategy_rejects_nested_collection_form():
    with pytest.raises(ValueError):
        MixedStrategySampler(
            [
                ParameterGroup(
                    [_make_parameter("x"), _make_parameter("y")],
                    SamplingStrategy.MONTE_CARLO,
                )
            ],
            dependence_groups=[[["x", "y"]]],
        )
