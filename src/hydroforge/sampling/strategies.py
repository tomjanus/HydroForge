"""Sampling strategies for uncertainty quantification.

This module provides various sampling strategies for generating scenarios
from uncertain parameters, including:

- Monte Carlo (MC): Random sampling
- Latin Hypercube Sampling (LHS): Stratified sampling
- Sobol sequences: Quasi-random low-discrepancy sequences
- Halton sequences: Alternative quasi-random sequences
- Conditional/Hierarchical Monte Carlo: Sequential sampling with dependencies
- Nested Monte Carlo: Inner-outer sampling for multilevel uncertainty
- Stratified sampling: Layered sampling with controlled coverage
- `GibbsSampler`: legacy independent marginal resampling; not MCMC
- Scenario trees: Discretized branching for decision analysis
- Mixed strategies: Different sampling methods for different parameter groups
"""

from typing import Protocol, Any, Mapping, Optional, Sequence, Callable, cast
from typing import Generator
import warnings
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum, auto
import uuid
import hashlib
import json
import numpy as np
from SALib.sample import latin as salib_latin
from scipy.stats import qmc as scipy_qmc
from ..uncertainty.parameters import Parameter

# Sentinel used to detect explicit ``calc_second_order`` compatibility input.
_CALC_SECOND_ORDER_UNSET = object()


class SamplingStrategy(Enum):
    """Enumeration of available sampling strategies."""

    MONTE_CARLO = auto()
    LATIN_HYPERCUBE = auto()
    SOBOL = auto()
    HALTON = auto()
    MIXED = auto()
    CONDITIONAL_MC = auto()
    NESTED_MC = auto()
    STRATIFIED = auto()
    GIBBS = auto()
    SCENARIO_TREE = auto()


class IDGenerator(Protocol):
    """Protocol for unique ID generators."""

    def generate(self) -> str:
        """Generate a new unique ID."""


@dataclass
class UUIDGenerator:
    """Generates unique scenario IDs."""

    prefix: str = "scenario"

    def generate(self) -> str:
        """Generate a new unique ID."""
        return f"{self.prefix}-{uuid.uuid4().hex}"


@dataclass
class DeterministicHashGenerator:
    """Generates unique scenario IDs based on parameter values."""

    scenario: Mapping[str, Any]
    prefix: str = "scenario"
    hash_len: int = 10

    def __post_init__(self):
        if self.scenario is None:
            raise ValueError(f"scenario must be provided for {self.__class__.__name__}")

    def generate(self) -> str:
        """Generate a new unique ID based on parameter values."""
        # Serialize the values to a JSON string with sorted keys
        payload = json.dumps(
            self.scenario,
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return f"{self.prefix}-{digest[:self.hash_len]}"


@dataclass(frozen=True, init=False)
class Scenario:
    """One sampled realization of all parameters."""

    values: dict[str, Any]  # parameter name → sampled value
    id: str  # scenario id
    metadata: dict[str, Any] | None = field(default=None)
    weight: float = field(default=1.0)

    def __init__(
        self,
        values: dict[str, Any],
        id: str,
        metadata: dict[str, Any] | None = None,
        weight: float | None = None,
        design_weight: float | None = None,
        **kwargs: Any,
    ) -> None:
        if weight is None and design_weight is not None:
            weight = design_weight
        if weight is None:
            weight = kwargs.pop("design_weight", None)
        if weight is None:
            weight = kwargs.pop("weight", 1.0)
        if weight is None:
            weight = 1.0
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "id", id)
        object.__setattr__(self, "metadata", metadata)
        object.__setattr__(self, "weight", float(weight))

    @property
    def design_weight(self) -> float:
        """Alias for :attr:`weight` (typed normalized design weight)."""
        return self.weight


# ================================================================
#  Base Sampler Class
# ================================================================


