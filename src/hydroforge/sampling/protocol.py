"""Stable public protocol for static, user-written sampling designs."""

from __future__ import annotations

import inspect
import math
import operator
from dataclasses import dataclass
from typing import (
    Any,
    Iterable,
    Mapping,
    Protocol,
    runtime_checkable,
)

from .strategies import Scenario

__all__ = [
    "StaticSamplingDesign",
    "StaticSamplingPlan",
    "consume_static_design",
    "iter_static_design",
    "validate_scenario",
    "validate_static_design_output",
    "is_static_sampling_design",
]


@runtime_checkable
class StaticSamplingDesign(Protocol):
    def generate(
        self,
        n: int,
        *,
        specification: Any = None,
        parameters: Any = None,
    ) -> Iterable[Scenario]:
        """Yield ``n`` complete :class:`Scenario` values."""


def is_static_sampling_design(obj: Any) -> bool:
    return isinstance(obj, StaticSamplingDesign)


_REPRO_KEYS = ("effective_seed", "seed", "provenance", "sampler", "strategy")


def _expected_names(expected_parameters: Any) -> set[str] | None:
    if expected_parameters is None:
        return None
    if isinstance(expected_parameters, str):
        return {expected_parameters}
    if isinstance(expected_parameters, Mapping):
        return set(expected_parameters.keys())
    if isinstance(expected_parameters, (list, tuple, set, frozenset)):
        names: set[str] = set()
        for item in expected_parameters:
            if isinstance(item, str):
                names.add(item)
            elif hasattr(item, "name"):
                names.add(str(getattr(item, "name")))
            elif isinstance(item, Mapping):
                if "name" in item:
                    names.add(str(item["name"]))
                else:
                    names.update(str(k) for k in item.keys())
            else:
                names.add(str(item))
        return names
    if hasattr(expected_parameters, "name"):
        return {str(getattr(expected_parameters, "name"))}
    return None


def _extract_expected_from_specification(specification: Any) -> set[str] | None:
    if specification is None:
        return None
    if isinstance(specification, Mapping):
        params = specification.get("parameters")
        if isinstance(params, Mapping):
            return set(params.keys())
        if isinstance(params, (list, tuple, set)):
            return _expected_names(params)
    val = getattr(specification, "parameters", None)
    if isinstance(val, Mapping):
        return set(val.keys())
    if isinstance(val, (list, tuple, set)):
        return _expected_names(val)
    try:
        params = (
            list(specification.parameters)
            if hasattr(specification, "parameters")
            else None
        )
    except Exception:
        params = None
    if isinstance(params, (list, tuple, set)):
        names = _expected_names(params)
        if names:
            return names
    return None


def validate_scenario(
    scenario, *, expected_parameters=None, expected_parameter_names=None
):
    if not isinstance(scenario, Scenario):
        raise TypeError(
            f"static design must yield Scenario instances, got {type(scenario)!r}"
        )
    if not isinstance(scenario.values, Mapping):
        raise TypeError("Scenario.values must be a mapping")
    expected = None
    if expected_parameter_names is not None:
        expected = _expected_names(expected_parameter_names)
    if expected is None and expected_parameters is not None:
        expected = _expected_names(expected_parameters)
    if expected is not None:
        missing = expected - set(scenario.values.keys())
        if missing:
            raise ValueError(
                "Scenario is missing parameter values: " + ", ".join(sorted(missing))
            )
        # Extra values are permitted to keep custom designs flexible.
    weight = scenario.weight
    try:
        weight_f = float(weight)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid design weight: {weight!r}") from exc
    if not math.isfinite(weight_f):
        raise ValueError(f"design weight must be finite, got {weight!r}")
    if weight_f < 0:
        raise ValueError(f"design weight must be non-negative, got {weight_f}")
    metadata = scenario.metadata
    if metadata is None or not isinstance(metadata, Mapping):
        raise ValueError(
            "Scenario metadata must be a mapping with reproducibility information"
        )
    if not any(key in metadata for key in _REPRO_KEYS):
        raise ValueError(
            "Scenario metadata must contain reproducibility information (one of: "
            + ", ".join(_REPRO_KEYS)
            + ")"
        )
    if "provenance" in metadata and not isinstance(metadata["provenance"], Mapping):
        raise ValueError("Scenario provenance must be a mapping")
    return scenario


