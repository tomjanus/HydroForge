"""Focused tests for the GibbsSampler deprecation notice."""

import numpy as np
import pytest

from hydroforge.sampling import (
    DeterministicHashGenerator,
    GibbsSampler,
    MonteCarloSampler,
)
from hydroforge.uncertainty import (
    AdditiveUncertainty,
    NormalDistribution,
    Parameter,
)


def _make_parameter(name: str = "diameter") -> Parameter:
    """Create a parameter with a continuous random realization."""
    return Parameter(
        name=name,
        nominal_value=100.0,
        uncertainty=AdditiveUncertainty(NormalDistribution(0.0, 1.0)),
    )


def test_gibbs_sampler_constructor_emits_deprecation_warning():
    parameter = _make_parameter()

    with pytest.warns(DeprecationWarning) as recorded:
        sampler = GibbsSampler([parameter], seed=1)

    messages = [str(warning.message) for warning in recorded]
    assert any("GibbsSampler" in message for message in messages)
    assert any("misleading" in message for message in messages)
    assert any("independent marginal resampling" in message for message in messages)
    assert any("MonteCarloSampler" in message for message in messages)
    assert any("MCMC" in message for message in messages)
    assert any("Stage 4" in message for message in messages)

    # Construction remains otherwise compatible.
    assert sampler.n_burn_in == 100
    assert sampler.n_thin == 1
    assert sampler.seed == 1


def test_gibbs_sampler_constructor_options_are_preserved():
    parameter = _make_parameter()

    with pytest.warns(DeprecationWarning):
        sampler = GibbsSampler(
            [parameter],
            id_generator=DeterministicHashGenerator,
            n_burn_in=2,
            n_thin=3,
            initial_values={"diameter": 123.0},
            seed=7,
        )

    assert sampler.n_burn_in == 2
    assert sampler.n_thin == 3
    assert sampler.initial_values == {"diameter": 123.0}
    assert sampler.seed == 7


def test_gibbs_sampler_seeded_independent_draws_are_reproducible():
    parameter = _make_parameter()

    with pytest.warns(DeprecationWarning):
        first_sampler = GibbsSampler(
            [parameter],
            id_generator=DeterministicHashGenerator,
            n_burn_in=0,
            n_thin=1,
            seed=23,
        )
    with pytest.warns(DeprecationWarning):
        second_sampler = GibbsSampler(
            [parameter],
            id_generator=DeterministicHashGenerator,
            n_burn_in=0,
            n_thin=1,
            seed=23,
        )

    first = list(first_sampler.generate(8))
    second = list(second_sampler.generate(8))

    assert len(first) == 8
    assert [scenario.values for scenario in first] == [
        scenario.values for scenario in second
    ]
    assert [scenario.id for scenario in first] == [scenario.id for scenario in second]
    assert all(
        scenario.metadata is not None
        and scenario.metadata["effective_seed"] == 23
        for scenario in first
    )


def test_gibbs_sampler_does_not_mutate_global_numpy_rng_state():
    global_state = np.random.get_state()
    parameter = _make_parameter()

    try:
        with pytest.warns(DeprecationWarning):
            sampler = GibbsSampler([parameter], seed=31)
        list(sampler.generate(8))
        state_after_sampling = np.random.get_state()
    finally:
        np.random.set_state(global_state)

    assert (
        global_state[0] == state_after_sampling[0]
        and np.array_equal(global_state[1], state_after_sampling[1])
        and global_state[2:] == state_after_sampling[2:]
    )