class Sampler(ABC):
    """Base class for all sampling strategies.

    Provides an interface for sampling scenarios given a set of parameters.
    Each sampling strategy must implement the `generate` method.

    Attributes:
        parameters: List of Parameter objects to sample from
        id_generator: Strategy for generating scenario IDs (can be an instance or class)
        seed: Optional non-negative integer for local stochastic sampling. If
            omitted, stochastic samplers record an entropy-derived effective
            seed in generated Scenario metadata.

    Raises:
        ValueError: If parameters list is empty in subclass methods
    """

    def __init__(
        self,
        parameters: Parameter | Sequence[Parameter],
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        *,
        seed: int | None = None,
    ):
        if isinstance(parameters, Parameter):
            self.parameters = [parameters]
        else:
            self.parameters = list(parameters)
        self.id_generator = id_generator or UUIDGenerator()
        if seed is not None and (
            isinstance(seed, bool) or not isinstance(seed, (int, np.integer))
        ):
            raise TypeError("seed must be an integer or None")
        if seed is not None and seed < 0:
            raise ValueError("seed must be non-negative")
        self.seed = int(seed) if seed is not None else None
        self._seed_sequence: np.random.SeedSequence | None = None
        self._rng: np.random.Generator | None = None
        self._effective_seed: int | None = None

        if not self.parameters:
            warnings.warn("Sampler initialized with empty parameter list", UserWarning)

    @abstractmethod
    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate n scenarios.

        Args:
            n: Number of scenarios to generate

        Yields:
            Scenario objects with sampled parameter values
        """

    def _reset_parameters(self):
        """Reset all parameters to allow new sampling."""
        for p in self.parameters:
            p.reset()

    def _get_seed_sequence(self) -> np.random.SeedSequence:
        """Lazily create the sampler's reproducible root seed sequence."""
        if self._seed_sequence is None:
            self._seed_sequence = np.random.SeedSequence(self.seed)
            self._effective_seed = int(cast(int, self._seed_sequence.entropy))
        return self._seed_sequence

    def _get_rng(self) -> np.random.Generator:
        """Return a local generator for stochastic sampling."""
        if self._rng is None:
            self._rng = np.random.default_rng(self._get_seed_sequence())
        return self._rng

    def _spawn_child_seed(self) -> int:
        """Derive a deterministic, distinct integer seed for a child sampler."""
        child_sequence = self._get_seed_sequence().spawn(1)[0]
        state = child_sequence.generate_state(4)
        return sum(int(word) << (32 * index) for index, word in enumerate(state))

    def _scenario_metadata(
        self,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Add the effective sampler seed to existing scenario metadata."""
        if self._effective_seed is None:
            return metadata
        result = dict(metadata or {})
        result["effective_seed"] = self._effective_seed
        return result

    def _create_scenario_id(self, scenario_values: dict[str, Any]) -> str:
        """Create a scenario ID using the configured ID generator.

        Args:
            scenario_values: Dictionary of parameter names to values

        Returns:
            Generated scenario ID string
        """
        if isinstance(self.id_generator, type):
            if issubclass(self.id_generator, DeterministicHashGenerator):
                id_gen: Any = self.id_generator(scenario=scenario_values)
            else:
                id_gen = self.id_generator()
            return id_gen.generate()
        return self.id_generator.generate()


# ================================================================
#  Monte Carlo Sampler
# ================================================================


class MonteCarloSampler(Sampler):
    """Monte Carlo sampling strategy using random sampling.

    This is the simplest sampling strategy where each parameter is sampled
    independently using its own distribution with random u values.
    """

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate n scenarios using Monte Carlo sampling."""
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        rng = self._get_rng()
        for _ in range(n):
            self._reset_parameters()
            scenario_values = {p.name: p.sample_with_rng(rng) for p in self.parameters}
            scenario_id = self._create_scenario_id(scenario_values)
            yield Scenario(
                values=scenario_values,
                id=scenario_id,
                metadata=self._scenario_metadata(),
            )


# ================================================================
#  Latin Hypercube Sampler
# ================================================================


class LatinHypercubeSampler(Sampler):
    """Latin Hypercube Sampling (LHS) strategy.

    LHS ensures better space-filling properties by dividing the sample space
    into equally probable intervals and sampling once from each interval.
    """

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate n scenarios using Latin Hypercube Sampling."""
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        n_params = len(self.parameters)
        if n_params == 0:
            raise ValueError("No parameters provided for sampling")

        # Generate LHS samples in [0, 1]^d space
        problem = {
            "num_vars": n_params,
            "names": [p.name for p in self.parameters],
            "bounds": [[0, 1]] * n_params,
        }

        rng = self._get_rng()
        # SALib's latin.sample returns shape (n, n_params)
        unit_samples = salib_latin.sample(problem, n, seed=rng)

        # Convert unit samples to parameter values
        for i in range(n):
            self._reset_parameters()
            scenario_values: dict[str, Any] = {}
            for j, param in enumerate(self.parameters):
                u = unit_samples[i, j]
                scenario_values[param.name] = param.sample_with_rng(rng, u=u)

            scenario_id = self._create_scenario_id(scenario_values)
            yield Scenario(
                values=scenario_values,
                id=scenario_id,
                metadata=self._scenario_metadata(),
            )


# ================================================================
#  Sobol Sampler
# ================================================================


class SobolSampler(Sampler):
    """Scrambled Sobol quasi-Monte Carlo sampler.

    The sampler generates exactly ``n`` points from a scrambled Sobol
    sequence. It is a generic quasi-Monte Carlo design generator; it does not
    construct a Saltelli sensitivity design and does not compute sensitivity
    indices.

    Attributes:
        calc_second_order: Deprecated compatibility option. ``True`` is
            rejected; ``False`` is retained for compatibility.
        skip_values: Explicit offset into the Sobol sequence. Retained for
            compatibility and applied with a warning.
    """

    def __init__(
        self,
        parameters: Sequence[Parameter],
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        calc_second_order: Any = _CALC_SECOND_ORDER_UNSET,
        skip_values: int = 0,
        *,
        seed: int | None = None,
    ):
        super().__init__(parameters, id_generator, seed=seed)
        if not parameters:
            raise ValueError("SobolSampler requires at least one parameter")

        self._calc_second_order_explicit = (
            calc_second_order is not _CALC_SECOND_ORDER_UNSET
        )
        if calc_second_order is _CALC_SECOND_ORDER_UNSET:
            calc_second_order = False
        if calc_second_order is True:
            raise ValueError(
                "calc_second_order=True is not supported by the generic "
                "SobolSampler; Saltelli sensitivity designs are out of scope"
            )
        self.calc_second_order = bool(calc_second_order)
        self.skip_values = skip_values

        if self._calc_second_order_explicit:
            warnings.warn(
                "calc_second_order is deprecated and ignored by the generic "
                "SobolSampler",
                DeprecationWarning,
                stacklevel=2,
            )
        if self.skip_values:
            warnings.warn(
                "skip_values is a deprecated explicit Sobol sequence offset",
                UserWarning,
                stacklevel=2,
            )

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate exactly ``n`` scenarios from a scrambled Sobol sequence."""
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        n_params = len(self.parameters)
        if n_params == 0:
            raise ValueError("No parameters provided for sampling")

        if self._calc_second_order_explicit:
            warnings.warn(
                "calc_second_order is deprecated and ignored by the generic "
                "SobolSampler",
                DeprecationWarning,
                stacklevel=2,
            )
        if self.skip_values:
            warnings.warn(
                "skip_values is a deprecated explicit Sobol sequence offset",
                UserWarning,
                stacklevel=2,
            )
        if (n & (n - 1)) != 0:
            warnings.warn(
                "The balance properties of Sobol' points require n to be a "
                "power of 2; returning the requested count without rounding",
                UserWarning,
                stacklevel=2,
            )

        rng = self._get_rng()
        sobol = scipy_qmc.Sobol(
            d=n_params,
            scramble=True,
            seed=rng,
        )
        if self.skip_values:
            sobol.fast_forward(int(self.skip_values))

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            unit_samples = sobol.random(n)

        # Convert unit samples to parameter values
        for i in range(n):
            self._reset_parameters()
            scenario_values: dict[str, Any] = {}
            for j, param in enumerate(self.parameters):
                u = float(unit_samples[i, j])
                scenario_values[param.name] = param.sample_with_rng(rng, u=u)

            scenario_id = self._create_scenario_id(scenario_values)
            yield Scenario(
                values=scenario_values,
                id=scenario_id,
                metadata=self._scenario_metadata(),
            )


# ================================================================
#  Halton Sampler
# ================================================================


class HaltonSampler(Sampler):
    """Halton sequence sampler for quasi-random sampling.

    Halton sequences are another type of low-discrepancy sequence,
    often used as an alternative to Sobol sequences.

    Attributes:
        skip_values: Number of initial sequence values to skip
        primes: List of prime numbers to use as bases (one per parameter)
    """

    def __init__(
        self,
        parameters: Sequence[Parameter],
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        skip_values: int = 0,
        primes: Optional[Sequence[int]] = None,
        *,
        seed: int | None = None,
    ):
        # Halton is deterministic; accepting seed keeps it composable with
        # strategies that uniformly pass child seeds to their base sampler.
        super().__init__(parameters, id_generator, seed=seed)
        if not parameters:
            raise ValueError("HaltonSampler requires at least one parameter")
        self.skip_values = skip_values
        # Use default primes if not provided
        default_primes = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47]
        self.primes = primes or default_primes[: len(parameters)]

        if len(self.primes) < len(parameters):
            raise ValueError(
                f"Need at least {len(parameters)} primes for Halton sequence, "
                f"but only {len(self.primes)} provided"
            )

    def _halton_sequence(self, index: int, base: int) -> float:
        """Generate a single value from Halton sequence."""
        result = 0.0
        f = 1.0 / base
        i = index
        while i > 0:
            result += f * (i % base)
            i //= base
            f /= base
        return result

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate n scenarios using Halton sequences."""
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        for i in range(self.skip_values, self.skip_values + n):
            self._reset_parameters()
            scenario_values: dict[str, Any] = {}

            for j, param in enumerate(self.parameters):
                u = self._halton_sequence(i, self.primes[j])
                scenario_values[param.name] = param.sample_from_unit(u)

            scenario_id = self._create_scenario_id(scenario_values)
            yield Scenario(values=scenario_values, id=scenario_id)


# ================================================================
#  Conditional/Hierarchical Monte Carlo Sampler
# ================================================================


@dataclass
class ConditionalLayer:
    """Defines a layer in conditional/hierarchical sampling.

    Attributes:
        parameters: Parameters to sample in this layer
        condition_func: Optional function to compute values based on previous layers
                       Signature: condition_func(previous_values: dict) -> dict
                       Returns dict mapping parameter names to conditional values
    """

    parameters: Sequence[Parameter]
    condition_func: Optional[Callable[[dict], dict]] = None


class ConditionalMonteCarloSampler(Sampler):
    """Conditional/Hierarchical Monte Carlo sampling.

    Samples parameters in layers where later layers can depend on earlier ones.
    This implements p(X₁)p(X₂|X₁)p(X₃|X₁,X₂)...

    Example:
        # Layer 1: Sample climate regime
        # Layer 2: Sample temperature conditional on regime
        # Layer 3: Sample demand conditional on temperature

    Attributes:
        layers: Ordered sequence of ConditionalLayer objects
    """

    def __init__(
        self,
        layers: Sequence[ConditionalLayer],
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        *,
        seed: int | None = None,
    ):
        # Collect all parameters from all layers
        all_parameters: list[Parameter] = []
        for layer in layers:
            all_parameters.extend(layer.parameters)

        if not all_parameters:
            raise ValueError(
                "ConditionalMonteCarloSampler requires at least one parameter across all layers"
            )

        super().__init__(all_parameters, id_generator, seed=seed)
        self.layers = list(layers)

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate n scenarios using conditional sampling."""
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        rng = self._get_rng()
        for _ in range(n):
            self._reset_parameters()
            scenario_values: dict[str, Any] = {}

            # Sample layer by layer
            for layer in self.layers:
                # Apply conditioning if provided
                if layer.condition_func is not None:
                    conditional_values = layer.condition_func(scenario_values)
                    # Update nominal values or apply transformations
                    for param in layer.parameters:
                        if param.name in conditional_values:
                            # Store the conditional value
                            scenario_values[param.name] = conditional_values[param.name]
                            continue

                # Sample parameters in this layer
                for param in layer.parameters:
                    if param.name not in scenario_values:
                        scenario_values[param.name] = param.sample_with_rng(rng)

            scenario_id = self._create_scenario_id(scenario_values)
            yield Scenario(
                values=scenario_values,
                id=scenario_id,
                metadata=self._scenario_metadata(),
            )


