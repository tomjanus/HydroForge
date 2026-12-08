"""Regression tests for scenario-specific sensor-noise seeds across mappers."""

import copy
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from hydroforge.sampling import SamplingPlan
from hydroforge.uncertainty.specification import (
    SensorDefinition,
    UncertaintySpecification,
)
from hydroforge.wdn_modelling.backends.wntr.results import WNTRSimulationResults
from hydroforge.wdn_modelling.uncertainty.sensors import WNTRSensorBinding
from hydroforge.wdn_modelling.uncertainty.ptsnet_mapping import (
    PTSNetModelMapper,
    PTSNetSensorBinding,
)
from hydroforge.wdn_modelling.uncertainty.tsnetplus_mapping import (
    TSNetPlusModelMapper,
    TSNetPlusSensorBinding,
)
from hydroforge.wdn_modelling.uncertainty.wntr_mapping import WNTRModelMapper


class _StubSimulator:
    def __init__(self, results: Any) -> None:
        self.results = results

    def run(self, model: Any) -> Any:
        return self.results


class _TabularResults:
    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame

    def get_node_variable(
        self, variable: str, nodes: list[str], *, as_dataframe: bool
    ) -> pd.DataFrame:
        return self.frame.loc[:, nodes]


def _sampling_specification() -> UncertaintySpecification:
    return UncertaintySpecification.from_dict(
        {
            "schema_version": "3.0",
            "parameters": {
                "scenario_value": {
                    "nominal_value": 1.0,
                    "type": "NUMERICAL",
                    "uncertainty": {"type": "NoUncertainty"},
                }
            },
            "scenarios": [
                {
                    "name": "baseline",
                    "probability": 1.0,
                    "values": {"scenario_value": 1.0},
                }
            ],
        }
    )


def _mapper_and_model(backend: str, sensor_seed: int | None = None) -> tuple[Any, Any]:
    definition_parameters: dict[str, Any] = {"sigma": 0.1}
    if sensor_seed is not None:
        definition_parameters["seed"] = sensor_seed
    definitions = {
        "noise": SensorDefinition(type="RandomNoise", parameters=definition_parameters)
    }
    frame = pd.DataFrame({"J1": np.full(16, 10.0)}, index=range(16))

    if backend == "wntr":
        import wntr

        model = wntr.network.WaterNetworkModel()
        model.add_junction("J1")
        results = WNTRSimulationResults(raw=SimpleNamespace(node={"pressure": frame}))
        mapper = WNTRModelMapper(
            sensor_bindings=[WNTRSensorBinding("J1", "noise", "pressure")],
            sensor_definitions=definitions,
            simulator=_StubSimulator(results),
            clone_model=copy.deepcopy,
        )
    elif backend == "tsnetplus":
        model = SimpleNamespace()
        mapper = TSNetPlusModelMapper(
            sensor_bindings=[TSNetPlusSensorBinding("J1", "noise", "pressure")],
            sensor_definitions=definitions,
            simulator=_StubSimulator(_TabularResults(frame)),
            clone_model=copy.deepcopy,
        )
    else:
        model = SimpleNamespace()
        node_table = SimpleNamespace(
            pressure=np.full((1, len(frame)), 10.0), labels=["J1"]
        )
        mapper = PTSNetModelMapper(
            sensor_bindings=[PTSNetSensorBinding("J1", "noise", "pressure")],
            sensor_definitions=definitions,
            simulator=_StubSimulator({"node": node_table}),
            clone_model=copy.deepcopy,
        )
    return mapper, model


@pytest.mark.parametrize("backend", ["wntr", "tsnetplus", "ptsnet"])
def test_sensor_noise_seeds_use_scenario_child_seed_and_replay(backend: str) -> None:
    specification = _sampling_specification()
    scenarios = list(SamplingPlan(seed=42).generate(specification, n=4))
    replayed_scenarios = list(SamplingPlan(seed=42).generate(specification, n=4))

    assert [scenario.metadata["child_seed"] for scenario in scenarios] == [
        scenario.metadata["child_seed"] for scenario in replayed_scenarios
    ]

    mapper, model = _mapper_and_model(backend)
    uncertain_model = mapper.map(specification, model)

    results = [uncertain_model.realize(scenario).run() for scenario in scenarios]
    replayed_results = [
        uncertain_model.realize(scenario).run() for scenario in replayed_scenarios
    ]
    seeds = [result.provenance["sensor_seeds"]["noise"] for result in results]
    replayed_seeds = [
        result.provenance["sensor_seeds"]["noise"] for result in replayed_results
    ]
    streams = [
        result.measured_outputs["pressure"]["J1"].to_numpy() for result in results
    ]
    replayed_streams = [
        result.measured_outputs["pressure"]["J1"].to_numpy()
        for result in replayed_results
    ]

    assert len(set(seeds)) == len(scenarios)
    assert replayed_seeds == seeds
    assert all(not np.array_equal(streams[0], stream) for stream in streams[1:])
    assert all(
        np.array_equal(stream, replayed)
        for stream, replayed in zip(streams, replayed_streams)
    )


@pytest.mark.parametrize("backend", ["wntr", "tsnetplus", "ptsnet"])
def test_explicit_sensor_seed_is_authoritative_across_mappers(backend: str) -> None:
    specification = _sampling_specification()
    scenarios = list(SamplingPlan(seed=42).generate(specification, n=3))
    mapper, model = _mapper_and_model(backend, sensor_seed=812)
    uncertain_model = mapper.map(specification, model)

    results = [uncertain_model.realize(scenario).run() for scenario in scenarios]
    seeds = [result.provenance["sensor_seeds"]["noise"] for result in results]
    streams = [
        result.measured_outputs["pressure"]["J1"].to_numpy() for result in results
    ]

    assert seeds == [812, 812, 812]
    assert all(np.array_equal(streams[0], stream) for stream in streams[1:])
