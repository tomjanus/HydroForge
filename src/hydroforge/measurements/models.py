"""Generic sensor / measurement imperfection models.

This module defines sensor abstractions and concrete sensor models that
simulate measurement error, noise, bias, drift, saturation, and other
real-world sensor behaviors. It is domain-agnostic: it has no EPANET / WDN
dependence and is safe to import without any WDN dependency.
"""

from typing import overload, Union, cast, Any
from abc import ABC, abstractmethod
from dataclasses import dataclass
import numpy as np
import pandas as pd

from .window import T


class Sensor(ABC):
    """Abstract interface for sensors (pressure, flow, etc.).

    All sensors are expected to work on both scalar measurements and
    vectors/arrays of measurements. A sensor's output (measurement) has the
    same type and dimensions as the measured signal.
    """

    @overload
    def measure(self, y: float) -> float: ...

    @overload
    def measure(self, y: np.ndarray) -> np.ndarray: ...

    @overload
    def measure(
        self, y: Union[pd.Series, pd.DataFrame]
    ) -> Union[pd.Series, pd.DataFrame]: ...

    @abstractmethod
    def measure(self, y: T) -> T:
        """Return measurement(s) with sensor-specific error applied.

        Parameters
        ----------
        y : float, numpy.ndarray, pandas.DataFrame, or pandas.Series
            True (noise-free) signal value(s) to measure.

        Returns
        -------
        Same type as `y`
            Measured value(s), with the same type and shape as `y`.
        """
        raise NotImplementedError


@dataclass
class PerfectSensor(Sensor):
    """A sensor that returns the exact input without error."""

    def measure(self, y: T) -> T:
        if isinstance(y, float):
            return float(y)
        if isinstance(y, (np.ndarray, pd.DataFrame, pd.Series)):
            return y
        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class FixedPrecisionSensor(Sensor):
    """A sensor with fixed measurement precision (quantization).

    Truncates measurements to the nearest multiple of `delta_y`.

    Parameters
    ----------
    delta_y : float
        Sensor precision (the quantization step size), :math:`\\Delta y`.

    Notes
    -----
    Used e.g. in Ramon Perez, Gerard Sanz, Vicenc Puig, Joseba Quevedo,
    Miquel Angel Cuguero Escofet, Fatiha Nejjari, Jordi Meseguer, Gabriela
    Cembrano, Josep M. Mirats Tur, and Ramon Sarrate, "A Model-Based
    Methodology Using Pressure Sensors Applied to a Real Network in
    Barcelona", IEEE Control Systems Magazine, August 2014.
    DOI: 10.1109/MCS.2014.2320336
    """

    delta_y: float  # sensor precision Δy

    def measure(self, y: T) -> T:
        """Return measurement(s) truncated to the sensor precision.

        Parameters
        ----------
        y : float, numpy.ndarray, pandas.DataFrame, or pandas.Series
            True signal value(s) to measure.

        Returns
        -------
        Same type as `y`
            Measured value(s) rounded to the nearest multiple of `delta_y`.
        """
        if isinstance(y, (float, int)):
            return float(round(y / self.delta_y) * self.delta_y)
        if isinstance(y, pd.DataFrame):
            return (y / self.delta_y).round() * self.delta_y
        if isinstance(y, pd.Series):
            return (y / self.delta_y).round() * self.delta_y
        if isinstance(y, np.ndarray):
            return np.round(y / self.delta_y) * self.delta_y
        raise TypeError(f"Unsupported type {type(y)} for measurement.")