# ================================================================
#  Nested Monte Carlo Sampler
# ================================================================


@dataclass
class NestedSamplingSpec:
    """Specification for nested (inner-outer) sampling.

    Attributes:
        outer_parameters: Parameters for outer loop (macro-level uncertainties)
        inner_parameters: Parameters for inner loop (conditional uncertainties)
        n_inner: Number of inner samples per outer sample
        inner_sampler_class: Sampler class for inner loop (default: MonteCarloSampler)
        inner_sampler_kwargs: Additional kwargs for inner sampler
    """

    outer_parameters: Sequence[Parameter]
    inner_parameters: Sequence[Parameter]
    n_inner: int = 10
    inner_sampler_class: type[Sampler] | None = None
    inner_sampler_kwargs: dict[str, Any] = field(default_factory=dict)


class NestedMonteCarloSampler(Sampler):
    """Nested Monte Carlo sampling (inner-outer sampling).

    Useful for evaluating E_X[E_{Y|X}[f(X,Y)]]:
    - Outer loop: sample macro-level uncertainties (e.g., climate scenarios)
    - Inner loop: sample conditional uncertainties (e.g., operational outcomes)

    Each outer sample generates n_inner inner samples.

    Attributes:
        spec: NestedSamplingSpec defining the nested structure
    """

    def __init__(
        self,
        spec: NestedSamplingSpec,
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        *,
        seed: int | None = None,
    ):
        all_parameters = list(spec.outer_parameters) + list(spec.inner_parameters)
        super().__init__(all_parameters, id_generator, seed=seed)
        self.spec = spec
        if "seed" in spec.inner_sampler_kwargs:
            raise ValueError(
                "inner_sampler_kwargs must not set 'seed'; nested child seeds "
                "are derived from the root seed"
            )

        # Set default inner sampler
        if spec.inner_sampler_class is None:
            self.spec.inner_sampler_class = MonteCarloSampler

        # Validate n_inner
        if spec.n_inner <= 0:
            raise ValueError(f"n_inner must be positive, got {spec.n_inner}")

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate scenarios using nested sampling.

        Args:
            n: Number of outer loop samples

        Yields:
            Scenarios with metadata indicating outer/inner indices
        """
        if n <= 0:
            raise ValueError(f"Number of outer samples must be positive, got {n}")

        rng = self._get_rng()
        for outer_idx in range(n):
            # Sample outer parameters
            self._reset_parameters()
            outer_values = {}
            for param in self.spec.outer_parameters:
                param.reset()
                outer_values[param.name] = param.sample_with_rng(rng)

            # Create inner sampler
            inner_seed = self._spawn_child_seed()
            inner_sampler = cast(type[Sampler], self.spec.inner_sampler_class)(
                self.spec.inner_parameters,
                id_generator=None,
                seed=inner_seed,
                **self.spec.inner_sampler_kwargs,
            )

            # Generate inner samples
            for inner_idx, inner_scenario in enumerate(
                inner_sampler.generate(self.spec.n_inner)
            ):
                # Combine outer and inner values
                combined_values = {**outer_values, **inner_scenario.values}

                # Create scenario with nested structure metadata
                scenario_id = self._create_scenario_id(combined_values)
                metadata = {
                    "outer_index": outer_idx,
                    "inner_index": inner_idx,
                    "outer_values": outer_values,
                    "inner_values": inner_scenario.values,
                    "inner_sampler_seed": inner_seed,
                }

                yield Scenario(
                    values=combined_values,
                    id=f"{scenario_id}-o{outer_idx}-i{inner_idx}",
                    metadata=self._scenario_metadata(metadata),
                )


# ================================================================
#  Stratified Sampler
# ================================================================


@dataclass(frozen=True)
class Stratum:
    """Definition of a stratum in the parameter space.

    A stratum defines a region of the parameter space from which scenarios are
    sampled. Bounds are interpreted as value-space bounds and sampling within a
    bounded parameter is performed from the parameter's conditional distribution
    within those bounds.

    Parameters
    ----------
    name
        Unique name identifying the stratum.
    bounds
        Mapping from parameter names to ``(lower, upper)`` bounds.
        Parameters not included in ``bounds`` retain their original distribution.
    weight
        Relative probability assigned to the stratum when ``n_samples`` is not
        specified. Weights are normalized across all weighted strata.
    n_samples
        Fixed number of samples to generate from the stratum. If specified,
        ``weight`` is ignored for sample allocation.

    Notes
    -----
    For a parameter ``X`` with CDF ``F`` and stratum bounds ``(L, U)``, sampling is performed according to
    .. math:: X \\mid L \\leq X \\leq U
    using the transformation
    .. math:: X = F^{-1}\\left[ F(L) + u\\{F(U)-F(L)\\} \\right],
    where ``u ~ Uniform(0, 1)``. This preserves the original parameter distribution conditional
    on the stratum rather than replacing it with a uniform distribution.
    """

    name: str
    bounds: dict[str, tuple[float, float]]
    weight: float = 1.0
    n_samples: Optional[int] = None


def __post_init__(self) -> None:
    """Validate the stratum definition."""
    if not self.name:
        raise ValueError("Stratum name must not be empty.")
    if self.weight < 0:
        raise ValueError(
            f"Stratum '{self.name}' has negative weight: " f"{self.weight}."
        )
    if self.n_samples is not None and self.n_samples < 0:
        raise ValueError(
            f"Stratum '{self.name}' has negative n_samples: " f"{self.n_samples}."
        )
    for parameter_name, bounds in self.bounds.items():
        if len(bounds) != 2:
            raise ValueError(
                f"Bounds for parameter '{parameter_name}' in stratum "
                f"'{self.name}' must contain exactly two values."
            )
        lower, upper = bounds
        if not np.isfinite(lower) or not np.isfinite(upper):
            raise ValueError(
                f"Bounds for parameter '{parameter_name}' in stratum "
                f"'{self.name}' must be finite."
            )
        if lower > upper:
            raise ValueError(
                f"Invalid bounds for parameter '{parameter_name}' "
                f"in stratum '{self.name}': "
                f"lower={lower} > upper={upper}."
            )


class StratifiedSampler(Sampler):
    """Generate scenarios using stratified sampling.

    The parameter space is divided into user-defined strata. Samples are
    generated independently within each stratum, with sample allocation
    controlled either by fixed sample counts or relative stratum weights.

    Parameters
    ----------
    parameters
        Parameters to sample.
    strata
        Sequence of :class:`Stratum` definitions.
    base_sampler_class
        Sampler used to generate the underlying unit-space design. The
        default is :class:`MonteCarloSampler`.
    id_generator
        Generator used to create scenario identifiers.

    Notes
    -----
    A stratum does not simply clip or rescale samples produced by the base
    sampler. For bounded parameters, the original parameter distribution is
    conditioned on the specified bounds.

    Parameters not explicitly bounded by a stratum are sampled according to
    their original distributions.

    Examples
    --------
    >>> strata = [
    ...     Stratum(
    ...         name="low",
    ...         bounds={"flow": (0.0, 30.0)},
    ...         weight=0.2,
    ...     ),
    ...     Stratum(
    ...         name="normal",
    ...         bounds={"flow": (30.0, 70.0)},
    ...         weight=0.6,
    ...     ),
    ...     Stratum(
    ...         name="peak",
    ...         bounds={"flow": (70.0, 100.0)},
    ...         weight=0.2,
    ...     ),
    ... ]

    >>> sampler = StratifiedSampler(parameters, strata)
    >>> scenarios = list(sampler.generate(100))
    """

    def __init__(
        self,
        parameters: Sequence[Parameter],
        strata: Sequence[Stratum],
        base_sampler_class: type[Sampler] | None = None,
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        *,
        seed: int | None = None,
    ) -> None:
        super().__init__(parameters, id_generator, seed=seed)
        if not strata:
            raise ValueError("StratifiedSampler requires at least one stratum.")
        self.strata = list(strata)
        self.base_sampler_class = base_sampler_class or MonteCarloSampler
        self._validate_strata()

    def _validate_strata(self) -> None:
        """Validate the collection of strata and check CDF availability.

        Raises
        ------
        ValueError
            If stratum names are not unique, if strata reference unknown parameters,
            if weights are invalid, or if stratified sampling is impossible.
        CDFNotAvailable
            If a parameter used in stratum bounds does not support CDF evaluation.
        """
        from hydroforge.uncertainty.common import CDFNotAvailable

        names = [stratum.name for stratum in self.strata]

        if len(names) != len(set(names)):
            raise ValueError("Stratum names must be unique.")

        parameter_names = {parameter.name for parameter in self.parameters}

        for stratum in self.strata:
            unknown_parameters = set(stratum.bounds) - parameter_names

            if unknown_parameters:
                names_str = ", ".join(sorted(unknown_parameters))
                raise ValueError(
                    f"Stratum '{stratum.name}' defines bounds for unknown "
                    f"parameter(s): {names_str}."
                )

            # Check that bounded parameters support CDF evaluation
            for param_name in stratum.bounds:
                param = next(p for p in self.parameters if p.name == param_name)
                try:
                    # Test CDF with a sample value to check availability
                    param.cdf(param.nominal_value)
                except CDFNotAvailable as e:
                    raise CDFNotAvailable(
                        f"Cannot use stratified sampling with parameter '{param_name}': {str(e)}"
                    ) from e

        weighted_strata = [
            stratum for stratum in self.strata if stratum.n_samples is None
        ]

        if weighted_strata:
            total_weight = sum(stratum.weight for stratum in weighted_strata)

            if total_weight <= 0:
                raise ValueError(
                    "The total weight of strata without fixed sample counts "
                    "must be greater than zero."
                )

    def _allocate_samples(self, n: int) -> dict[str, int]:
        """Allocate ``n`` samples among the strata.

        Fixed ``n_samples`` values are allocated first. Remaining samples are
        allocated proportionally to the weights using the largest-remainder
        method so that the final allocation sums exactly to ``n``.
        """
        allocation = {stratum.name: 0 for stratum in self.strata}

        fixed_total = sum(
            stratum.n_samples
            for stratum in self.strata
            if stratum.n_samples is not None
        )

        if fixed_total > n:
            raise ValueError(
                "The sum of fixed stratum sample counts "
                f"({fixed_total}) exceeds the requested number "
                f"of samples ({n})."
            )

        for stratum in self.strata:
            if stratum.n_samples is not None:
                allocation[stratum.name] = stratum.n_samples

        remaining = n - fixed_total

        weighted_strata = [
            stratum for stratum in self.strata if stratum.n_samples is None
        ]

        if not weighted_strata or remaining == 0:
            return allocation

        total_weight = sum(stratum.weight for stratum in weighted_strata)

        if total_weight <= 0:
            raise ValueError(
                "The total weight of weighted strata must be greater " "than zero."
            )

        # Compute ideal allocations.
        ideal = {
            stratum.name: (remaining * stratum.weight / total_weight)
            for stratum in weighted_strata
        }

        # Allocate integer parts first.
        for stratum in weighted_strata:
            allocation[stratum.name] = int(np.floor(ideal[stratum.name]))

        # Distribute the remaining samples according to largest remainders.
        allocated = sum(allocation[stratum.name] for stratum in weighted_strata)

        remainder = remaining - allocated

        ranked = sorted(
            weighted_strata,
            key=lambda stratum: (ideal[stratum.name] - allocation[stratum.name]),
            reverse=True,
        )

        for stratum in ranked[:remainder]:
            allocation[stratum.name] += 1

        return allocation

    @staticmethod
    def _conditional_unit_interval(
        parameter: Parameter,
        lower: float,
        upper: float,
        u: float,
    ) -> float:
        """Map a unit sample to the CDF interval defined by bounds.

        Parameters
        ----------
        parameter
            Parameter whose distribution is being sampled.
        lower, upper
            Bounds defining the stratum.
        u
            Unit-interval sample.

        Returns
        -------
        float
            Unit-interval value corresponding to the conditional
            distribution within ``[lower, upper]``.

        Raises
        ------
        CDFNotAvailable
            If the parameter's CDF cannot be evaluated (e.g., categorical parameters).
        ValueError
            If the CDF values are invalid or the stratum bounds are inconsistent.
        """
        from hydroforge.uncertainty.common import CDFNotAvailable

        try:
            # Evaluate CDF at stratum bounds
            lower_cdf = float(parameter.cdf(lower))
            upper_cdf = float(parameter.cdf(upper))
        except CDFNotAvailable as e:
            raise CDFNotAvailable(
                f"Cannot perform stratified sampling on parameter '{parameter.name}': {str(e)}"
            ) from e

        if not 0.0 <= lower_cdf <= 1.0:
            raise ValueError(
                f"CDF evaluated at lower bound {lower} returned "
                f"{lower_cdf} for parameter '{parameter.name}'. "
                f"CDF values must be in [0, 1]."
            )
        if not 0.0 <= upper_cdf <= 1.0:
            raise ValueError(
                f"CDF evaluated at upper bound {upper} returned "
                f"{upper_cdf} for parameter '{parameter.name}'. "
                f"CDF values must be in [0, 1]."
            )
        if upper_cdf < lower_cdf:
            raise ValueError(
                f"Invalid CDF interval for parameter '{parameter.name}': "
                f"F({lower})={lower_cdf} > F({upper})={upper_cdf}. "
                f"Check that lower < upper and parameter is properly configured."
            )

        return lower_cdf + u * (upper_cdf - lower_cdf)

    def _sample_stratum(
        self,
        stratum: Stratum,
        n: int,
        *,
        base_sampler_seed: int,
        unit_rng: np.random.Generator,
    ) -> Generator[dict[str, object], None, None]:
        """Generate parameter values for one stratum.

        Samples from the conditional distribution within the stratum bounds.
        For bounded parameters, CDFs are used to map unit-interval samples
        to the conditional distribution.

        Parameters
        ----------
        stratum : Stratum
            Stratum definition with bounds and allocation.
        n : int
            Number of samples to generate from this stratum.

        Yields
        ------
        dict[str, object]
            Parameter values sampled from the stratum.

        Raises
        ------
        CDFNotAvailable
            If a bounded parameter does not support CDF evaluation.
        ValueError
            If parameter bounds are invalid or inconsistent.
        """
        from hydroforge.uncertainty.common import CDFNotAvailable

        if n <= 0:
            return

        # Generate an underlying sample design.
        base_sampler = self.base_sampler_class(
            self.parameters,
            id_generator=None,
            seed=base_sampler_seed,
        )
        parameter_by_name = {parameter.name: parameter for parameter in self.parameters}

        for scenario in base_sampler.generate(n):
            values = dict(scenario.values)
            for parameter_name, (
                lower,
                upper,
            ) in stratum.bounds.items():
                parameter = parameter_by_name[parameter_name]

                # Obtain a unit-space representation of the existing
                # sample. This requires the base sampler to expose its
                # unit-space values. If it does not, generate the unit
                # values independently below.
                #
                # For Monte Carlo this should ideally come directly from
                # the RNG rather than from an already transformed value.
                if hasattr(scenario, "unit_values"):
                    u = float(scenario.unit_values[parameter_name])
                else:
                    # Fall back to a direct uniform draw. This preserves
                    # the conditional-distribution interpretation, although
                    # it means that the base sampler's design is not used
                    # for bounded parameters.
                    u = float(unit_rng.random())

                try:
                    conditional_u = self._conditional_unit_interval(
                        parameter,
                        lower,
                        upper,
                        u,
                    )
                except (CDFNotAvailable, ValueError) as e:
                    # Re-raise with additional context
                    raise type(e)(
                        f"Error sampling stratum '{stratum.name}' for parameter '{parameter_name}': {str(e)}"
                    ) from e

                values[parameter_name] = parameter.sample_from_unit(conditional_u)
            yield values

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate ``n`` scenarios using stratified sampling.

        Parameters
        ----------
        n
            Total number of scenarios to generate.

        Yields
        ------
        Scenario
            Generated scenario with stratum information stored in metadata.

        Raises
        ------
        ValueError
            If ``n`` is not positive or the stratum configuration is invalid.
        """
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}.")
        allocation = self._allocate_samples(n)

        for stratum in self.strata:
            n_stratum = allocation[stratum.name]
            if n_stratum <= 0:
                continue
            base_sampler_seed = self._spawn_child_seed()
            unit_rng_seed = self._spawn_child_seed()
            for values in self._sample_stratum(
                stratum,
                n_stratum,
                base_sampler_seed=base_sampler_seed,
                unit_rng=np.random.default_rng(unit_rng_seed),
            ):
                scenario_id = self._create_scenario_id(values)
                metadata = {
                    "stratum": stratum.name,
                    "base_sampler_seed": base_sampler_seed,
                    "unit_rng_seed": unit_rng_seed,
                }
                yield Scenario(
                    values=values,
                    id=f"{scenario_id}-{stratum.name}",
                    metadata=self._scenario_metadata(metadata),
                )


