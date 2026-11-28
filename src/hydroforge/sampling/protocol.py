"""Stable public protocol for static, user-written sampling designs."""

from __future__ import annotations

import inspect
import math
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
    "StaticSamplingDesignProtocol",
    "StaticSampler",
    "StaticSamplerProtocol",
    "SamplingDesign",
    "SamplingDesignProtocol",
    "CustomSamplingDesign",
    "CustomSampler",
    "StaticDesign",
    "StaticSamplingPlan",
    "CustomSamplingPlan",
    "StaticDesignPlan",
    "CustomDesignPlan",
    "consume_static_design",
    "consume_sampling_design",
    "run_static_design",
    "run_sampling_design",
    "execute_static_design",
    "execute_sampling_design",
    "collect_static_design",
    "collect_sampling_design",
    "materialize_static_design",
    "materialize_sampling_design",
    "sample_from_design",
    "generate_from_design",
    "iter_static_design",
    "iter_sampling_design",
    "validate_scenario",
    "validate_static_design_output",
    "validate_sampling_design_output",
    "is_static_sampling_design",
]


@runtime_checkable
class StaticSamplingDesign(Protocol):
    def generate(self, *args: Any, **kwargs: Any) -> Iterable[Scenario]:
        """Yield n complete Scenario values."""


StaticSamplingDesignProtocol = StaticSamplingDesign
StaticSampler = StaticSamplingDesign
StaticSamplerProtocol = StaticSamplingDesign
SamplingDesign = StaticSamplingDesign
SamplingDesignProtocol = StaticSamplingDesign
CustomSamplingDesign = StaticSamplingDesign
CustomSampler = StaticSamplingDesign
StaticDesign = StaticSamplingDesign
StaticSamplingProtocol = StaticSamplingDesign
CustomSamplingProtocol = StaticSamplingDesign
SamplingProtocol = StaticSamplingDesign
StaticDesignProtocol = StaticSamplingDesign
CustomDesignProtocol = StaticSamplingDesign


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


