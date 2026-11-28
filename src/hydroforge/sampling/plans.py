"""Runtime sampling plans for uncertainty specifications.

This module implements the ``SamplingPlan`` runtime abstraction introduced for
Stage 4.  A plan consumes an :class:`UncertaintySpecification`, owns design,
seed, and allocation choices, and yields :class:`Scenario` objects.  Sampler
choices, sample counts, and seeds are deliberately kept outside the serialized
specification.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generator, Mapping, cast

import numpy as np
from scipy import __version__ as _scipy_version
from scipy.stats import norm

from ..uncertainty.parameters import Parameter, ParameterType
from ..uncertainty.specification.models import (
    UncertaintySpecification,
    DependenceGroupDefinition,
)
from ..uncertainty.specification import SpecificationError
from .strategies import (
    DeterministicHashGenerator,
    SamplingStrategy,
    Scenario,
    UUIDGenerator,
)


def _coerce_specification(specification: Any) -> UncertaintySpecification:
    if isinstance(specification, UncertaintySpecification):
        return specification
    if isinstance(specification, Mapping):
        return UncertaintySpecification.from_dict(dict(specification))
    if hasattr(specification, "from_dict"):
        return specification.from_dict(specification)
    raise TypeError(
        "specification must be an UncertaintySpecification or mapping, "
        f"got {type(specification)!r}"
    )


def _is_stochastic(parameter: Parameter) -> bool:
    uncertainty = parameter.uncertainty
    class_name = type(uncertainty).__name__
    if class_name in {"NoUncertainty", "BiasUncertainty"}:
        return False
    distribution = getattr(uncertainty, "distribution", None)
    if (
        distribution is not None
        and type(distribution).__name__.endswith("DiracDeltaDistribution")
        or type(distribution).__name__ == "DiracDeltaDistribution"
    ):
        return False
    # Categorical dirac distributions are also non-stochastic.
    if distribution is not None and "DiracDelta" in type(distribution).__name__:
        return False
    return True


_SUPPORTED_PARAMETER_TYPES = {
    ParameterType.NUMERICAL,
    ParameterType.DISCRETE,
    ParameterType.BINARY,
}


def _validate_matrix(name: str, matrix: np.ndarray, d: int) -> None:
    if matrix.shape != (d, d):
        raise ValueError(
            f"dependence group {name!r}: correlation matrix must be {d}x{d}"
        )
    if not np.all(np.isfinite(matrix)):
        raise ValueError(
            f"dependence group {name!r}: correlation entries must be finite"
        )
    eps = float(np.finfo(float).eps)
    tol = 100.0 * eps * d * max(1.0, float(np.linalg.norm(matrix, 2)))
    if np.any(matrix < -1.0 - tol) or np.any(matrix > 1.0 + tol):
        raise ValueError(
            f"dependence group {name!r}: correlation entries must lie in [-1, 1]"
        )
    if np.any(np.abs(np.diag(matrix) - 1.0) > tol):
        raise ValueError(
            f"dependence group {name!r}: correlation matrix must have a unit diagonal"
        )
    if np.any(np.abs(matrix - matrix.T) > tol):
        raise ValueError(
            f"dependence group {name!r}: correlation matrix must be symmetric"
        )
    try:
        eigvals = np.linalg.eigvalsh((matrix + matrix.T) / 2.0)
    except np.linalg.LinAlgError as exc:
        raise ValueError(
            f"dependence group {name!r}: correlation matrix must be positive semidefinite"
        ) from exc
    if float(eigvals.min()) < -tol:
        raise ValueError(
            f"dependence group {name!r}: correlation matrix must be positive semidefinite"
        )


@dataclass
class SamplingPlan:
    """Runtime plan for generating scenarios from an uncertainty specification.

    Parameters
    ----------
    specification
        Optional default specification consumed when ``generate`` is called
        without one.
    strategy
        Built-in design strategy. Only ``SamplingStrategy.MONTE_CARLO`` is
        supported by this ticket; other values fail clearly.
    seed
        Requested seed. ``None`` derives an entropy-based effective seed.
    id_generator
        Scenario ID generator (instance or class).
    options
        Arbitrary design options recorded in provenance.
    """

    specification: Any = None
    strategy: Any = SamplingStrategy.MONTE_CARLO
    seed: int | None = None
    id_generator: Any = None
    options: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.strategy, str):
            try:
                self.strategy = SamplingStrategy[self.strategy.upper()]
            except KeyError:
                raise ValueError(f"unknown sampling strategy {self.strategy!r}")
        if self.id_generator is None:
            self.id_generator = UUIDGenerator()
        if self.options is None:
            self.options = {}
        if self.seed is not None and (
            isinstance(self.seed, bool) or not isinstance(self.seed, (int, np.integer))
        ):
            raise TypeError("seed must be an integer or None")
        if self.seed is not None and self.seed < 0:
            raise ValueError("seed must be non-negative")
        if self.seed is not None:
            self.seed = int(self.seed)

    def _make_id(self, scenario_values: dict[str, Any]) -> str:
        gen = self.id_generator
        if isinstance(gen, type):
            if issubclass(gen, DeterministicHashGenerator):
                id_gen: Any = gen(scenario=scenario_values)
            else:
                id_gen = gen()
            return id_gen.generate()
        return gen.generate()

    def generate(
        self,
        specification: Any = None,
        n: int | None = None,
        *,
        count: int | None = None,
        num_samples: int | None = None,
        size: int | None = None,
        seed: int | None = None,
    ) -> Generator[Scenario, None, None]:
        """Validate and generate scenarios.

        The method returns a lazy generator.
        Validation is performed when iteration begins before the first scenario is yielded.
        It does not return a materialized list.
        The spec's public example wraps ``plan.generate(...)`` in ``list(...)``::

            scenarios = list(plan.generate(specification, n=128))
        """
        # Resolve specification.
        if specification is None:
            specification = self.specification
        if specification is None:
            raise ValueError("a specification must be provided")
        spec = _coerce_specification(specification)

        # Resolve count.
        if n is None:
            n = (
                count
                if count is not None
                else num_samples if num_samples is not None else size
            )
        if n is None:
            raise ValueError("number of samples 'n' must be provided")
        n = int(cast(int, n))
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")

        # Resolve seed (allow override).
        requested_seed = self.seed if seed is None else seed
        if requested_seed is not None:
            if isinstance(requested_seed, bool) or not isinstance(
                requested_seed, (int, np.integer)
            ):
                raise TypeError("seed must be an integer or None")
            requested_seed = int(requested_seed)
            if requested_seed < 0:
                raise ValueError("seed must be non-negative")

        # Strategy support.
        if self.strategy != SamplingStrategy.MONTE_CARLO:
            raise ValueError(
                "SamplingPlan only supports Monte Carlo designs in this release; "
                f"got {self.strategy!r}"
            )

        # Scenario branches are downstream.
        if spec.scenarios:
            raise ValueError(
                "Scenario-branch sampling is not supported by the Monte Carlo "
                "SamplingPlan"
            )

        # Build parameters.
        if not spec.parameters:
            raise ValueError("specification defines no parameters")
        parameters: dict[str, Parameter] = {}
        for name in spec.parameters:
            parameters[name] = spec.create_parameter(name)

        # Dependence groups.
        raw_groups = spec.dependence or {}
        if isinstance(raw_groups, (list, tuple)):
            group_items = []
            for index, item in enumerate(raw_groups):
                if isinstance(item, Mapping):
                    group_name = item.get("name") or f"group_{index}"
                    group_items.append((str(group_name), item))
                else:
                    group_items.append((f"group_{index}", item))
        elif isinstance(raw_groups, Mapping):
            group_items = list(raw_groups.items())
        else:
            raise ValueError("dependence must be a mapping or list")

        group_defs: dict[str, DependenceGroupDefinition] = {}
        for group_name, group_raw in group_items:
            if isinstance(group_raw, DependenceGroupDefinition):
                group_defs[str(group_name)] = group_raw
            elif isinstance(group_raw, Mapping):
                # Re-validate via model.
                from ..uncertainty.specification.models import (
                    DependenceGroupDefinition as DGD,
                )

                group_defs[str(group_name)] = DGD.model_validate(group_raw)
            else:
                raise ValueError(f"invalid dependence group {group_name!r}")

        # Validate groups.
        all_group_params: list[str] = []
        group_param_sets: dict[str, list[str]] = {}
        group_matrices: dict[str, np.ndarray] = {}
        for group_name, group_def in group_defs.items():
            param_names = list(group_def.parameters)
            if not param_names:
                raise ValueError(f"dependence group {group_name!r} must not be empty")
            matrix = np.asarray(group_def.correlation, dtype=float)
            _validate_matrix(str(group_name), matrix, len(param_names))
            group_param_sets[str(group_name)] = param_names
            group_matrices[str(group_name)] = matrix
            for pname in param_names:
                if pname not in parameters:
                    raise SpecificationError(
                        f"unknown parameter {pname!r} in dependence group "
                        f"{group_name!r}"
                    )
                param = parameters[pname]
                if param.type not in _SUPPORTED_PARAMETER_TYPES:
                    raise ValueError(
                        f"parameter {pname!r} in dependence group "
                        f"{group_name!r} has unsupported type "
                        f"{param.type.name}; only continuous, ordered discrete, "
                        "and binary parameters are supported"
                    )
                if not _is_stochastic(param):
                    raise ValueError(
                        f"constant or non-stochastic parameter {pname!r} is not "
                        f"allowed in dependence group {group_name!r}"
                    )
                all_group_params.append(pname)

        # Disjoint groups.
        if len(set(all_group_params)) != len(all_group_params):
            raise ValueError("dependence groups must be disjoint")

        # Effective seed.
        seed_sequence = np.random.SeedSequence(requested_seed)
        effective_seed = int(cast(int, seed_sequence.entropy))
        rng = np.random.default_rng(seed_sequence)

        # Options/provenance.
        try:
            import hydroforge

            hf_version = getattr(hydroforge, "__version__", None)
        except Exception:  # pragma: no cover
            hf_version = None
        library_versions = {
            "numpy": np.__version__,
            "scipy": _scipy_version,
        }
        if hf_version is not None:
            library_versions["hydroforge"] = hf_version

        provenance = {
            "sampler": "MonteCarloSamplingPlan",
            "strategy": "monte_carlo",
            "options": dict(self.options or {}),
            "requested_seed": requested_seed,
            "effective_seed": effective_seed,
            "specification": {
                "schema_version": getattr(spec, "schema_version", None),
                "parameters": sorted(parameters),
                "dependence_groups": sorted(group_defs),
            },
            "branch_allocation": "iid",
            "library_versions": library_versions,
        }

        independent_params = [
            name for name in parameters if name not in set(all_group_params)
        ]

        for _ in range(n):
            values: dict[str, Any] = {}

            # Group draws.
            for group_name in sorted(group_defs):
                param_names = group_param_sets[group_name]
                matrix = group_matrices[group_name]
                d = len(param_names)
                if d == 1:
                    z = np.asarray([rng.standard_normal()], dtype=float)
                else:
                    z = rng.multivariate_normal(mean=np.zeros(d), cov=matrix)
                z = np.atleast_1d(z).astype(float)
                for idx, pname in enumerate(param_names):
                    u = float(norm.cdf(float(z[idx])))
                    # Clamp to open interval to avoid infinities.
                    u = min(max(u, np.finfo(float).tiny), 1.0 - np.finfo(float).eps)
                    param = parameters[pname]
                    sampled = param.sample_from_unit(u)
                    if isinstance(sampled, np.generic):
                        sampled = sampled.item()
                    elif isinstance(sampled, np.ndarray) and sampled.ndim == 0:
                        sampled = sampled.item()
                    values[pname] = sampled

            # Independent parameters.
            for pname in sorted(independent_params):
                param = parameters[pname]
                u = float(rng.random())
                sampled = param.sample_from_unit(u)
                if isinstance(sampled, np.generic):
                    sampled = sampled.item()
                elif isinstance(sampled, np.ndarray) and sampled.ndim == 0:
                    sampled = sampled.item()
                values[pname] = sampled

            scenario_id = self._make_id(values)
            metadata = {
                "effective_seed": effective_seed,
                "sampler": "MonteCarloSamplingPlan",
                "strategy": "monte_carlo",
                "provenance": provenance,
            }
            yield Scenario(
                values=values,
                id=scenario_id,
                metadata=metadata,
                weight=1.0 / n,
            )


# Alias for downstream naming convenience.
MonteCarloSamplingPlan = SamplingPlan


__all__ = ["SamplingPlan", "MonteCarloSamplingPlan"]