# ================================================================
#  Legacy independent resampling (`GibbsSampler`)
# ================================================================


class GibbsSampler(Sampler):
    """Deprecated legacy independent marginal resampler with a misleading name.

    .. deprecated::
        ``GibbsSampler`` is deprecated because its name is misleading: it
        performs independent marginal resampling, not Gibbs sampling or MCMC.
        Use ``MonteCarloSampler`` for the supported independent sampling
        workflow. The class remains available for compatibility and is not
        removed in Stage 4.

    Each parameter is sampled independently from its marginal distribution.
    This implementation does not use conditional distributions and does not
    implement Gibbs sampling or a Markov chain Monte Carlo (MCMC) method.

    Attributes:
        n_burn_in: Number of initial independent draws to discard.
        n_thin: Keep every ``n_thin``-th independent draw.
        initial_values: Initial values accepted for compatibility; they do not
            affect the independent draws.
    """

    def __init__(
        self,
        parameters: Sequence[Parameter],
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        n_burn_in: int = 100,
        n_thin: int = 1,
        initial_values: Optional[dict[str, Any]] = None,
        *,
        seed: int | None = None,
    ):
        warnings.warn(
            "GibbsSampler is deprecated: its name is misleading because it "
            "performs independent marginal resampling, not Gibbs sampling or "
            "MCMC. Use MonteCarloSampler for the supported independent "
            "sampling workflow. GibbsSampler remains available for "
            "compatibility and is not removed in Stage 4.",
            DeprecationWarning,
            stacklevel=2,
        )
        super().__init__(parameters, id_generator, seed=seed)
        if n_burn_in < 0:
            raise ValueError(f"n_burn_in must be non-negative, got {n_burn_in}")
        if n_thin <= 0:
            raise ValueError(f"n_thin must be positive, got {n_thin}")
        self.n_burn_in = n_burn_in
        self.n_thin = n_thin
        self.initial_values = initial_values or {}

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate ``n`` scenarios using independent marginal draws.

        ``n_burn_in`` and ``n_thin`` control how many independent draws are
        discarded. They do not define MCMC burn-in or thinning.
        """
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")
        if self.n_thin <= 0:
            raise ValueError(f"Thinning parameter must be positive, got {self.n_thin}")

        rng = self._get_rng()
        # Initialize compatibility state; values do not condition later draws.
        current_values = {}
        for param in self.parameters:
            if param.name in self.initial_values:
                current_values[param.name] = self.initial_values[param.name]
            else:
                # Use nominal value as initial state
                current_values[param.name] = param.nominal_value

        iteration = 0
        samples_generated = 0

        # Total iterations needed

        while samples_generated < n:
            # Draw each parameter independently from its marginal distribution.
            for param in self.parameters:
                param.reset()
                # In a full implementation, we'd pass current_values to inform
                # the conditional distribution. For now, just sample.
                current_values[param.name] = param.sample_with_rng(rng)

            iteration += 1

            # Skip burn-in period
            if iteration <= self.n_burn_in:
                continue

            # Apply thinning
            if (iteration - self.n_burn_in) % self.n_thin != 0:
                continue

            # Keep this sample
            scenario_id = self._create_scenario_id(current_values)
            metadata = {"iteration": iteration, "chain_position": samples_generated}

            yield Scenario(
                values=current_values.copy(),
                id=f"{scenario_id}-iter{iteration}",
                metadata=self._scenario_metadata(metadata),
            )

            samples_generated += 1


# ================================================================
#  Scenario Tree Sampler
# ================================================================


@dataclass
class ScenarioTreeNode:
    """Node in a scenario tree.

    Attributes:
        name: Node identifier
        probability: Probability of this branch (conditional on parent)
        parameter_values: Fixed parameter values at this node
        children: Child nodes (sub-scenarios)
        level: Tree level (0 = root)
    """

    name: str
    probability: float
    parameter_values: dict[str, Any] = field(default_factory=dict)
    children: list["ScenarioTreeNode"] = field(default_factory=list)
    level: int = 0

    def add_child(self, child: "ScenarioTreeNode"):
        """Add a child node."""
        child.level = self.level + 1
        self.children.append(child)

    def get_paths(self) -> list[list["ScenarioTreeNode"]]:
        """Get all paths from this node to leaves."""
        if not self.children:
            return [[self]]

        all_paths = []
        for child in self.children:
            child_paths = child.get_paths()
            for path in child_paths:
                all_paths.append([self] + path)

        return all_paths


class ScenarioTreeSampler(Sampler):
    """Scenario tree sampling for sequential decision problems.

    Discretizes uncertainty into a tree structure where:
    - Each node represents a state/decision point
    - Branches represent alternative scenarios
    - Probabilities are assigned to branches

    Common in:
    - Stochastic programming
    - Energy/water system planning
    - Multi-stage decision analysis

    Attributes:
        root: Root node of the scenario tree
    """

    def __init__(
        self,
        parameters: Sequence[Parameter],
        root: ScenarioTreeNode,
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        *,
        seed: int | None = None,
    ):
        super().__init__(parameters, id_generator, seed=seed)
        if root is None:
            raise ValueError("ScenarioTreeSampler requires a root node")
        self.root = root

    def generate(self, n: Optional[int] = None) -> Generator[Scenario, None, None]:
        """Generate scenarios by traversing tree paths.

        Args:
            n: Optional limit on number of scenarios. If None, generates all paths.

        Yields:
            One scenario per tree path from root to leaf
        """
        if n is not None and n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        # Get all paths from root to leaves
        paths = self.root.get_paths()

        if not paths:
            raise ValueError(
                "Scenario tree has no paths (tree is empty or has no leaf nodes)"
            )

        path_parameter_names = [
            {name for node in path for name in node.parameter_values} for path in paths
        ]
        parameter_names = {parameter.name for parameter in self.parameters}
        has_unspecified_parameters = any(
            parameter_names - names for names in path_parameter_names
        )
        uses_randomness = (
            n is not None and n < len(paths)
        ) or has_unspecified_parameters
        rng = self._get_rng() if uses_randomness else None

        # Optionally sample a subset of paths
        if n is not None and n < len(paths):
            # Sample paths based on their probabilities
            path_probs = []
            for path in paths:
                prob = 1.0
                for node in path:
                    prob *= node.probability
                path_probs.append(prob)

            # Normalize probabilities
            total_prob = sum(path_probs)
            path_probs = [p / total_prob for p in path_probs]

            # Sample paths
            assert rng is not None
            indices = rng.choice(len(paths), size=n, replace=True, p=path_probs)
            paths = [paths[i] for i in indices]

        # Generate scenario for each path
        for path_idx, path in enumerate(paths):
            self._reset_parameters()

            # Combine parameter values along the path
            scenario_values: dict[str, Any] = {}
            path_probability = 1.0
            path_names = []

            for node in path:
                scenario_values.update(node.parameter_values)
                path_probability *= node.probability
                path_names.append(node.name)

            # Sample any parameters not specified in tree
            for param in self.parameters:
                if param.name not in scenario_values:
                    assert rng is not None
                    scenario_values[param.name] = param.sample_with_rng(rng)

            scenario_id = self._create_scenario_id(scenario_values)
            path_str = "->".join(path_names)

            metadata = {
                "path": path_str,
                "path_probability": path_probability,
                "tree_depth": len(path) - 1,
            }

            yield Scenario(
                values=scenario_values,
                id=f"{scenario_id}-{path_str}",
                metadata=(
                    self._scenario_metadata(metadata) if rng is not None else metadata
                ),
            )


# ================================================================
#  Mixed Strategy Sampler
# ================================================================


@dataclass
class ParameterGroup:
    """Group of parameters sharing the same sampling strategy.

    Attributes:
        parameters: List of parameters in this group
        strategy: Sampling strategy for this group
        sampler_kwargs: Additional arguments for the sampler
    """

    parameters: Sequence[Parameter]
    strategy: SamplingStrategy
    sampler_kwargs: dict[str, Any] = field(default_factory=dict)


class MixedStrategySampler(Sampler):
    """Sampler that uses different strategies for different parameter groups.

    This allows combining multiple sampling strategies, for example:
    - Use Sobol sequences for continuous parameters
    - Use Monte Carlo for categorical parameters
    - Use LHS for discrete parameters

    Parameters
    ----------
    groups
        Sequence of :class:`ParameterGroup` objects defining the sampling
        strategy for each disjoint subset of parameters.
    id_generator
        Scenario ID generator (instance or class).
    seed
        Optional root seed for reproducible child designs.
    dependence_groups
        Optional declaration of dependence groups used only to validate that
        every declared group stays within a single child group.  Sampling
        itself remains independent across child groups; the supplied groups
        do not alter the generated values and no correlation is applied here.
        Dependence belongs to :class:`~hydroforge.sampling.plans.SamplingPlan`
        and the uncertainty specification, not to this sampler.

        Accepted forms (documented and explicit):

        * ``None`` (default): no dependence groups.
        * A sequence of parameter-name strings, interpreted as one group
          containing all of those parameters.
        * A sequence of groups, where each group is either a sequence of
          parameter-name strings (or ``Parameter`` objects) or a mapping
          with a required ``"parameters"`` key whose value is such a
          sequence.  Additional keys (for example ``"correlation"``) are
          accepted and ignored.
        * A mapping from a group name to a group definition in either of
          the two group forms above.

        Strings are never interpreted as iterables of characters, and
        mappings without a ``"parameters"`` key are rejected.  Duplicate
        members within a group, empty groups, and overlapping groups are
        rejected.

    Attributes:
        groups: List of ParameterGroup objects defining sampling strategies
        dependence_groups: Validated list of dependence groups (as frozensets
            of parameter names).

    Child designs are joined row-by-row by position.  This composition
    provides no general whole-design, independence, or low-discrepancy
    guarantee.
    """

    def __init__(
        self,
        groups: Sequence[ParameterGroup],
        id_generator: IDGenerator | type[IDGenerator] | None = None,
        *,
        seed: int | None = None,
        dependence_groups: Sequence[Any] | Mapping[Any, Any] | None = None,
    ):
        # Collect all parameters from all groups
        all_parameters: list[Parameter] = []
        for group in groups:
            all_parameters.extend(group.parameters)

        if not all_parameters:
            raise ValueError(
                "MixedStrategySampler requires at least one parameter across all groups"
            )

        super().__init__(all_parameters, id_generator, seed=seed)
        self.groups = list(groups)
        if any("seed" in group.sampler_kwargs for group in self.groups):
            raise ValueError(
                "sampler_kwargs must not set 'seed'; mixed child seeds are "
                "derived from the root seed"
            )

        self.dependence_groups = self._normalize_dependence_groups(dependence_groups)
        self._validate_mixed_configuration()

        self.sub_samplers = []
        child_seeds = []
        for group in self.groups:
            sampler_class = self._get_sampler_class(group.strategy)
            child_seed = self._spawn_child_seed()
            child_seeds.append(child_seed)
            sub_sampler = sampler_class(
                group.parameters,
                id_generator=None,  # Don't generate IDs for sub-samplers
                seed=child_seed,
                **group.sampler_kwargs,
            )
            self.sub_samplers.append(sub_sampler)
        self.child_seeds = tuple(child_seeds)

    @staticmethod
    def _is_parameter_like(value: Any) -> bool:
        return (
            not isinstance(value, (str, bytes, Mapping, list, tuple, set, frozenset))
            and hasattr(value, "name")
        )

    @staticmethod
    def _parameter_name(parameter: Any) -> str:
        if isinstance(parameter, str):
            return parameter
        if hasattr(parameter, "name"):
            return str(parameter.name)
        raise ValueError(f"invalid dependence group member: {parameter!r}")

    def _member_names_from_collection(self, value: Any) -> list[str]:
        """Extract a flat list of parameter names from a documented member collection."""
        if isinstance(value, str):
            raise ValueError(
                "dependence group members must be provided as a sequence, "
                "not a string"
            )
        if isinstance(value, Mapping):
            raise ValueError(
                "dependence group members must be a sequence of parameter "
                "names, not a mapping"
            )
        if not isinstance(value, (list, tuple, set, frozenset)):
            if self._is_parameter_like(value):
                return [str(value.name)]
            raise ValueError(
                "dependence group members must be strings or Parameter objects"
            )

        names: list[str] = []
        for element in value:
            if isinstance(element, str):
                if not element:
                    raise ValueError("parameter names must be non-empty strings")
                names.append(element)
            elif self._is_parameter_like(element):
                names.append(str(element.name))
            elif isinstance(element, (list, tuple, set, frozenset)):
                raise ValueError(
                    "dependence group members must be parameter names, not "
                    "nested collections"
                )
            else:
                raise ValueError(
                    "dependence group members must be strings or Parameter "
                    f"objects, got {type(element)!r}"
                )
        if not names:
            raise ValueError("dependence group must not be empty")
        if len(names) != len(set(names)):
            raise ValueError(
                "duplicate parameter(s) in dependence group: "
                + ", ".join(sorted({n for n in names if names.count(n) > 1}))
            )
        return names

    def _normalize_one_dependence_group(
        self, item: Any, group_name: str = "dependence group"
    ) -> frozenset[str]:
        """Normalize one documented dependence-group form into a frozenset."""
        if isinstance(item, str):
            raise ValueError(
                f"{group_name}: dependence group must be a sequence or mapping, "
                "not a string"
            )
        if isinstance(item, Mapping):
            if "parameters" not in item:
                raise ValueError(
                    f"{group_name}: dependence group mapping must contain a "
                    "'parameters' key"
                )
            names = self._member_names_from_collection(item["parameters"])
            return frozenset(names)
        if isinstance(item, (list, tuple, set, frozenset)):
            # A top-level sequence of strings/parameters is a single group.
            if item and all(
                isinstance(element, str) or self._is_parameter_like(element)
                for element in item
            ):
                names = self._member_names_from_collection(item)
                return frozenset(names)
            # Otherwise treat each element as a separate group? This helper is
            # for one group only; nested collections are flattened above.
            names = self._member_names_from_collection(item)
            return frozenset(names)
        if self._is_parameter_like(item):
            return frozenset([str(item.name)])
        raise ValueError(
            f"{group_name}: dependence group must be a sequence or mapping, "
            f"got {type(item)!r}"
        )

    def _normalize_dependence_groups(
        self, value: Any
    ) -> list[frozenset[str]]:
        if value is None:
            return []
        if isinstance(value, str):
            raise ValueError(
                "dependence_groups must not be a string; pass a sequence of "
                "parameter names or groups"
            )
        groups: list[frozenset[str]] = []

        if isinstance(value, Mapping):
            for name, item in value.items():
                if not isinstance(name, str) or not name:
                    raise ValueError(
                        "dependence group names must be non-empty strings"
                    )
                groups.append(
                    self._normalize_one_dependence_group(item, f"group {name!r}")
                )
        elif isinstance(value, (list, tuple, set, frozenset)):
            if value and all(
                isinstance(element, str) or self._is_parameter_like(element)
                for element in value
            ):
                groups.append(
                    self._normalize_one_dependence_group(value, "dependence group")
                )
            else:
                for index, item in enumerate(value):
                    groups.append(
                        self._normalize_one_dependence_group(
                            item, f"group {index}"
                        )
                    )
        else:
            raise ValueError(
                "dependence_groups must be None, a sequence, or a mapping, "
                f"got {type(value)!r}"
            )

        # Validate non-empty and disjointness.
        for group in groups:
            if not group:
                raise ValueError("dependence group must not be empty")
        seen: set[str] = set()
        for group in groups:
            overlap = seen & set(group)
            if overlap:
                raise ValueError(
                    "overlapping parameter(s) across dependence groups: "
                    + ", ".join(sorted(overlap))
                    + " (dependence groups must be disjoint)"
                )
            seen |= set(group)

        return groups

    def _child_parameter_names(self) -> list[list[str]]:
        return [
            [self._parameter_name(parameter) for parameter in group.parameters]
            for group in self.groups
        ]

    def _validate_mixed_configuration(self) -> None:
        child_names = self._child_parameter_names()
        flat_names = [name for names in child_names for name in names]

        if any(not names for names in child_names):
            raise ValueError(
                "MixedStrategySampler requires at least one parameter in each group"
            )
        if len(flat_names) != len(set(flat_names)):
            duplicates = sorted(
                {name for name in flat_names if flat_names.count(name) > 1}
            )
            raise ValueError(
                "overlapping parameter names across child groups: "
                + ", ".join(duplicates)
            )

        all_names = set(flat_names)
        for dependence_group in self.dependence_groups:
            if not dependence_group:
                raise ValueError("dependence group must not be empty")
            unknown = sorted(set(dependence_group) - all_names)
            if unknown:
                raise ValueError(
                    "unknown parameter(s) in dependence group: " + ", ".join(unknown)
                )
            containing = [
                index
                for index, names in enumerate(child_names)
                if set(dependence_group).issubset(set(names))
            ]
            if not containing:
                raise ValueError(
                    "dependence group "
                    + repr(sorted(dependence_group))
                    + " is split across child groups"
                )

    def _get_sampler_class(self, strategy: SamplingStrategy) -> type[Sampler]:
        """Get the sampler class for a given strategy."""
        mapping: dict[SamplingStrategy, type[Sampler]] = {
            SamplingStrategy.MONTE_CARLO: MonteCarloSampler,
            SamplingStrategy.LATIN_HYPERCUBE: LatinHypercubeSampler,
            SamplingStrategy.SOBOL: SobolSampler,
            SamplingStrategy.HALTON: HaltonSampler,
        }
        return mapping[strategy]

    def generate(self, n: int) -> Generator[Scenario, None, None]:
        """Generate n scenarios using mixed sampling strategies."""
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")
        self._validate_mixed_configuration()

        # Generate samples from each sub-sampler
        sub_generators = [sub_sampler.generate(n) for sub_sampler in self.sub_samplers]

        # Combine samples from each group
        for _ in range(n):
            self._reset_parameters()
            scenario_values: dict[str, Any] = {}
            child_metadata = []

            for sub_gen in sub_generators:
                sub_scenario = next(sub_gen)
                scenario_values.update(sub_scenario.values)
                child_metadata.append(sub_scenario.metadata)

            scenario_id = self._create_scenario_id(scenario_values)
            metadata = {
                "child_seeds": self.child_seeds,
                "group_metadata": tuple(child_metadata),
            }
            yield Scenario(
                values=scenario_values,
                id=scenario_id,
                metadata=self._scenario_metadata(metadata),
            )
