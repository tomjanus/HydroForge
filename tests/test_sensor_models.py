"""Public behavior tests for generic sensor models."""

import pandas as pd

from hydroforge.measurements import DriftSensor, PerfectSensor


def test_perfect_sensor_returns_integer_scalar_unchanged():
    value = int("1234")

    measured = PerfectSensor().measure(value)

    assert measured is value


def test_drift_sensor_uses_elapsed_seconds_for_datetime_series():
    index = pd.to_datetime(
        [
            "2024-01-01 00:00:00",
            "2024-01-01 00:00:30",
            "2024-01-01 00:01:30",
        ]
    )
    signal = pd.Series([10.0, 10.0, 10.0], index=index)

    measured = DriftSensor(offset_rate=0.02, initial_offset=1.0).measure(signal)

    expected = pd.Series([11.0, 11.6, 12.8], index=index)
    pd.testing.assert_series_equal(measured, expected)


def test_drift_sensor_uses_elapsed_seconds_for_datetime_dataframe():
    index = pd.to_datetime(
        [
            "2024-01-01 00:00:00",
            "2024-01-01 00:00:02",
            "2024-01-01 00:00:05",
        ]
    )
    signal = pd.DataFrame(
        {"pressure": [10.0, 20.0, 30.0], "flow": [1.0, 2.0, 3.0]},
        index=index,
    )

    measured = DriftSensor(offset_rate=0.5, initial_offset=0.25).measure(signal)

    expected = pd.DataFrame(
        {
            "pressure": [10.25, 21.25, 32.75],
            "flow": [1.25, 3.25, 5.75],
        },
        index=index,
    )
    pd.testing.assert_frame_equal(measured, expected)


def test_drift_sensor_preserves_numeric_simulation_time_index_behavior():
    signal = pd.Series([10.0, 10.0, 10.0], index=[2, 5, 9])

    measured = DriftSensor(offset_rate=0.5, initial_offset=1.0).measure(signal)

    expected = pd.Series([11.0, 12.5, 14.5], index=signal.index)
    pd.testing.assert_series_equal(measured, expected)