@dataclass
class RandomNoiseSensor(Sensor):
    """A sensor that adds Gaussian noise to the measurement.

    The noise is drawn from a normal distribution with mean 0 and standard
    deviation `sigma`.

    Parameters
    ----------
    sigma : float
        Standard deviation of the Gaussian noise.
    seed : int, optional
        Random seed used to initialize the internal random number
        generator, for reproducibility.
    """

    sigma: float  # standard deviation of Gaussian noise
    seed: int | None = None  # optional random seed
    _rng: np.random.Generator | None = None  # internal RNG (lazy init)

    def __post_init__(self):
        """Initialize the internal random number generator."""
        if self.seed is not None:
            self._rng = np.random.default_rng(self.seed)
        else:
            self._rng = np.random.default_rng()

    def measure(self, y: T) -> T:
        rng = self._rng
        assert rng is not None
        if isinstance(y, (float, int)):
            noise = rng.normal(loc=0.0, scale=self.sigma)
            return float(y + noise)
        if isinstance(y, pd.DataFrame):
            noise = rng.normal(loc=0.0, scale=self.sigma, size=y.shape)
            return y + pd.DataFrame(noise, index=y.index, columns=y.columns)
        if isinstance(y, pd.Series):
            noise = rng.normal(loc=0.0, scale=self.sigma, size=y.shape)
            return y + pd.Series(noise, index=y.index)
        if isinstance(y, np.ndarray):
            noise = cast(Any, rng.normal(loc=0.0, scale=self.sigma, size=y.shape))
            return y + noise
        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class OffsetSensor(Sensor):
    """A sensor that adds a constant offset to the measured value.

    Parameters
    ----------
    offset : float
        Constant bias added to every measurement.
    """

    offset: float  # constant bias

    def measure(self, y: T) -> T:
        if isinstance(y, (float, int)):
            return float(y + self.offset)
        if isinstance(y, (np.ndarray, pd.DataFrame, pd.Series)):
            return y + self.offset
        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class SensitivityErrorSensor(Sensor):
    """A sensor that introduces a scaling (gain) error to the measurements.

    Applies a scaling factor to the input measurement, simulating a
    miscalibrated sensitivity.

    Parameters
    ----------
    scale : float
        Scaling factor applied to the measurements. A value of 1.05 means
        a +5% error.
    """

    scale: float  # wrong gain applied (e.g., 1.05 means +5%)

    def measure(self, y: T) -> T:
        if isinstance(y, (float, int)):
            return float(y * self.scale)
        if isinstance(y, (np.ndarray, pd.DataFrame, pd.Series)):
            return y * self.scale
        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class DeadBandSensor(Sensor):
    """A sensor that applies a dead-band to the input signal.

    The dead-band is a region around zero where the output is forced to
    zero. This can be useful for removing small amounts of noise from a
    signal.

    Parameters
    ----------
    threshold : float
        Dead-band threshold around zero. Values within +/- threshold are
        set to zero.
    """

    threshold: float  # dead-band threshold around zero

    def measure(self, y: T) -> T:
        def apply_deadband(val: float) -> float:
            return 0.0 if abs(val) < self.threshold else val

        if isinstance(y, (float, int)):
            return apply_deadband(float(y))
        if isinstance(y, pd.DataFrame):
            return y.where(y.abs() >= self.threshold, 0.0)
        if isinstance(y, pd.Series):
            return y.where(y.abs() >= self.threshold, 0.0)
        if isinstance(y, np.ndarray):
            return np.where(np.abs(y) < self.threshold, 0.0, y)
        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class SaturationSensor(Sensor):
    """A sensor that clips (saturates) the input value to a given range.

    Parameters
    ----------
    min_val : float
        Minimum value the sensor can output.
    max_val : float
        Maximum value the sensor can output.
    """

    min_val: float
    max_val: float

    def measure(self, y: T) -> T:
        if isinstance(y, (float, int)):
            return float(np.clip(y, self.min_val, self.max_val))
        if isinstance(y, pd.DataFrame):
            return y.clip(lower=self.min_val, upper=self.max_val)
        if isinstance(y, pd.Series):
            return y.clip(lower=self.min_val, upper=self.max_val)
        if isinstance(y, np.ndarray):
            return np.clip(y, self.min_val, self.max_val)
        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class DriftSensor(Sensor):
    """A sensor that introduces a drift (bias) in the measurements.

    The drift is based on elapsed simulation time and a serializable initial
    offset. Runtime state is independent for every sensor instance.

    Parameters
    ----------
    offset_rate : float
        Rate at which the offset increases with elapsed time.
    initial_offset : float, default=0.0
        Initial bias applied before elapsed-time drift.
    current_offset : float, default=0.0
        Runtime accumulated offset. Initialized from ``initial_offset``.
    """

    offset_rate: float  # bias increasing per unit of elapsed time
    initial_offset: float = 0.0  # serializable initial bias
    current_offset: float = 0.0  # runtime state for this measurement

    def __post_init__(self) -> None:
        if self.current_offset == 0.0 and self.initial_offset != 0.0:
            self.current_offset = self.initial_offset

    def measure(self, y: T) -> T:
        """Return the measurement with elapsed-time drift applied."""
        if isinstance(y, pd.Series):
            time_values = pd.to_numeric(pd.Series(list(y.index)), errors="coerce")
            if time_values.isna().all():
                elapsed = np.arange(len(y), dtype=float)
            else:
                elapsed = time_values.to_numpy(dtype=float) - float(
                    time_values.to_numpy(dtype=float)[0]
                )
            series_bias = self.current_offset + self.offset_rate * elapsed
            if len(series_bias) > 0:
                self.current_offset = float(series_bias[-1])
            return y + pd.Series(series_bias, index=y.index)

        if isinstance(y, pd.DataFrame):
            time_values = pd.to_numeric(pd.Series(list(y.index)), errors="coerce")
            if time_values.isna().all():
                elapsed = np.arange(len(y), dtype=float)
            else:
                elapsed = time_values.to_numpy(dtype=float) - float(
                    time_values.to_numpy(dtype=float)[0]
                )
            series_bias = self.current_offset + self.offset_rate * elapsed
            if len(series_bias) > 0:
                self.current_offset = float(series_bias[-1])
            return y.add(series_bias, axis=0)

        if isinstance(y, np.ndarray):
            if y.ndim == 0:
                scalar_bias = self.current_offset
                self.current_offset = self.current_offset + self.offset_rate
                return np.asarray(y + scalar_bias)
            elapsed = np.arange(y.shape[0], dtype=float)
            bias_values = self.current_offset + self.offset_rate * elapsed
            self.current_offset = float(np.asarray(bias_values).reshape(-1)[-1])
            if y.ndim == 1:
                return y + bias_values
            return y + bias_values.reshape(-1, *([1] * (y.ndim - 1)))

        if isinstance(y, (float, int)):
            scalar_bias = self.current_offset
            self.current_offset = self.current_offset + self.offset_rate
            return float(y + scalar_bias)

        raise TypeError(f"Unsupported type {type(y)}")


