"""Runtime sampling plans for uncertainty specifications.

This module implements the ``SamplingPlan`` runtime abstraction introduced for
Stage 4.  A plan consumes an :class:`UncertaintySpecification`, owns design,
seed, and allocation choices, and yields :class:`Scenario` objects.  Sampler
choices, sample counts, and seeds are deliberately kept outside the serialized
specification.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Generator, Mapping, cast

import numpy as np
from scipy import __version__ as _scipy_version
from scipy.stats import norm
from scipy.stats import qmc as scipy_qmc
import warnings

from ..uncertainty.correlation import (
    latent_correlation_factor,
    validate_latent_correlation,
)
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
    """Explicit typed/domain predicate for non-degenerate stochasticity."""
    return bool(parameter.uncertainty.is_stochastic())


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
    try:
        validate_latent_correlation(matrix)
    except ValueError as exc:
        raise ValueError(f"dependence group {name!r}: {exc}") from exc


@dataclass
class SamplingPlan:
    """Runtime plan for generating scenarios from an uncertainty specification.

    Parameters
    ----------
    specification
        Optional default specification consumed when ``generate`` is called
        without one.
    strategy
        Built-in design strategy. ``SamplingStrategy.MONTE_CARLO`` and
        ``SamplingStrategy.SOBOL`` are supported; other values fail clearly.
        Monte Carlo uses independent marginal draws; Sobol uses a scrambled
        quasi-Monte Carlo design.
    seed
        Requested seed. ``None`` derives an entropy-based effective seed.
    id_generator
        Scenario ID generator (instance or class).
    options
        Arbitrary design options recorded in provenance.
    branch_allocation
        Canonical branch allocation mode (``"iid"`` or ``"stratified"``).
    branch_counts
        Canonical per-branch counts for stratified allocation.
    complete_mixture
        Whether every positive-probability branch must receive a positive
        allocation in stratified mode.
    """

    specification: Any = None
    strategy: Any = SamplingStrategy.MONTE_CARLO
    seed: int | None = None
    id_generator: Any = None
    options: dict[str, Any] | None = None
    branch_allocation: Any = None
    branch_counts: Any = None
    complete_mixture: Any = None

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

    def _build_context(
        self,
        specification,
        n,
        count=None,
        num_samples=None,
        size=None,
        seed=None,
        branch_allocation=None,
        branch_counts=None,
        complete_mixture=None,
    ):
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
        if n is not None:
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
        if self.strategy not in (
            SamplingStrategy.MONTE_CARLO,
            SamplingStrategy.SOBOL,
        ):
            raise ValueError(
                "SamplingPlan only supports Monte Carlo and scrambled Sobol "
                "designs in this release; "
                f"got {self.strategy!r}"
            )
        is_sobol = self.strategy == SamplingStrategy.SOBOL
        sampler_name = "SobolSamplingPlan" if is_sobol else "MonteCarloSamplingPlan"
        strategy_name = "sobol" if is_sobol else "monte_carlo"

        # Scenario branches (conditional scenario sampling, issue #74).
        branches = _branch_items(spec)
        has_scenarios = bool(branches)

        # Build parameters (global).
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
        group_factors: dict[str, np.ndarray] = {}
        for group_name, group_def in group_defs.items():
            param_names = list(group_def.parameters)
            if not param_names:
                raise ValueError(f"dependence group {group_name!r} must not be empty")
            matrix = np.asarray(group_def.correlation, dtype=float)
            _validate_matrix(str(group_name), matrix, len(param_names))
            group_param_sets[str(group_name)] = param_names
            group_matrices[str(group_name)] = matrix
            group_factors[str(group_name)] = latent_correlation_factor(matrix)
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

        group_members = set(all_group_params)

        # Validate scenario branches (fixed values only outside groups, etc.).
        branch_items_list = branches
        branch_map: dict[str, Any] = {}
        branch_names: list[str] = []
        branch_probs: list[float] = []
        for bname, branch in branch_items_list:
            if bname in branch_map:
                raise ValueError(f"duplicate scenario branch name {bname!r}")
            branch_map[bname] = branch
            branch_names.append(bname)
            p = _branch_get(branch, "probability", None)
            if p is None:
                raise ValueError(f"branch {bname!r} missing probability")
            p = float(p)
            if not np.isfinite(p) or p < 0.0 or p > 1.0:
                raise ValueError(f"branch {bname!r} has invalid probability")
            branch_probs.append(p)
            values_raw = _branch_get(branch, "values", {}) or {}
            if not isinstance(values_raw, Mapping):
                raise ValueError(f"branch {bname!r} values must be a mapping")
            for vname in values_raw:
                if vname not in parameters:
                    raise ValueError(
                        f"unknown parameter {vname!r} in branch {bname!r} values"
                    )
                if vname in group_members:
                    raise ValueError(
                        f"scenario branch may not fix a dependence-group member: "
                        f"{vname!r} in branch {bname!r}"
                    )
            overrides_raw = _branch_get(branch, "overrides", {}) or {}
            if overrides_raw is None:
                overrides_raw = {}
            if not isinstance(overrides_raw, Mapping):
                raise ValueError(f"branch {bname!r} overrides must be a mapping")
            for pname, praw in overrides_raw.items():
                if pname not in parameters:
                    raise ValueError(
                        f"unknown parameter {pname!r} in branch {bname!r} overrides"
                    )

        # Probability sum check.
        if branch_items_list:
            k = len(branch_probs)
            eps = float(np.finfo(float).eps)
            prob_tol = (
                100.0
                * eps
                * max(1, k)
                * max(1.0, float(sum(abs(p) for p in branch_probs)))
            )
            if abs(sum(branch_probs) - 1.0) > prob_tol:
                raise ValueError("scenario branch probabilities must sum to 1")

        # Resolve allocation mode (canonical only).
        options = dict(self.options or {})
        mode_candidates = [
            branch_allocation,
            self.branch_allocation,
            options.get("branch_allocation"),
        ]
        resolved_mode: str | None = None
        for cand in mode_candidates:
            if cand is not None:
                resolved_mode = _normalize_branch_allocation(cand)
                break

        # Resolve counts (canonical only).
        count_candidates = [
            branch_counts,
            self.branch_counts,
            options.get("branch_counts"),
        ]
        resolved_counts_raw = None
        for cand in count_candidates:
            if cand is not None:
                resolved_counts_raw = cand
                break

        if resolved_counts_raw is not None and resolved_mode is None:
            resolved_mode = "stratified"
        if resolved_mode is None:
            resolved_mode = "iid"

        # Resolve complete-mixture flag (canonical only).
        cm_candidates = [
            complete_mixture,
            self.complete_mixture,
            options.get("complete_mixture"),
        ]
        resolved_complete: bool | None = None
        for cand in cm_candidates:
            if cand is not None:
                resolved_complete = bool(cand)
                break
        if resolved_complete is None:
            resolved_complete = True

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

        # Resolve counts mapping for stratified mode.
        resolved_counts: dict[str, int] | None = None
        if resolved_mode == "stratified":
            if resolved_counts_raw is None:
                raise ValueError(
                    "branch-stratified allocation requires per-branch counts"
                )
            if isinstance(resolved_counts_raw, Mapping):
                resolved_counts = {
                    str(k): int(v) for k, v in resolved_counts_raw.items()
                }
            elif isinstance(resolved_counts_raw, (list, tuple)):
                # align with branch order
                if len(resolved_counts_raw) != len(branch_names):
                    raise ValueError(
                        "per-branch counts length must match number of branches"
                    )
                resolved_counts = {
                    branch_names[i]: int(resolved_counts_raw[i])
                    for i in range(len(branch_names))
                }
            else:
                raise ValueError("per-branch counts must be a mapping or sequence")

            # Validate keys.
            for key in list(resolved_counts.keys()):
                if key not in branch_map:
                    raise ValueError(f"unknown branch in allocation: {key!r}")
            for bname in branch_names:
                if bname not in resolved_counts:
                    resolved_counts[bname] = 0

            for bname, cnt in resolved_counts.items():
                if isinstance(cnt, bool) or not isinstance(cnt, (int, np.integer)):
                    raise TypeError("branch counts must be integers")
                cnt_i = int(cnt)
                if cnt_i < 0:
                    raise ValueError("branch counts must be non-negative")
                resolved_counts[bname] = cnt_i

            # Complete mixture: positive-prob branches require >0.
            if resolved_complete:
                for bname, branch in branch_map.items():
                    p = float(_branch_get(branch, "probability"))
                    if p > 0.0 and resolved_counts.get(bname, 0) <= 0:
                        raise ValueError(
                            f"branch {bname!r} has positive probability but zero "
                            "allocation"
                        )

            n_total = int(sum(resolved_counts.values()))
            if n_total <= 0:
                raise ValueError("total branch allocation must be positive")
        else:
            # IID mode.
            if n is None:
                # allow counts sum as n if provided
                if resolved_counts_raw is not None:
                    if isinstance(resolved_counts_raw, Mapping):
                        n_total = int(sum(int(v) for v in resolved_counts_raw.values()))
                    elif isinstance(resolved_counts_raw, (list, tuple)):
                        n_total = int(sum(int(v) for v in resolved_counts_raw))
                    else:
                        n_total = None
                else:
                    n_total = None
            else:
                n_total = int(n)
            if n_total is None or n_total <= 0:
                raise ValueError("number of samples 'n' must be provided")
            n = n_total

        # If n provided in stratified mode, prefer counts sum (already n_total).
        if resolved_mode == "stratified":
            n = n_total

        n = int(cast(int, n))
        n_total_int = int(n)

        # Pre-validate branch parameters/overrides.
        branch_parameters_map: dict[str, dict[str, Parameter]] = {}
        for bname, branch in branch_map.items():
            bp = dict(parameters)
            overrides_raw = _branch_get(branch, "overrides", {}) or {}
            if overrides_raw is None:
                overrides_raw = {}
            from ..uncertainty.specification.models import ParameterDefinition as PD

            for pname, praw in overrides_raw.items():
                if isinstance(praw, PD):
                    pd = praw
                elif isinstance(praw, Mapping):
                    pd = PD.model_validate(praw)
                else:
                    pd = praw
                param = pd.create_parameter(name=pname)
                bp[pname] = param
                if pname in group_members and not _is_stochastic(param):
                    raise ValueError(
                        "scenario branch may not replace a dependence-group "
                        f"member with a constant/Dirac/non-stochastic "
                        f"marginal: {pname!r} in branch {bname!r}"
                    )
            branch_parameters_map[bname] = bp

        # Provenance.
        branch_prov_list = []
        for bname, branch in branch_map.items():
            cnt_val = (
                resolved_counts.get(bname, 0) if resolved_counts is not None else None
            )
            p_branch = float(_branch_get(branch, "probability"))
            if resolved_mode == "stratified" and cnt_val is not None and cnt_val > 0:
                bw: float | None = p_branch / cnt_val
            elif resolved_mode == "iid":
                bw = 1.0 / n if n else None
            else:
                bw = None
            branch_prov_list.append(
                {
                    "name": bname,
                    "probability": p_branch,
                    "count": cnt_val,
                    "weight": bw,
                }
            )

        provenance = {
            "sampler": sampler_name,
            "strategy": strategy_name,
            "options": dict(self.options or {}),
            "requested_seed": requested_seed,
            "effective_seed": effective_seed,
            "specification": {
                "schema_version": getattr(spec, "schema_version", None),
                "parameters": sorted(parameters),
                "dependence_groups": sorted(group_defs),
            },
            "branch_allocation": resolved_mode,
            "branch_names": list(branch_names),
            "branches": branch_prov_list,
            "library_versions": library_versions,
        }

        independent_params = [
            name for name in parameters if name not in set(all_group_params)
        ]

        def _sample_values(bname, branch, rng_local):
            bp = branch_parameters_map[bname]
            values: dict[str, Any] = {}
            # fixed values
            fixed = _branch_get(branch, "values", {}) or {}
            if fixed is None:
                fixed = {}
            for k, v in fixed.items():
                values[k] = v
            # group draws
            for group_name in sorted(group_defs):
                param_names = group_param_sets[group_name]
                factor = group_factors[group_name]
                d = len(param_names)
                z = factor @ np.atleast_1d(rng_local.standard_normal(d)).astype(float)
                z = np.atleast_1d(z).astype(float)
                for idx, pname in enumerate(param_names):
                    if pname in values:
                        continue
                    u = float(norm.cdf(float(z[idx])))
                    u = min(max(u, np.finfo(float).tiny), 1.0 - np.finfo(float).eps)
                    param = bp[pname]
                    sampled = param.sample_from_unit(u)
                    if isinstance(sampled, np.generic):
                        sampled = sampled.item()
                    elif isinstance(sampled, np.ndarray) and sampled.ndim == 0:
                        sampled = sampled.item()
                    values[pname] = sampled
            # independent params
            for pname in sorted(independent_params):
                if pname in values:
                    continue
                param = bp[pname]
                u = float(rng_local.random())
                sampled = param.sample_from_unit(u)
                if isinstance(sampled, np.generic):
                    sampled = sampled.item()
                elif isinstance(sampled, np.ndarray) and sampled.ndim == 0:
                    sampled = sampled.item()
                values[pname] = sampled
            # ensure all params present; fail explicitly if any missing
            for pname in parameters:
                if pname not in values:
                    raise ValueError(
                        f"parameter {pname!r} was not sampled for branch {bname!r}"
                    )
            return values

        _ctx_locals = {
            key: value
            for key, value in locals().items()
            if key not in ("self", "_ctx_locals")
        }
        return SimpleNamespace(**_ctx_locals)

    def _emit_without_scenarios(self, ctx):
        specification = ctx.specification  # noqa: F841
        n = ctx.n  # noqa: F841
        count = ctx.count  # noqa: F841
        num_samples = ctx.num_samples  # noqa: F841
        size = ctx.size  # noqa: F841
        seed = ctx.seed  # noqa: F841
        branch_allocation = ctx.branch_allocation  # noqa: F841
        branch_counts = ctx.branch_counts  # noqa: F841
        complete_mixture = ctx.complete_mixture  # noqa: F841
        spec = ctx.spec  # noqa: F841
        requested_seed = ctx.requested_seed  # noqa: F841
        is_sobol = ctx.is_sobol  # noqa: F841
        sampler_name = ctx.sampler_name  # noqa: F841
        strategy_name = ctx.strategy_name  # noqa: F841
        branches = ctx.branches  # noqa: F841
        has_scenarios = ctx.has_scenarios  # noqa: F841
        name = ctx.name  # noqa: F841
        raw_groups = ctx.raw_groups  # noqa: F841
        group_items = ctx.group_items  # noqa: F841
        group_members = ctx.group_members  # noqa: F841
        branch_items_list = ctx.branch_items_list  # noqa: F841
        branch_map = ctx.branch_map  # noqa: F841
        branch_probs = ctx.branch_probs  # noqa: F841
        options = ctx.options  # noqa: F841
        mode_candidates = ctx.mode_candidates  # noqa: F841
        resolved_mode = ctx.resolved_mode  # noqa: F841
        cand = ctx.cand  # noqa: F841
        count_candidates = ctx.count_candidates  # noqa: F841
        cm_candidates = ctx.cm_candidates  # noqa: F841
        resolved_complete = ctx.resolved_complete  # noqa: F841
        seed_sequence = ctx.seed_sequence  # noqa: F841
        effective_seed = ctx.effective_seed  # noqa: F841
        rng = ctx.rng  # noqa: F841
        hydroforge = ctx.hydroforge  # noqa: F841
        hf_version = ctx.hf_version  # noqa: F841
        library_versions = ctx.library_versions  # noqa: F841
        resolved_counts = ctx.resolved_counts  # noqa: F841
        n_total = ctx.n_total  # noqa: F841
        n_total_int = ctx.n_total_int  # noqa: F841
        branch_prov_list = ctx.branch_prov_list  # noqa: F841
        provenance = ctx.provenance  # noqa: F841
        _sample_values = ctx._sample_values  # noqa: F841
        all_group_params = ctx.all_group_params  # noqa: F841
        branch_names = ctx.branch_names  # noqa: F841
        branch_parameters_map = ctx.branch_parameters_map  # noqa: F841
        group_defs = ctx.group_defs  # noqa: F841
        group_matrices = ctx.group_matrices  # noqa: F841
        group_factors = ctx.group_factors  # noqa: F841
        group_param_sets = ctx.group_param_sets  # noqa: F841
        independent_params = ctx.independent_params  # noqa: F841
        parameters = ctx.parameters  # noqa: F841
        resolved_counts_raw = ctx.resolved_counts_raw  # noqa: F841
        # No scenarios.
        if not has_scenarios:
            if is_sobol:
                fixed_values: dict[str, Any] = {}
                vals_list = _generate_sobol_design(
                    parameters,
                    fixed_values,
                    n,
                    rng,
                    group_defs,
                    group_param_sets,
                    group_matrices,
                    set(all_group_params),
                )
                for values in vals_list:
                    scenario_id = self._make_id(values)
                    metadata = {
                        "effective_seed": effective_seed,
                        "sampler": sampler_name,
                        "strategy": strategy_name,
                        "provenance": dict(provenance),
                    }
                    yield Scenario(
                        values=values,
                        id=scenario_id,
                        metadata=metadata,
                        weight=1.0 / n,
                    )
                return
            for _ in range(n):
                values = {}
                for group_name in sorted(group_defs):
                    param_names = group_param_sets[group_name]
                    factor = group_factors[group_name]
                    d = len(param_names)
                    z = factor @ np.atleast_1d(rng.standard_normal(d)).astype(float)
                    z = np.atleast_1d(z).astype(float)
                    for idx, pname in enumerate(param_names):
                        u = float(norm.cdf(float(z[idx])))
                        u = min(max(u, np.finfo(float).tiny), 1.0 - np.finfo(float).eps)
                        param = parameters[pname]
                        sampled = param.sample_from_unit(u)
                        if isinstance(sampled, np.generic):
                            sampled = sampled.item()
                        elif isinstance(sampled, np.ndarray) and sampled.ndim == 0:
                            sampled = sampled.item()
                        values[pname] = sampled
                for pname in sorted(independent_params):
                    param = parameters[pname]
                    u = float(rng.random())
                    sampled = param.sample_from_unit(u)
                    if isinstance(sampled, np.generic):
                        sampled = sampled.item()
                    elif isinstance(sampled, np.ndarray) and sampled.ndim == 0:
                        sampled = sampled.item()
                    values[pname] = sampled
                for pname in parameters:
                    if pname not in values:
                        raise ValueError(f"parameter {pname!r} was not sampled")
                scenario_id = self._make_id(values)
                metadata = {
                    "effective_seed": effective_seed,
                    "sampler": sampler_name,
                    "strategy": strategy_name,
                    "provenance": dict(provenance),
                }
                yield Scenario(
                    values=values,
                    id=scenario_id,
                    metadata=metadata,
                    weight=1.0 / n,
                )
            return

    def _emit_iid(self, ctx):
        specification = ctx.specification  # noqa: F841
        n = ctx.n  # noqa: F841
        count = ctx.count  # noqa: F841
        num_samples = ctx.num_samples  # noqa: F841
        size = ctx.size  # noqa: F841
        seed = ctx.seed  # noqa: F841
        branch_allocation = ctx.branch_allocation  # noqa: F841
        branch_counts = ctx.branch_counts  # noqa: F841
        complete_mixture = ctx.complete_mixture  # noqa: F841
        spec = ctx.spec  # noqa: F841
        requested_seed = ctx.requested_seed  # noqa: F841
        is_sobol = ctx.is_sobol  # noqa: F841
        sampler_name = ctx.sampler_name  # noqa: F841
        strategy_name = ctx.strategy_name  # noqa: F841
        branches = ctx.branches  # noqa: F841
        has_scenarios = ctx.has_scenarios  # noqa: F841
        name = ctx.name  # noqa: F841
        raw_groups = ctx.raw_groups  # noqa: F841
        group_items = ctx.group_items  # noqa: F841
        group_members = ctx.group_members  # noqa: F841
        branch_items_list = ctx.branch_items_list  # noqa: F841
        branch_map = ctx.branch_map  # noqa: F841
        branch_probs = ctx.branch_probs  # noqa: F841
        options = ctx.options  # noqa: F841
        mode_candidates = ctx.mode_candidates  # noqa: F841
        resolved_mode = ctx.resolved_mode  # noqa: F841
        cand = ctx.cand  # noqa: F841
        count_candidates = ctx.count_candidates  # noqa: F841
        cm_candidates = ctx.cm_candidates  # noqa: F841
        resolved_complete = ctx.resolved_complete  # noqa: F841
        seed_sequence = ctx.seed_sequence  # noqa: F841
        effective_seed = ctx.effective_seed  # noqa: F841
        rng = ctx.rng  # noqa: F841
        hydroforge = ctx.hydroforge  # noqa: F841
        hf_version = ctx.hf_version  # noqa: F841
        library_versions = ctx.library_versions  # noqa: F841
        resolved_counts = ctx.resolved_counts  # noqa: F841
        n_total = ctx.n_total  # noqa: F841
        n_total_int = ctx.n_total_int  # noqa: F841
        branch_prov_list = ctx.branch_prov_list  # noqa: F841
        provenance = ctx.provenance  # noqa: F841
        _sample_values = ctx._sample_values  # noqa: F841
        all_group_params = ctx.all_group_params  # noqa: F841
        branch_names = ctx.branch_names  # noqa: F841
        branch_parameters_map = ctx.branch_parameters_map  # noqa: F841
        group_defs = ctx.group_defs  # noqa: F841
        group_matrices = ctx.group_matrices  # noqa: F841
        group_factors = ctx.group_factors  # noqa: F841
        group_param_sets = ctx.group_param_sets  # noqa: F841
        independent_params = ctx.independent_params  # noqa: F841
        parameters = ctx.parameters  # noqa: F841
        resolved_counts_raw = ctx.resolved_counts_raw  # noqa: F841
        # IID mode.
        if resolved_mode == "iid":
            probs_arr = np.asarray(branch_probs, dtype=float)
            if is_sobol:
                branch_sequence = [
                    str(rng.choice(branch_names, p=probs_arr))
                    for _ in range(n_total_int)
                ]
                branch_designs: dict[str, list[dict[str, Any]]] = {}
                branch_child_seeds: dict[str, int | None] = {}
                for bname in branch_names:
                    m_count = branch_sequence.count(bname)
                    if m_count <= 0:
                        branch_designs[bname] = []
                        branch_child_seeds[bname] = None
                        continue
                    child_seed = int(rng.integers(0, 2**63 - 1))
                    child_rng = np.random.default_rng(child_seed)
                    branch = branch_map[bname]
                    fixed = _branch_get(branch, "values", {}) or {}
                    if fixed is None:
                        fixed = {}
                    vals = _generate_sobol_design(
                        branch_parameters_map[bname],
                        dict(fixed),
                        m_count,
                        child_rng,
                        group_defs,
                        group_param_sets,
                        group_matrices,
                        set(all_group_params),
                    )
                    branch_designs[bname] = vals
                    branch_child_seeds[bname] = child_seed
                pointers = {b: 0 for b in branch_names}
                for branch_choice in branch_sequence:
                    branch = branch_map[branch_choice]
                    p_branch = float(_branch_get(branch, "probability"))  # noqa: F841
                    child_seed = cast(int, branch_child_seeds[branch_choice])
                    vals_list = branch_designs[branch_choice]
                    idx = pointers[branch_choice]
                    values = vals_list[idx]
                    pointers[branch_choice] += 1
                    scenario_id = self._make_id(values)
                    metadata = {
                        "effective_seed": effective_seed,
                        "child_seed": child_seed,
                        "child_seeds": [child_seed] if child_seed is not None else [],
                        "seed": child_seed,
                        "branch": branch_choice,
                        "branch_id": branch_choice,
                        "branch_name": branch_choice,
                        "scenario_branch": branch_choice,
                        "branch_allocation": resolved_mode,
                        "allocation": resolved_mode,
                        "sampler": sampler_name,
                        "strategy": strategy_name,
                        "provenance": dict(provenance),
                    }
                    yield Scenario(
                        values=values,
                        id=scenario_id,
                        metadata=metadata,
                        weight=1.0 / n,
                    )
            else:
                for i in range(n_total_int):
                    child_seed = int(rng.integers(0, 2**63 - 1))
                    child_rng = np.random.default_rng(child_seed)
                    branch_choice = str(rng.choice(branch_names, p=probs_arr))
                    branch = branch_map[branch_choice]
                    p_branch = float(_branch_get(branch, "probability"))  # noqa: F841
                    values = _sample_values(branch_choice, branch, child_rng)
                    scenario_id = self._make_id(values)
                    metadata = {
                        "effective_seed": effective_seed,
                        "child_seed": child_seed,
                        "child_seeds": [child_seed],
                        "seed": child_seed,
                        "branch": branch_choice,
                        "branch_id": branch_choice,
                        "branch_name": branch_choice,
                        "scenario_branch": branch_choice,
                        "branch_allocation": resolved_mode,
                        "allocation": resolved_mode,
                        "sampler": sampler_name,
                        "strategy": strategy_name,
                        "provenance": dict(provenance),
                    }
                    yield Scenario(
                        values=values,
                        id=scenario_id,
                        metadata=metadata,
                        weight=1.0 / n,
                    )

    def _emit_stratified(self, ctx):
        specification = ctx.specification  # noqa: F841
        n = ctx.n  # noqa: F841
        count = ctx.count  # noqa: F841
        num_samples = ctx.num_samples  # noqa: F841
        size = ctx.size  # noqa: F841
        seed = ctx.seed  # noqa: F841
        branch_allocation = ctx.branch_allocation  # noqa: F841
        branch_counts = ctx.branch_counts  # noqa: F841
        complete_mixture = ctx.complete_mixture  # noqa: F841
        spec = ctx.spec  # noqa: F841
        requested_seed = ctx.requested_seed  # noqa: F841
        is_sobol = ctx.is_sobol  # noqa: F841
        sampler_name = ctx.sampler_name  # noqa: F841
        strategy_name = ctx.strategy_name  # noqa: F841
        branches = ctx.branches  # noqa: F841
        has_scenarios = ctx.has_scenarios  # noqa: F841
        name = ctx.name  # noqa: F841
        raw_groups = ctx.raw_groups  # noqa: F841
        group_items = ctx.group_items  # noqa: F841
        group_members = ctx.group_members  # noqa: F841
        branch_items_list = ctx.branch_items_list  # noqa: F841
        branch_map = ctx.branch_map  # noqa: F841
        branch_probs = ctx.branch_probs  # noqa: F841
        options = ctx.options  # noqa: F841
        mode_candidates = ctx.mode_candidates  # noqa: F841
        resolved_mode = ctx.resolved_mode  # noqa: F841
        cand = ctx.cand  # noqa: F841
        count_candidates = ctx.count_candidates  # noqa: F841
        cm_candidates = ctx.cm_candidates  # noqa: F841
        resolved_complete = ctx.resolved_complete  # noqa: F841
        seed_sequence = ctx.seed_sequence  # noqa: F841
        effective_seed = ctx.effective_seed  # noqa: F841
        rng = ctx.rng  # noqa: F841
        hydroforge = ctx.hydroforge  # noqa: F841
        hf_version = ctx.hf_version  # noqa: F841
        library_versions = ctx.library_versions  # noqa: F841
        resolved_counts = ctx.resolved_counts  # noqa: F841
        n_total = ctx.n_total  # noqa: F841
        n_total_int = ctx.n_total_int  # noqa: F841
        branch_prov_list = ctx.branch_prov_list  # noqa: F841
        provenance = ctx.provenance  # noqa: F841
        _sample_values = ctx._sample_values  # noqa: F841
        all_group_params = ctx.all_group_params  # noqa: F841
        branch_names = ctx.branch_names  # noqa: F841
        branch_parameters_map = ctx.branch_parameters_map  # noqa: F841
        group_defs = ctx.group_defs  # noqa: F841
        group_matrices = ctx.group_matrices  # noqa: F841
        group_factors = ctx.group_factors  # noqa: F841
        group_param_sets = ctx.group_param_sets  # noqa: F841
        independent_params = ctx.independent_params  # noqa: F841
        parameters = ctx.parameters  # noqa: F841
        resolved_counts_raw = ctx.resolved_counts_raw  # noqa: F841
        # stratified
        if is_sobol:
            for bname in branch_names:
                cnt = resolved_counts.get(bname, 0) if resolved_counts else 0
                if cnt <= 0:
                    continue
                branch = branch_map[bname]
                p_branch = float(_branch_get(branch, "probability"))
                w = p_branch / cnt if cnt else 0.0
                child_seed = int(rng.integers(0, 2**63 - 1))
                child_rng = np.random.default_rng(child_seed)
                fixed = _branch_get(branch, "values", {}) or {}
                if fixed is None:
                    fixed = {}
                vals_list = _generate_sobol_design(
                    branch_parameters_map[bname],
                    dict(fixed),
                    cnt,
                    child_rng,
                    group_defs,
                    group_param_sets,
                    group_matrices,
                    set(all_group_params),
                )
                for values in vals_list:
                    scenario_id = self._make_id(values)
                    metadata = {
                        "effective_seed": effective_seed,
                        "child_seed": child_seed,
                        "child_seeds": [child_seed],
                        "seed": child_seed,
                        "branch": bname,
                        "branch_id": bname,
                        "branch_name": bname,
                        "scenario_branch": bname,
                        "branch_allocation": resolved_mode,
                        "allocation": resolved_mode,
                        "sampler": sampler_name,
                        "strategy": strategy_name,
                        "provenance": dict(provenance),
                    }
                    yield Scenario(
                        values=values,
                        id=scenario_id,
                        metadata=metadata,
                        weight=w,
                    )
        else:
            for bname in branch_names:
                cnt = resolved_counts.get(bname, 0) if resolved_counts else 0
                if cnt <= 0:
                    continue
                branch = branch_map[bname]
                p_branch = float(_branch_get(branch, "probability"))
                w = p_branch / cnt if cnt else 0.0
                for j in range(cnt):
                    child_seed = int(rng.integers(0, 2**63 - 1))
                    child_rng = np.random.default_rng(child_seed)
                    values = _sample_values(bname, branch, child_rng)
                    scenario_id = self._make_id(values)
                    metadata = {
                        "effective_seed": effective_seed,
                        "child_seed": child_seed,
                        "child_seeds": [child_seed],
                        "seed": child_seed,
                        "branch": bname,
                        "branch_id": bname,
                        "branch_name": bname,
                        "scenario_branch": bname,
                        "branch_allocation": resolved_mode,
                        "allocation": resolved_mode,
                        "sampler": sampler_name,
                        "strategy": strategy_name,
                        "provenance": dict(provenance),
                    }
                    yield Scenario(
                        values=values,
                        id=scenario_id,
                        metadata=metadata,
                        weight=w,
                    )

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
        branch_allocation: Any = None,
        branch_counts: Any = None,
        complete_mixture: Any = None,
    ) -> Generator[Scenario, None, None]:
        """Validate and generate scenarios.

        The method returns a lazy generator.
        Validation is performed when iteration begins before the first scenario is yielded.
        It does not return a materialized list.
        The spec's public example wraps ``plan.generate(...)`` in ``list(...)``::

            scenarios = list(plan.generate(specification, n=128))

        Canonical branch API (issue #74 review):

        - ``branch_allocation``: ``"iid"`` or ``"stratified"``.
        - ``branch_counts``: per-branch counts for stratified allocation.
        - ``complete_mixture``: require positive-probability branches to have
          positive allocation (default ``True``).

        Unknown keyword arguments are rejected.
        """
        ctx = self._build_context(
            specification,
            n,
            count,
            num_samples,
            size,
            seed,
            branch_allocation,
            branch_counts,
            complete_mixture,
        )
        # Unpack for the delegation conditions below.
        has_scenarios = ctx.has_scenarios  # noqa: F841
        resolved_mode = ctx.resolved_mode  # noqa: F841

        # Delegate scenario emission to focused helpers.
        if not has_scenarios:
            yield from self._emit_without_scenarios(ctx)
            return

        if resolved_mode == "iid":
            yield from self._emit_iid(ctx)
        else:
            yield from self._emit_stratified(ctx)
        # no further yields


# Alias for downstream naming convenience.
MonteCarloSamplingPlan = SamplingPlan


__all__ = ["SamplingPlan", "MonteCarloSamplingPlan"]


def _branch_items(spec: Any) -> list[tuple[str, Any]]:
    raw = getattr(spec, "scenarios", None)
    if raw is None:
        return []
    items: list[tuple[str, Any]] = []
    if isinstance(raw, Mapping):
        for key, branch in raw.items():
            items.append((str(key), branch))
    elif isinstance(raw, (list, tuple)):
        for index, branch in enumerate(raw):
            name = None
            if isinstance(branch, Mapping):
                name = branch.get("name")
            else:
                name = getattr(branch, "name", None)
            if not name:
                name = str(index)
            items.append((str(name), branch))
    else:
        raise ValueError("scenarios must be a list or mapping")
    return items


def _branch_get(branch: Any, key: str, default: Any = None) -> Any:
    if isinstance(branch, Mapping):
        return branch.get(key, default)
    try:
        return getattr(branch, key, default)
    except Exception:
        return default


def _normalize_branch_allocation(value: Any) -> str:
    text = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if text in {"iid", "i_i_d", "mc", "monte_carlo", "random", "mixture"}:
        return "iid"
    if text in {
        "stratified",
        "branch_stratified",
        "branchstratified",
        "stratified_branch",
        "explicit",
        "counts",
        "allocated",
    }:
        return "stratified"
    raise ValueError(f"unknown branch allocation mode {value!r}")


def _generate_sobol_design(
    parameters: Mapping[str, Any],
    fixed_values: Mapping[str, Any],
    m: int,
    rng_local: np.random.Generator,
    group_defs: Mapping[str, Any],
    group_param_sets: Mapping[str, list[str]],
    group_matrices: Mapping[str, np.ndarray],
    all_group_params: set[str],
) -> list[dict[str, Any]]:
    """Generate ``m`` Sobol-based scenarios for one branch/plan."""

    params = dict(parameters)
    fixed = dict(fixed_values or {})

    independent_params = [name for name in params if name not in all_group_params]

    # Only stochastic, non-fixed independent parameters consume Sobol dimensions.
    # Fixed-by-branch and non-stochastic parameters are assigned directly below.
    independent_dim_params = [
        pname
        for pname in sorted(independent_params)
        if pname not in fixed and _is_stochastic(params[pname])
    ]

    # Ordered dimension list: group params (sorted groups) then independent params.
    dim_names: list[tuple[str, str | None, str]] = []
    for group_name in sorted(group_defs):
        for pname in group_param_sets[group_name]:
            dim_names.append(("group", str(group_name), pname))
    for pname in independent_dim_params:
        dim_names.append(("indep", None, pname))

    d = len(dim_names)

    if m <= 0:
        return []

    if d > 0 and (m & (m - 1)) != 0:
        warnings.warn(
            "The balance properties of Sobol' points require n to be a "
            "power of 2; returning the requested count without rounding",
            UserWarning,
            stacklevel=2,
        )

    unit = np.empty((m, d), dtype=float)
    if d > 0:
        sobol = scipy_qmc.Sobol(d=d, scramble=True, seed=rng_local)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            unit = np.asarray(sobol.random(m), dtype=float)

    # Shared eigendecomposition factor for each group.
    group_factors: dict[str, np.ndarray] = {}
    for group_name in group_defs:
        matrix = np.asarray(group_matrices[group_name], dtype=float)
        group_factors[str(group_name)] = latent_correlation_factor(matrix)

    # Precompute dimension indices outside the per-point loop.
    group_param_indices: dict[str, list[int]] = {}
    for group_name in group_defs:
        group_param_indices[str(group_name)] = [
            dim_names.index(("group", str(group_name), pname))
            for pname in group_param_sets[group_name]
        ]
    independent_param_index: dict[str, int] = {
        pname: dim_names.index(("indep", None, pname))
        for pname in independent_dim_params
    }

    tiny = float(np.finfo(float).tiny)
    one_minus_eps = 1.0 - float(np.finfo(float).eps)

    def _clip_unit(u: float) -> float:
        return float(min(max(u, tiny), one_minus_eps))

    def _normalize_sampled(sampled: Any) -> Any:
        if isinstance(sampled, np.generic):
            return sampled.item()
        if isinstance(sampled, np.ndarray) and sampled.ndim == 0:
            return sampled.item()
        return sampled

    design_rows: list[dict[str, Any]] = []
    for i in range(m):
        values: dict[str, Any] = dict(fixed)
        # Group transforms.
        for group_name in sorted(group_defs):
            param_names = list(group_param_sets[group_name])
            idxs = group_param_indices[str(group_name)]
            if idxs:
                u_group = unit[i, idxs].astype(float)
            else:
                u_group = np.asarray([], dtype=float)
            if len(param_names) > 0:
                wnorm = norm.ppf(np.clip(u_group, tiny, one_minus_eps))
                z = group_factors[str(group_name)] @ np.atleast_1d(wnorm).astype(float)
                u_new = norm.cdf(z)
            else:
                u_new = np.asarray([], dtype=float)
            for k, pname in enumerate(param_names):
                if pname in values:
                    continue
                param = params[pname]
                u = _clip_unit(float(u_new[k]) if np.ndim(u_new) else float(u_new))
                sampled = param.sample_from_unit(u)
                values[pname] = _normalize_sampled(sampled)
        # Independent params.
        for pname in sorted(independent_params):
            if pname in values:
                continue
            param = params[pname]
            if not _is_stochastic(param):
                # Non-stochastic: assign fixed/nominal value directly.
                sampled = param.sample_from_unit(0.5)
                values[pname] = _normalize_sampled(sampled)
                continue
            if pname not in independent_dim_params:
                # Stochastic but fixed-by-branch: value already in fixed.
                continue
            idx = independent_param_index[pname]
            if d > 0:
                u = _clip_unit(float(unit[i, idx]))
            else:
                u = 0.5
            sampled = param.sample_from_unit(u)
            values[pname] = _normalize_sampled(sampled)

        for pname in params:
            if pname not in values:
                raise ValueError(f"parameter {pname!r} was not sampled")
        design_rows.append(values)

    return design_rows