def validate_static_design_output(
    scenarios, *, expected_parameters=None, expected_parameter_names=None, n=None
):
    expected = None
    if expected_parameter_names is not None:
        expected = _expected_names(expected_parameter_names)
    if expected is None:
        expected = _expected_names(expected_parameters)
    collected = []
    for sc in scenarios:
        validate_scenario(sc, expected_parameter_names=expected)
        collected.append(sc)
    if n is not None and len(collected) != int(n):
        raise ValueError(
            f"static design yielded {len(collected)} scenarios, expected {int(n)}"
        )
    return collected


_N_NAMES = {
    "n",
    "count",
    "num",
    "num_samples",
    "size",
    "samples",
    "nsamples",
    "n_samples",
}
_SPEC_NAMES = {
    "specification",
    "spec",
    "uncertainty_specification",
    "uncertainty_spec",
    "doc",
}
_PARAM_NAMES = {
    "parameters",
    "params",
    "parameter_names",
    "names",
    "variables",
    "inputs",
    "expected_parameters",
}


def _is_count_value(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    try:
        operator.index(value)
    except (TypeError, ValueError):
        return False
    return True


def _invoke_generate(design, n, *, specification=None, parameters=None):
    if hasattr(design, "generate") and callable(getattr(design, "generate")):
        gen = design.generate
    elif callable(design):
        gen = design
    else:
        raise TypeError("static design must be callable or implement generate()")
    try:
        sig = inspect.signature(gen)
    except (TypeError, ValueError):
        sig = None
    if sig is None:
        return gen(n)

    params = list(sig.parameters.values())
    has_recognized_count = any(
        p.name.lower() in _N_NAMES
        and p.kind
        in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        )
        for p in params
    )
    has_var_positional = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)

    # When no recognized count parameter exists, use a single safe positional
    # fallback for signatures that can accept ``n`` positionally. Otherwise
    # reject the ambiguous signature with an actionable error.
    if not has_recognized_count:
        positional_params = [
            p
            for p in params
            if p.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
        required_positional = sum(
            1 for p in positional_params if p.default is inspect.Parameter.empty
        )
        if has_var_positional or (positional_params and required_positional <= 1):
            return gen(n)
        raise ValueError(
            "static design generate() must accept a sample count (a parameter "
            "named one of: "
            + ", ".join(sorted(_N_NAMES))
            + ") or a single positional/*args parameter"
        )

    positional_args: list[Any] = []
    keyword_args: dict[str, Any] = {}
    for p in params:
        kind = p.kind
        if kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        low = p.name.lower()
        has_default = p.default is not inspect.Parameter.empty
        if low in _N_NAMES:
            value = n
            recognized = True
        elif low in _SPEC_NAMES:
            value = specification
            recognized = True
        elif low in _PARAM_NAMES:
            value = parameters
            recognized = True
        else:
            recognized = False
            value = None

        if not recognized:
            if has_default:
                if kind == inspect.Parameter.POSITIONAL_ONLY:
                    positional_args.append(p.default)
                # Preserve defaults for keyword-capable parameters by omitting them.
                continue
            raise ValueError(
                "static design generate() has unsupported parameter "
                f"{p.name!r} without a default; use a recognized count, "
                "specification, or parameters name"
            )

        # Preserve defaults when an optional recognized value is not supplied.
        if low in _SPEC_NAMES and specification is None and has_default:
            if kind == inspect.Parameter.POSITIONAL_ONLY:
                positional_args.append(p.default)
            continue
        if low in _PARAM_NAMES and parameters is None and has_default:
            if kind == inspect.Parameter.POSITIONAL_ONLY:
                positional_args.append(p.default)
            continue

        if kind == inspect.Parameter.POSITIONAL_ONLY:
            positional_args.append(value)
        else:
            keyword_args[p.name] = value

    return gen(*positional_args, **keyword_args)


@dataclass
class StaticSamplingPlan:
    design: Any
    parameters: Any = None
    expected_parameters: Any = None
    specification: Any = None
    id_generator: Any = None
    options: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None

    def __post_init__(self):
        if (
            not is_static_sampling_design(self.design)
            and not callable(self.design)
            and not hasattr(self.design, "generate")
        ):
            raise TypeError("design must implement the static sampling design protocol")
        if self.options is None:
            self.options = {}
        if self.id_generator is None:
            self.id_generator = None

    def generate(
        self,
        specification=None,
        n=None,
        *,
        count=None,
        num_samples=None,
        size=None,
        parameters=None,
        expected_parameters=None,
        expected_parameter_names=None,
    ):
        if specification is None:
            specification = self.specification
        if n is None:
            n = (
                count
                if count is not None
                else num_samples if num_samples is not None else size
            )
        if n is None:
            raise ValueError("number of samples 'n' must be provided")
        n = int(n)
        if n <= 0:
            raise ValueError(f"Number of samples must be positive, got {n}")
        expected = expected_parameters
        if expected is None:
            expected = expected_parameter_names
        if expected is None:
            expected = parameters
        if expected is None:
            expected = self.expected_parameters
        if expected is None:
            expected = self.parameters
        if expected is None and specification is not None:
            expected = specification
        expected_names = _expected_names(expected)
        if expected_names is None and specification is not None:
            expected_names = _extract_expected_from_specification(specification)
        params_for_design = None
        if isinstance(parameters, (list, tuple, set)):
            params_for_design = parameters
        elif self.parameters is not None:
            params_for_design = self.parameters
        raw = _invoke_generate(
            self.design, n, specification=specification, parameters=params_for_design
        )
        collected = 0
        for sc in raw:
            validate_scenario(sc, expected_parameter_names=expected_names)
            collected += 1
            if collected > n:
                raise ValueError(f"static design yielded more than {n} scenarios")
            yield sc
        if collected != n:
            raise ValueError(
                f"static design yielded {collected} scenarios, expected {n}"
            )

    def __call__(self, *args, **kwargs):
        return self.generate(*args, **kwargs)


def _resolve_static_call(args, kwargs):
    args = list(args)
    kwargs = dict(kwargs)
    n = kwargs.pop("n", None)
    if n is None:
        n = kwargs.pop("count", None)
    if n is None:
        n = kwargs.pop("num_samples", None)
    if n is None:
        n = kwargs.pop("size", None)
    if n is None and args:
        for i, val in enumerate(list(args)):
            if _is_count_value(val):
                n = val
                args = args[:i] + args[i + 1 :]
                break
    if n is None and args:
        first = args[0]
        if not _is_count_value(first):
            kwargs.setdefault("specification", first)
            args = args[1:]
    if n is None:
        raise ValueError("number of samples 'n' must be provided")
    specification = kwargs.pop("specification", None)
    if specification is None and args:
        for i, val in enumerate(list(args)):
            if not _is_count_value(val):
                specification = val
                args = args[:i] + args[i + 1 :]
                break
        if specification is None and args:
            specification = args[0]
            args = args[1:]
    parameters = kwargs.pop("parameters", None)
    if parameters is None:
        parameters = kwargs.pop("params", None)
    expected_parameters = kwargs.pop("expected_parameters", None)
    if expected_parameters is None:
        expected_parameters = kwargs.pop("expected_parameter_names", None)
    options = kwargs.pop("options", {}) or {}
    return int(n), specification, parameters, expected_parameters, options


def consume_static_design(design, *args, **kwargs):
    n, specification, parameters, expected_parameters, options = _resolve_static_call(
        args, kwargs
    )
    plan = StaticSamplingPlan(
        design=design,
        parameters=parameters,
        expected_parameters=expected_parameters,
        specification=specification,
        options=options,
    )
    return list(
        plan.generate(
            specification=specification,
            n=n,
            parameters=parameters,
            expected_parameters=expected_parameters,
        )
    )


def iter_static_design(design, *args, **kwargs):
    n, specification, parameters, expected_parameters, options = _resolve_static_call(
        args, kwargs
    )
    plan = StaticSamplingPlan(
        design=design,
        parameters=parameters,
        expected_parameters=expected_parameters,
        specification=specification,
        options=options,
    )
    return plan.generate(
        specification=specification,
        n=n,
        parameters=parameters,
        expected_parameters=expected_parameters,
    )