@dataclass
class FirstOrderLowPassSensor(Sensor):
    """Apply a causal first-order low-pass response to sampled measurements.

    This is a generic response approximation, not a model of a particular
    pressure transducer. Samples are treated as uniformly spaced. The
    continuous first-order response has cutoff_frequency_hz as its -3 dB
    frequency, with time constant 1 / (2 pi cutoff_frequency_hz). Its exact
    zero-order-hold discretization uses the stable recurrence
    y[n] = y[n-1] + alpha * (x[n] - y[n-1]), where
    alpha = 1 - exp(-2 pi cutoff_frequency_hz sampling_interval_s).

    Parameters
    ----------
    sampling_interval_s : float
        Time between consecutive samples, in seconds.
    cutoff_frequency_hz : float
        Positive -3 dB cutoff frequency, in hertz. It must be strictly below
        the sample Nyquist frequency 1 / (2 * sampling_interval_s).
    initial_value : float, optional
        Initial output state before the first sample. If omitted, the first
        output is initialized to the first input sample. A specified initial
        value is used to calculate the first filtered output.

    Notes
    -----
    Each call processes its input as an independent record; filter state is
    not carried between calls. The response is causal, uses no future samples,
    and introduces no noise or quantization. Signal values retain their input
    units.
    """

    sampling_interval_s: float
    cutoff_frequency_hz: float
    initial_value: float | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("sampling_interval_s", self.sampling_interval_s),
            ("cutoff_frequency_hz", self.cutoff_frequency_hz),
        ):
            if (
                isinstance(value, (bool, np.bool_))
                or not isinstance(value, (int, float, np.integer, np.floating))
                or not np.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{name} must be a finite positive number.")

        nyquist_frequency_hz = 0.5 / self.sampling_interval_s
        if self.cutoff_frequency_hz >= nyquist_frequency_hz:
            raise ValueError(
                "cutoff_frequency_hz must be below the sample Nyquist frequency."
            )

        if self.initial_value is not None and (
            isinstance(self.initial_value, (bool, np.bool_))
            or not isinstance(self.initial_value, (int, float, np.integer, np.floating))
            or not np.isfinite(self.initial_value)
        ):
            raise ValueError("initial_value must be finite when provided.")

    def _filter_samples(self, values: np.ndarray) -> np.ndarray:
        """Filter samples along the leading (time) dimension."""
        sample_values = np.asarray(values, dtype=float)
        if sample_values.ndim == 0:
            sample_values = sample_values.reshape(1)
            scalar_input = True
        else:
            scalar_input = False

        output = np.empty_like(sample_values, dtype=float)
        if sample_values.shape[0] == 0:
            return output.reshape(values.shape) if scalar_input else output

        alpha = -np.expm1(
            -2.0 * np.pi * self.cutoff_frequency_hz * self.sampling_interval_s
        )
        if self.initial_value is None:
            previous = np.array(sample_values[0], copy=True)
        else:
            previous = np.full(sample_values.shape[1:], self.initial_value, dtype=float)

        for index, sample in enumerate(sample_values):
            previous = previous + alpha * (sample - previous)
            output[index] = previous

        if scalar_input:
            return output.reshape(())
        return output

    def measure(self, y: T) -> T:
        """Return the causally filtered signal, preserving its container type."""
        if isinstance(y, (float, int, np.integer, np.floating)):
            values = self._filter_samples(np.asarray(y, dtype=float))
            return float(values)
        if isinstance(y, pd.DataFrame):
            values = self._filter_samples(y.to_numpy(dtype=float))
            return pd.DataFrame(values, index=y.index, columns=y.columns)
        if isinstance(y, pd.Series):
            values = self._filter_samples(y.to_numpy(dtype=float))
            return pd.Series(values, index=y.index, name=y.name)
        if isinstance(y, np.ndarray):
            return self._filter_samples(y)
        raise TypeError(f"Unsupported type {type(y)}")


class CompositeSensor(Sensor):
    """A sensor composed of other sensors, applied in sequence.

    Parameters
    ----------
    *sensors : Sensor
        Sensors to chain, applied in the order given (the output of each
        sensor is fed as input to the next).
    """

    def __init__(self, *sensors: Sensor):
        """Store the sensors to be chained together.

        Parameters
        ----------
        *sensors : Sensor
            Sensors to chain, applied in the order given.
        """
        self.sensors = sensors

    def measure(self, y: T) -> T:
        """Apply each chained sensor's `measure()` in sequence.

        Parameters
        ----------
        y : float, numpy.ndarray, pandas.DataFrame, or pandas.Series
            True signal value(s) to measure.

        Returns
        -------
        Same type as `y`
            Measured value(s) after applying all chained sensors.
        """
        val: Any = y
        for s in self.sensors:
            val = s.measure(val)
        return cast(T, val)
