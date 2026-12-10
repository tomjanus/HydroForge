"""Behavioral tests for generic measurement sensor models."""

import numpy as np
import pandas as pd
import pytest

from hydroforge.measurements import (
    CompositeSensor,
    FirstOrderLowPassSensor,
    OffsetSensor,
)


def test_first_order_low_pass_has_causal_step_response():
    cutoff_frequency_hz = 1.0 / (4.0 * np.pi)
    sensor = FirstOrderLowPassSensor(
        sampling_interval_s=1.0, cutoff_frequency_hz=cutoff_frequency_hz
    )

    measured = sensor.measure(np.array([0.0, 1.0, 1.0]))

    alpha = -np.expm1(-2.0 * np.pi * cutoff_frequency_hz)
    np.testing.assert_allclose(measured, [0.0, alpha, 1.0 - (1.0 - alpha) ** 2])
    assert measured[0] == 0.0


def test_first_order_low_pass_attenuates_an_impulse_response():
    cutoff_frequency_hz = 1.0 / (2.0 * np.pi)
    sensor = FirstOrderLowPassSensor(
        sampling_interval_s=0.25, cutoff_frequency_hz=cutoff_frequency_hz
    )

    measured = sensor.measure(np.array([1.0, 0.0, 0.0]))

    alpha = -np.expm1(-2.0 * np.pi * cutoff_frequency_hz * 0.25)
    np.testing.assert_allclose(measured, [1.0, 1.0 - alpha, (1.0 - alpha) ** 2])


def test_first_order_low_pass_constant_input_is_constant():
    sensor = FirstOrderLowPassSensor(
        sampling_interval_s=0.25, cutoff_frequency_hz=1.0 / (6.0 * np.pi)
    )

    measured = sensor.measure(np.full(5, 4.2))

    np.testing.assert_allclose(measured, 4.2)


@pytest.mark.parametrize("sampling_interval_s", [0.0, -1.0, np.inf, np.nan])
def test_first_order_low_pass_rejects_invalid_sampling_interval_s(sampling_interval_s):
    with pytest.raises(ValueError, match="sampling_interval_s"):
        FirstOrderLowPassSensor(sampling_interval_s, cutoff_frequency_hz=1.0)


@pytest.mark.parametrize("cutoff_frequency_hz", [0.0, -1.0, np.inf, np.nan])
def test_first_order_low_pass_rejects_invalid_cutoff_frequency_hz(cutoff_frequency_hz):
    with pytest.raises(ValueError, match="cutoff_frequency_hz"):
        FirstOrderLowPassSensor(
            sampling_interval_s=1.0, cutoff_frequency_hz=cutoff_frequency_hz
        )


def test_first_order_low_pass_rejects_cutoff_at_or_above_nyquist():
    with pytest.raises(ValueError, match="Nyquist"):
        FirstOrderLowPassSensor(sampling_interval_s=1.0, cutoff_frequency_hz=0.5)


def test_first_order_low_pass_validates_initial_value_and_filters_scalar():
    cutoff_frequency_hz = 1.0 / (4.0 * np.pi)
    sensor = FirstOrderLowPassSensor(
        sampling_interval_s=1.0,
        cutoff_frequency_hz=cutoff_frequency_hz,
        initial_value=0.0,
    )
    assert sensor.measure(1.0) == pytest.approx(
        -np.expm1(-2.0 * np.pi * cutoff_frequency_hz)
    )

    with pytest.raises(ValueError, match="initial_value"):
        FirstOrderLowPassSensor(1.0, 0.1, initial_value=np.inf)


def test_first_order_low_pass_preserves_pandas_type_and_labels_in_composition():
    index = pd.Index([0.0, 0.5, 1.0], name="time")
    source = pd.DataFrame(
        {"pressure_a": [1.0, 2.0, 2.0], "pressure_b": [3.0, 3.0, 4.0]},
        index=index,
    )
    cutoff_frequency_hz = 1.0 / (2.0 * np.pi)
    response = FirstOrderLowPassSensor(
        sampling_interval_s=0.5, cutoff_frequency_hz=cutoff_frequency_hz
    )
    sensor = CompositeSensor(OffsetSensor(1.0), response)

    measured = sensor.measure(source)

    assert isinstance(measured, pd.DataFrame)
    assert measured.index.equals(source.index)
    assert measured.columns.equals(source.columns)
    alpha = -np.expm1(-2.0 * np.pi * cutoff_frequency_hz * 0.5)
    expected = np.column_stack(
        [
            [2.0, 2.0 + alpha, 2.0 + alpha + alpha * (3.0 - (2.0 + alpha))],
            [4.0, 4.0, 4.0 + alpha],
        ]
    )
    np.testing.assert_allclose(measured.to_numpy(), expected)


def test_first_order_low_pass_preserves_series_type_and_index():
    index = pd.Index([10, 20, 30], name="sample")
    source = pd.Series([2.0, 2.0, 4.0], index=index, name="pressure")
    sensor = FirstOrderLowPassSensor(
        sampling_interval_s=1.0, cutoff_frequency_hz=1.0 / (2.0 * np.pi)
    )

    measured = sensor.measure(source)

    assert isinstance(measured, pd.Series)
    assert measured.index.equals(index)
    assert measured.name == source.name
    assert measured.iloc[0] == source.iloc[0]
    assert measured.iloc[1] == source.iloc[1]


def test_first_order_low_pass_can_be_constructed_from_sensor_specification():
    from hydroforge.uncertainty.specification import UncertaintySpecification

    specification = UncertaintySpecification.from_dict(
        {
            "schema_version": "1.0",
            "sensors": {
                "pressure": {
                    "type": "Composite",
                    "parameters": {
                        "sensors": [
                            {
                                "type": "FirstOrderLowPass",
                                "parameters": {
                                    "sampling_interval_s": 0.1,
                                    "cutoff_frequency_hz": 0.5,
                                },
                            },
                            {"type": "Offset", "parameters": {"offset": 1.0}},
                        ]
                    },
                }
            },
        }
    )

    sensor = specification.create_sensor("pressure")

    assert isinstance(sensor, CompositeSensor)
    assert isinstance(sensor.sensors[0], FirstOrderLowPassSensor)
    assert sensor.sensors[0].sampling_interval_s == 0.1
    assert sensor.sensors[0].cutoff_frequency_hz == 0.5