validate_sampling_design_output = validate_static_design_output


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
    if sig is not None:
        param_names = [
            p.name
            for p in sig.parameters.values()
            if p.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            )
        ]
        n_param = next((nm for nm in param_names if nm.lower() in _N_NAMES), None)
        spec_param = next((nm for nm in param_names if nm.lower() in _SPEC_NAMES), None)
        param_param = next(
            (nm for nm in param_names if nm.lower() in _PARAM_NAMES), None
        )
        kwargs = {}
        if n_param is not None:
            kwargs[n_param] = n
        if specification is not None and spec_param is not None:
            kwargs[spec_param] = specification
        if parameters is not None and param_param is not None:
            kwargs[param_param] = parameters
        if n_param is not None:
            try:
                return gen(**kwargs)
            except TypeError:
                pass
        positional_params = [
            p
            for p in sig.parameters.values()
            if p.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
        if positional_params:
            args_list = []
            for p in positional_params:
                low = p.name.lower()
                if low in _N_NAMES:
                    args_list.append(n)
                elif low in _SPEC_NAMES:
                    args_list.append(specification)
                elif low in _PARAM_NAMES:
                    args_list.append(parameters)
                else:
                    args_list.append(None)
            try:
                return gen(*args_list)
            except TypeError:
                pass
    for attempt in (
        lambda: gen(n),
        lambda: gen(n=n),
        lambda: gen(count=n),
        lambda: gen(num_samples=n),
        lambda: gen(size=n),
    ):
        try:
            return attempt()
        except TypeError:
            continue
    if specification is not None:
        for attempt in (
            lambda: gen(specification, n),
            lambda: gen(specification=specification, n=n),
        ):
            try:
                return attempt()
            except TypeError:
                continue
    if parameters is not None:
        for attempt in (
            lambda: gen(parameters, n),
            lambda: gen(parameters=parameters, n=n),
        ):
            try:
                return attempt()
            except TypeError:
                continue
    return gen(n)


@dataclass
class StaticSamplingPlan:
    design: Any
    parameters: Any = None
    expected_parameters: Any = None
    specification: Any = None
    seed: int | None = None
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
        if self.seed is not None and (
            isinstance(self.seed, bool) or not isinstance(self.seed, int)
        ):
            try:
                self.seed = int(self.seed)
            except Exception as exc:
                raise TypeError("seed must be an integer or None") from exc
        if self.seed is not None and self.seed < 0:
            raise ValueError("seed must be non-negative")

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
        seed=None,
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


CustomSamplingPlan = StaticSamplingPlan
StaticDesignPlan = StaticSamplingPlan
CustomDesignPlan = StaticSamplingPlan


def consume_static_design(design, *args, **kwargs):
    n = kwargs.pop("n", None)
    if n is None:
        n = kwargs.pop("count", None)
    if n is None:
        n = kwargs.pop("num_samples", None)
    if n is None:
        n = kwargs.pop("size", None)
    if n is None and args:
        for i, val in enumerate(list(args)):
            if isinstance(val, int) and not isinstance(val, bool):
                n = val
                args = args[:i] + args[i + 1 :]
                break
    if n is None and args:
        first = args[0]
        if not (isinstance(first, int) and not isinstance(first, bool)):
            kwargs.setdefault("specification", first)
            args = args[1:]
    if n is None:
        raise ValueError("number of samples 'n' must be provided")
    specification = kwargs.pop("specification", None)
    if specification is None and args:
        for i, val in enumerate(list(args)):
            if not (isinstance(val, int) and not isinstance(val, bool)):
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
    seed = kwargs.pop("seed", None)
    plan = StaticSamplingPlan(
        design=design,
        parameters=parameters,
        expected_parameters=expected_parameters,
        specification=specification,
        seed=seed,
        options=kwargs.pop("options", {}) or {},
    )
    return list(
        plan.generate(
            specification=specification,
            n=int(n),
            parameters=parameters,
            expected_parameters=expected_parameters,
            seed=seed,
        )
    )


consume_sampling_design = consume_static_design
run_static_design = consume_static_design
run_sampling_design = consume_static_design
execute_static_design = consume_static_design
execute_sampling_design = consume_static_design
collect_static_design = consume_static_design
collect_sampling_design = consume_static_design
materialize_static_design = consume_static_design
materialize_sampling_design = consume_static_design
sample_from_design = consume_static_design
generate_from_design = consume_static_design
consume_design = consume_static_design
run_design = consume_static_design
execute_design = consume_static_design
collect_design = consume_static_design
materialize_design = consume_static_design
validate_design = validate_static_design_output
validate_custom_design = validate_static_design_output


def iter_static_design(design, *args, **kwargs):
    n = kwargs.get(
        "n", kwargs.get("count", kwargs.get("num_samples", kwargs.get("size")))
    )
    if (
        n is None
        and args
        and isinstance(args[0], int)
        and not isinstance(args[0], bool)
    ):
        n = args[0]
    spec = kwargs.get("specification")
    params = kwargs.get("parameters", kwargs.get("params"))
    expected = kwargs.get("expected_parameters", kwargs.get("expected_parameter_names"))
    seed = kwargs.get("seed")
    plan = StaticSamplingPlan(
        design=design,
        parameters=params,
        expected_parameters=expected,
        specification=spec,
        seed=seed,
        options=kwargs.get("options", {}) or {},
    )
    return plan.generate(
        specification=spec,
        n=int(n),
        parameters=params,
        expected_parameters=expected,
        seed=seed,
    )


iter_sampling_design = iter_static_design

DesignConsumer = StaticSamplingPlan
StaticDesignConsumer = StaticSamplingPlan
SamplingDesignConsumer = StaticSamplingPlan
StaticDesignRunner = StaticSamplingPlan
StaticDesignValidator = StaticSamplingPlan
SamplingDesignRunner = StaticSamplingPlan
SamplingDesignValidator = StaticSamplingPlan
DesignRunner = StaticSamplingPlan
DesignValidator = StaticSamplingPlan
