"""Pydantic models for the uncertainty specification document.

The models are deliberately declarative: a specification stores sensor type
names and parameter values, not live sensor instances, and parameter,
uncertainty, and distribution definitions, not live runtime objects. Use
:meth:`SensorDefinition.create_sensor` and :meth:`ParameterDefinition.create_parameter`
to construct live objects from definitions.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Union

import numpy as np
import pydantic
from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from hydroforge.measurements import CompositeSensor, Sensor
from hydroforge.uncertainty.distributions import Distribution
from hydroforge.uncertainty.parameters import (
    Parameter,
    ParameterType,
    parameter_type_from_domain,
)
from hydroforge.uncertainty.uncertainties import (
    BiasUncertainty,
    NoUncertainty,
    Uncertainty,
)

from .exceptions import (
    SpecificationError,
    SpecificationIssue,
    SpecificationValidationError,
)
from .registry import (
    canonical_distribution_type_name,
    canonical_sensor_type_name,
    canonical_uncertainty_type_name,
    distribution_type_names,
    lookup_distribution_type,
    lookup_sensor_type,
    lookup_uncertainty_type,
    resolve_sensor_type,
    sensor_type_names,
    uncertainty_type_names,
)

SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0", "2.0", "3.0"})

# Constructor fields that hold internal state rather than user configuration.
_NON_SPEC_PARAMETER_FIELDS: frozenset[str] = frozenset({"_rng", "current_offset"})

# Keys permitted inside a sensor definition (also used for nested composite
# entries, which are validated by this layer rather than by Pydantic).
_SENSOR_DEFINITION_KEYS: frozenset[str] = frozenset({"type", "parameters"})

# Keys permitted inside a nested uncertainty/distribution definition.
_NESTED_DEFINITION_KEYS: frozenset[str] = frozenset({"type", "parameters"})

# Keys permitted inside a parameter definition.
_PARAMETER_DEFINITION_KEYS: frozenset[str] = frozenset(
    {"nominal_value", "uncertainty", "type", "infer_type_from_data", "metadata"}
)

# Document name replacing a live ``numpy.random.Generator`` constructor field
# (ADR-0002 decision 5); the adapter builds the generator at construction.
_GENERATOR_SEED_FIELD = "seed"

_PARAMETER_TYPE_NAMES: frozenset[str] = frozenset(
    member.name for member in ParameterType
)

# Keys permitted at the top level of a specification document. ``measurements``
# is a legacy input alias for ``sensors`` (see ADR-0001); ``parameters`` holds
# Stage 2 parameter definitions (see ADR-0002); ``model`` remains a reserved,
# verbatim pass-through section interpreted by scenario generation, not here.
_SPECIFICATION_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "sensors",
        "measurements",
        "model",
        "parameters",
        "dependence",
        "scenarios",
    }
)


@dataclass(frozen=True)
class _ParameterField:
    """A sensor constructor field that may appear in a specification."""

    name: str
    annotation: Any
    required: bool


def _join(path: str, key: str) -> str:
    """Append ``key`` to a dotted ``path``."""
    return f"{path}.{key}" if path else key


def _describe(annotation: Any) -> str:
    """Return a short human-readable description of an accepted value."""
    if annotation is float:
        return "a number"
    if annotation is int:
        return "an integer"
    if annotation is str:
        return "a string"
    if annotation is bool:
        return "a boolean"
    origin = typing.get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = typing.get_args(annotation)
        parts = [_describe(arg) for arg in args if arg is not type(None)]
        if type(None) in args:
            parts.append("null")
        return " or ".join(parts)
    if origin in (tuple, list):
        return "a list"
    return "a valid value"


def _annotation_allows(value: Any, annotation: Any) -> bool:
    """Return whether ``value`` is acceptable for a field annotated ``annotation``.

    This is a deliberately narrow check for the free-form ``parameters``
    mapping, whose keys are matched against arbitrary sensor constructor
    types; Pydantic cannot validate that shape because the schema depends on
    the registry type resolved at validation time (see ADR-0001).
    """
    if annotation is None or annotation is Any:
        return True
    if annotation is type(None):
        return value is None
    origin = typing.get_origin(annotation)
    if origin in (Union, types.UnionType):
        return any(
            _annotation_allows(value, arg) for arg in typing.get_args(annotation)
        )
    if annotation is float:
        return isinstance(
            value, (int, float, np.integer, np.floating)
        ) and not isinstance(value, (bool, np.bool_))
    if annotation is int:
        return isinstance(value, (int, np.integer)) and not isinstance(
            value, (bool, np.bool_)
        )
    if annotation is str:
        return isinstance(value, str)
    if annotation is bool:
        return isinstance(value, bool)
    if origin is tuple:
        # documents carry JSON arrays where Python tuples are accepted
        # (ADR-0002 decision 4); fixed-length tuples also fix the length
        if not isinstance(value, (list, tuple)):
            return False
        args = typing.get_args(annotation)
        if len(args) == 2 and args[1] is Ellipsis:
            return all(_annotation_allows(item, args[0]) for item in value)
        return len(value) == len(args) and all(
            _annotation_allows(item, arg) for item, arg in zip(value, args)
        )
    if origin is list:
        if not isinstance(value, list):
            return False
        args = typing.get_args(annotation)
        return (
            all(_annotation_allows(item, args[0]) for item in value) if args else True
        )
    return True


def _sensor_parameter_fields(cls: type[Sensor]) -> dict[str, _ParameterField]:
    """Return the specification-visible constructor fields of a sensor class."""
    if not dataclasses.is_dataclass(cls):
        return {}
    try:
        hints = typing.get_type_hints(cls)
    except Exception:  # pragma: no cover - defensive for unusual annotations
        hints = {}
    fields: dict[str, _ParameterField] = {}
    for field in dataclasses.fields(cls):
        if (
            not field.init
            or field.name.startswith("_")
            or field.name in _NON_SPEC_PARAMETER_FIELDS
        ):
            continue
        required = (
            field.default is dataclasses.MISSING
            and field.default_factory is dataclasses.MISSING
        )
        fields[field.name] = _ParameterField(
            name=field.name,
            annotation=hints.get(field.name, field.type),
            required=required,
        )
    return fields


_PARAMETER_REFERENCE_KEY = "$parameter"


def _is_parameter_reference(value: Any) -> bool:
    """Return whether ``value`` is a ``{$parameter: name}`` reference."""
    return (
        isinstance(value, dict)
        and len(value) == 1
        and _PARAMETER_REFERENCE_KEY in value
    )


def _contains_parameter_reference(value: Any) -> bool:
    """Return whether ``value`` contains an unresolved ``$parameter`` reference."""
    if _is_parameter_reference(value):
        return True
    if isinstance(value, dict):
        return any(_contains_parameter_reference(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_parameter_reference(item) for item in value)
    return False


def _validate_parameter_references_in_value(
    value: Any,
    path: str,
    parameter_names: frozenset[str] | set[str],
    issues: list[SpecificationIssue],
) -> None:
    """Recursively validate ``$parameter`` references in a sensor parameter value."""
    if _is_parameter_reference(value):
        issues.extend(_validate_parameter_reference(value, path, parameter_names))
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_parameter_references_in_value(
                item, _join(path, str(key)), parameter_names, issues
            )
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _validate_parameter_references_in_value(
                item, _join(path, str(index)), parameter_names, issues
            )


def _validate_parameter_reference(
    value: dict[str, Any], path: str, parameter_names: frozenset[str] | set[str]
) -> list[SpecificationIssue]:
    """Validate a ``{$parameter: name}`` reference against known parameters."""
    issues: list[SpecificationIssue] = []
    name = value[_PARAMETER_REFERENCE_KEY]
    if not isinstance(name, str):
        issues.append(
            SpecificationIssue(
                path=path,
                message="expected a string parameter name in $parameter reference",
            )
        )
        return issues
    if parameter_names and name not in parameter_names:
        issues.append(
            SpecificationIssue(
                path=path,
                message=(
                    f"unknown parameter reference {name!r}; "
                    f"defined parameters: {sorted(parameter_names)}"
                ),
            )
        )
    return issues


def _validate_parameters(
    cls: type[Sensor],
    parameters: dict[str, Any],
    path: str,
    parameter_names: frozenset[str] | set[str] = frozenset(),
) -> list[SpecificationIssue]:
    """Validate a ``parameters`` mapping against a sensor class."""
    issues: list[SpecificationIssue] = []

    if cls is CompositeSensor:
        allowed = {"sensors"}
        for key in parameters:
            if key not in allowed:
                issues.append(
                    SpecificationIssue(
                        path=_join(path, key),
                        message=f"unknown parameter; allowed: {sorted(allowed)}",
                    )
                )
        if "sensors" not in parameters:
            issues.append(
                SpecificationIssue(
                    path=_join(path, "sensors"),
                    message="missing required parameter 'sensors'",
                )
            )
        else:
            nested = parameters["sensors"]
            if not isinstance(nested, list):
                issues.append(
                    SpecificationIssue(
                        path=_join(path, "sensors"),
                        message="expected a list of sensor definitions",
                    )
                )
            else:
                for index, item in enumerate(nested):
                    issues.extend(
                        _validate_sensor_mapping(
                            item,
                            _join(_join(path, "sensors"), str(index)),
                            parameter_names,
                        )
                    )
        return issues

    fields = _sensor_parameter_fields(cls)
    for key in parameters:
        if key not in fields:
            issues.append(
                SpecificationIssue(
                    path=_join(path, key),
                    message=f"unknown parameter; allowed: {sorted(fields)}",
                )
            )
    for name, parameter_field in fields.items():
        if parameter_field.required and name not in parameters:
            issues.append(
                SpecificationIssue(
                    path=_join(path, name), message="missing required parameter"
                )
            )
        elif name in parameters:
            value = parameters[name]
            if _contains_parameter_reference(value):
                _validate_parameter_references_in_value(
                    value, _join(path, name), parameter_names, issues
                )
            elif not _annotation_allows(value, parameter_field.annotation):
                issues.append(
                    SpecificationIssue(
                        path=_join(path, name),
                        message=(
                            f"expected {_describe(parameter_field.annotation)}, "
                            f"got {type(value).__name__}"
                        ),
                    )
                )
    return issues


def _validate_definition(
    type_name: str,
    parameters: dict[str, Any],
    path: str,
    parameter_names: frozenset[str] | set[str] = frozenset(),
) -> list[SpecificationIssue]:
    """Validate one sensor definition located at ``path``."""
    issues: list[SpecificationIssue] = []
    cls = lookup_sensor_type(type_name)
    if cls is None:
        issues.append(
            SpecificationIssue(
                path=_join(path, "type"),
                message=(
                    f"unknown sensor type {type_name!r}; "
                    f"supported types: {sensor_type_names()}"
                ),
            )
        )
        return issues
    if not isinstance(parameters, dict):
        issues.append(
            SpecificationIssue(
                path=_join(path, "parameters"),
                message="expected a mapping of parameter names to values",
            )
        )
        return issues
    issues.extend(
        _validate_parameters(
            cls, parameters, _join(path, "parameters"), parameter_names
        )
    )
    return issues


def _validate_sensor_mapping(
    raw: Any, path: str, parameter_names: frozenset[str] | set[str] = frozenset()
) -> list[SpecificationIssue]:
    """Validate a raw sensor-definition mapping located at ``path``."""
    if isinstance(raw, SensorDefinition):
        return []
    if not isinstance(raw, dict):
        return [
            SpecificationIssue(
                path=path, message="expected a sensor definition mapping"
            )
        ]

    issues: list[SpecificationIssue] = []
    for key in raw:
        if key == "location":
            issues.append(
                SpecificationIssue(
                    path=_join(path, "location"),
                    message=(
                        "sensor locations are no longer part of the generic "
                        "specification; configure the sensor location in the "
                        "backend mapper configuration"
                    ),
                )
            )
        elif key not in _SENSOR_DEFINITION_KEYS:
            issues.append(
                SpecificationIssue(
                    path=_join(path, str(key)),
                    message=(
                        f"unknown key; allowed: {sorted(_SENSOR_DEFINITION_KEYS)}"
                    ),
                )
            )

    type_name = raw.get("type")
    if not isinstance(type_name, str):
        issues.append(
            SpecificationIssue(
                path=_join(path, "type"), message="missing or invalid sensor type"
            )
        )
        return issues

    parameters = raw.get("parameters", {})
    if parameters is None:
        parameters = {}
    issues.extend(_validate_definition(type_name, parameters, path, parameter_names))
    return issues


class SensorDefinition(BaseModel):
    """A named sensor model configuration.

    Parameters
    ----------
    type : str
        Sensor type name, either the short name (``FixedPrecision``) or the
        full class name (``FixedPrecisionSensor``).
    parameters : dict[str, Any]
        Constructor arguments for the sensor class. Values may be
        ``{"$parameter": name}`` references to top-level parameter definitions.
    """

    model_config = ConfigDict(extra="forbid")

    type: str
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _reject_unknown_keys(cls, document: Any) -> Any:
        """Reject unknown keys with the public exception family.

        Pydantic's ``extra="forbid"`` would raise a raw ``ValidationError``;
        raising here keeps standalone construction inside the documented
        ``SpecificationError`` hierarchy (ADR-0001).
        """
        if isinstance(document, dict):
            unknown = [key for key in document if key not in _SENSOR_DEFINITION_KEYS]
            if unknown:
                raise SpecificationValidationError(
                    [
                        SpecificationIssue(
                            path=str(key),
                            message=(
                                "unknown key; allowed: "
                                f"{sorted(_SENSOR_DEFINITION_KEYS)}"
                            ),
                        )
                        for key in unknown
                    ]
                )
        return document

    @field_validator("type", mode="before")
    @classmethod
    def _canonicalise_type(cls, value: Any) -> Any:
        """Map full class names to the canonical short type name."""
        if isinstance(value, str):
            canonical = canonical_sensor_type_name(value)
            if canonical is not None:
                return canonical
        return value

    @model_validator(mode="after")
    def _validate_against_registry(self) -> "SensorDefinition":
        issues = _validate_definition(self.type, self.parameters, path="")
        if issues:
            raise SpecificationValidationError(issues)
        return self

    def create_sensor(self) -> Sensor:
        """Construct a live sensor from this definition.

        Returns
        -------
        Sensor
            A sensor from :mod:`hydroforge.measurements`.

        Raises
        ------
        SpecificationError
            If the definition contains unresolved ``$parameter`` references.
        SpecificationValidationError
            If the definition is not valid.
        """
        if _contains_parameter_reference(self.parameters):
            raise SpecificationError(
                "sensor definition contains unresolved $parameter references; "
                "resolve them with sampled parameter values before constructing "
                "a live sensor"
            )
        cls = resolve_sensor_type(self.type)
        if cls is CompositeSensor:
            nested = [
                _build_sensor_definition(item)
                for item in self.parameters.get("sensors", [])
            ]
            return CompositeSensor(*(item.create_sensor() for item in nested))
        return cls(**self.parameters)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serialisable dictionary for this definition."""
        return self.model_dump(exclude_none=True)


@dataclass(frozen=True)
class _DefinitionField:
    """A constructor field of a registered uncertainty/distribution class.

    Attributes
    ----------
    name : str
        Constructor field name.
    doc_name : str
        Document-visible name; generator fields appear as ``seed`` instead.
    kind : str
        ``"scalar"``, ``"nested_distribution"``, or ``"generator"``.
    annotation : Any
        Resolved type annotation of the constructor field.
    required : bool
        Whether the constructor field has no default.
    """

    name: str
    doc_name: str
    kind: str
    annotation: Any
    required: bool


def _is_distribution_annotation(annotation: Any) -> bool:
    """Return whether ``annotation`` describes a nested distribution slot."""
    origin = typing.get_origin(annotation)
    target = origin if origin is not None else annotation
    return isinstance(target, type) and issubclass(target, Distribution)


def _is_generator_annotation(annotation: Any) -> bool:
    """Return whether ``annotation`` requires a live ``numpy`` generator."""
    if annotation is np.random.Generator or (
        isinstance(annotation, type) and issubclass(annotation, np.random.Generator)
    ):
        return True
    origin = typing.get_origin(annotation)
    if origin in (Union, types.UnionType):
        return any(_is_generator_annotation(arg) for arg in typing.get_args(annotation))
    return False


def _definition_fields(cls: type) -> dict[str, _DefinitionField]:
    """Classify the specification-visible constructor fields of ``cls``."""
    if not dataclasses.is_dataclass(cls):
        return {}
    try:
        hints = typing.get_type_hints(cls)
    except Exception:  # pragma: no cover - defensive for unusual annotations
        hints = {}
    result: dict[str, _DefinitionField] = {}
    for field in dataclasses.fields(cls):
        if (
            not field.init
            or field.name.startswith("_")
            or field.name in _NON_SPEC_PARAMETER_FIELDS
        ):
            continue
        annotation = hints.get(field.name, field.type)
        required = (
            field.default is dataclasses.MISSING
            and field.default_factory is dataclasses.MISSING
        )
        if _is_distribution_annotation(annotation):
            kind = "nested_distribution"
        elif _is_generator_annotation(annotation):
            kind = "generator"
        else:
            kind = "scalar"
        doc_name = _GENERATOR_SEED_FIELD if kind == "generator" else field.name
        result[field.name] = _DefinitionField(
            name=field.name,
            doc_name=doc_name,
            kind=kind,
            annotation=annotation,
            required=required,
        )
    return result


def _validate_definition_body(
    fields: dict[str, _DefinitionField], parameters: dict[str, Any], path: str
) -> list[SpecificationIssue]:
    """Validate a ``parameters`` mapping against classified constructor fields.

    Shape and type rules only: semantic constraints live in the runtime
    ``__post_init__`` methods and fire at construction (ADR-0002 decision 15).
    """
    issues: list[SpecificationIssue] = []
    allowed = {field.doc_name for field in fields.values()}

    for key in parameters:
        if key not in allowed:
            issues.append(
                SpecificationIssue(
                    path=_join(path, key),
                    message=f"unknown parameter; allowed: {sorted(allowed)}",
                )
            )

    for definition_field in fields.values():
        value_present = definition_field.doc_name in parameters
        if definition_field.kind == "generator":
            if value_present and not _annotation_allows(
                parameters[definition_field.doc_name], int | None
            ):
                issues.append(
                    SpecificationIssue(
                        path=_join(path, definition_field.doc_name),
                        message="expected an integer or null",
                    )
                )
            continue
        if definition_field.required and not value_present:
            issues.append(
                SpecificationIssue(
                    path=_join(path, definition_field.doc_name),
                    message="missing required parameter",
                )
            )
        elif not value_present:
            continue
        elif definition_field.kind == "nested_distribution":
            issues.extend(
                _validate_distribution_mapping(
                    parameters[definition_field.doc_name],
                    _join(path, definition_field.doc_name),
                )
            )
        elif not _annotation_allows(
            parameters[definition_field.doc_name], definition_field.annotation
        ):
            issues.append(
                SpecificationIssue(
                    path=_join(path, definition_field.doc_name),
                    message=(
                        f"expected {_describe(definition_field.annotation)}, "
                        f"got {type(parameters[definition_field.doc_name]).__name__}"
                    ),
                )
            )
    return issues


def _validate_nested_mapping(
    raw: dict[str, Any], path: str, kind: str
) -> list[SpecificationIssue]:
    """Report unknown keys at the ``{type, parameters}`` level of a definition."""
    return [
        SpecificationIssue(
            path=_join(path, str(key)),
            message=f"unknown key; allowed: {sorted(_NESTED_DEFINITION_KEYS)}",
        )
        for key in raw
        if key not in _NESTED_DEFINITION_KEYS
    ]


def _validate_distribution_mapping(raw: Any, path: str) -> list[SpecificationIssue]:
    """Validate a raw distribution definition located at ``path``."""
    if not isinstance(raw, dict):
        return [
            SpecificationIssue(
                path=path, message="expected a distribution definition mapping"
            )
        ]
    issues = _validate_nested_mapping(raw, path, "distribution")
    type_name = raw.get("type")
    if not isinstance(type_name, str):
        return issues + [
            SpecificationIssue(
                path=_join(path, "type"), message="missing or invalid distribution type"
            )
        ]
    cls = lookup_distribution_type(type_name)
    if cls is None:
        return issues + [
            SpecificationIssue(
                path=_join(path, "type"),
                message=(
                    f"unknown distribution type {type_name!r}; "
                    f"supported types: {distribution_type_names()}"
                ),
            )
        ]
    parameters = raw.get("parameters", {})
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict):
        return issues + [
            SpecificationIssue(
                path=_join(path, "parameters"),
                message="expected a mapping of parameter names to values",
            )
        ]
    issues.extend(
        _validate_definition_body(
            _definition_fields(cls), parameters, _join(path, "parameters")
        )
    )
    return issues


def _validate_uncertainty_mapping(raw: Any, path: str) -> list[SpecificationIssue]:
    """Validate a raw uncertainty definition located at ``path``."""
    if not isinstance(raw, dict):
        return [
            SpecificationIssue(
                path=path, message="expected an uncertainty definition mapping"
            )
        ]
    issues = _validate_nested_mapping(raw, path, "uncertainty")
    type_name = raw.get("type")
    if not isinstance(type_name, str):
        return issues + [
            SpecificationIssue(
                path=_join(path, "type"), message="missing or invalid uncertainty type"
            )
        ]
    cls = lookup_uncertainty_type(type_name)
    if cls is None:
        return issues + [
            SpecificationIssue(
                path=_join(path, "type"),
                message=(
                    f"unknown uncertainty type {type_name!r}; "
                    f"supported types: {uncertainty_type_names()}"
                ),
            )
        ]
    parameters = raw.get("parameters", {})
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict):
        return issues + [
            SpecificationIssue(
                path=_join(path, "parameters"),
                message="expected a mapping of parameter names to values",
            )
        ]
    issues.extend(
        _validate_definition_body(
            _definition_fields(cls), parameters, _join(path, "parameters")
        )
    )
    return issues


def _infer_parameter_type_from_uncertainty(
    raw_uncertainty: Any,
) -> ParameterType | None:
    """Infer a ``ParameterType`` from an informative uncertainty domain.

    Returns ``None`` when the uncertainty carries no informative domain (or
    cannot be resolved), so callers fall back to nominal-value inference.
    """
    if not isinstance(raw_uncertainty, dict):
        return None
    type_name = raw_uncertainty.get("type")
    if not isinstance(type_name, str):
        return None
    uncertainty_cls = lookup_uncertainty_type(type_name)
    if uncertainty_cls is None:
        return None

    from hydroforge.uncertainty.uncertainties import (
        BinaryStateFlipUncertainty,
        CategoricalReplacementUncertainty,
    )

    if uncertainty_cls is BinaryStateFlipUncertainty:
        return ParameterType.BINARY

    # Uncertainties without a distribution carry no informative domain.
    if uncertainty_cls in (NoUncertainty, BiasUncertainty):
        return None

    parameters = raw_uncertainty.get("parameters")
    if not isinstance(parameters, dict):
        return None

    if uncertainty_cls is CategoricalReplacementUncertainty:
        distribution_raw = parameters.get("replacement_distribution")
    else:
        distribution_raw = parameters.get("distribution")

    if not isinstance(distribution_raw, dict):
        return None
    distribution_type_name = distribution_raw.get("type")
    if not isinstance(distribution_type_name, str):
        return None
    distribution_cls = lookup_distribution_type(distribution_type_name)
    if distribution_cls is None:
        return None

    domain = getattr(distribution_cls, "properties", None)
    domain = getattr(domain, "domain", None) if domain is not None else None
    return parameter_type_from_domain(domain)


def _validate_parameter_mapping(raw: Any, path: str) -> list[SpecificationIssue]:
    """Validate a raw parameter-definition mapping located at ``path``."""
    if isinstance(raw, ParameterDefinition):
        return []
    if not isinstance(raw, dict):
        return [
            SpecificationIssue(path=path, message="expected a parameter definition")
        ]

    issues: list[SpecificationIssue] = []
    for key in raw:
        if key not in _PARAMETER_DEFINITION_KEYS:
            issues.append(
                SpecificationIssue(
                    path=_join(path, str(key)),
                    message=(
                        f"unknown key; allowed: {sorted(_PARAMETER_DEFINITION_KEYS)}"
                    ),
                )
            )

    if "nominal_value" not in raw:
        issues.append(
            SpecificationIssue(
                path=_join(path, "nominal_value"),
                message="missing required field 'nominal_value'",
            )
        )
    else:
        nominal = raw["nominal_value"]
        # Enum values (including int/str subclasses) are runtime concepts and
        # are not documentable (ADR-0002 decision 14); NumPy scalars are
        # accepted here and coerced to Python scalars at construction.
        if isinstance(nominal, Enum) or not isinstance(
            nominal,
            (str, int, float, bool, np.integer, np.floating, np.bool_),
        ):
            issues.append(
                SpecificationIssue(
                    path=_join(path, "nominal_value"),
                    message=(
                        "expected a string, number, or boolean, "
                        f"got {type(nominal).__name__}"
                    ),
                )
            )

    type_name = raw.get("type")
    if type_name is not None and (
        not isinstance(type_name, str) or type_name not in _PARAMETER_TYPE_NAMES
    ):
        issues.append(
            SpecificationIssue(
                path=_join(path, "type"),
                message=(
                    f"unknown parameter type {type_name!r}; "
                    f"supported types: {sorted(_PARAMETER_TYPE_NAMES)}"
                ),
            )
        )

    infer = raw.get("infer_type_from_data")
    if infer is not None and not isinstance(infer, bool):
        issues.append(
            SpecificationIssue(
                path=_join(path, "infer_type_from_data"), message="expected a boolean"
            )
        )

    metadata = raw.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        issues.append(
            SpecificationIssue(
                path=_join(path, "metadata"), message="expected a mapping"
            )
        )

    uncertainty = raw.get("uncertainty")
    if uncertainty is not None:
        issues.extend(
            _validate_uncertainty_mapping(uncertainty, _join(path, "uncertainty"))
        )

    type_name = raw.get("type")
    if (
        isinstance(type_name, str)
        and type_name in _PARAMETER_TYPE_NAMES
        and type_name != "UNDEFINED"
        and raw.get("uncertainty") is not None
    ):
        inferred = _infer_parameter_type_from_uncertainty(raw.get("uncertainty"))
        if inferred is not None and ParameterType[type_name] != inferred:
            issues.append(
                SpecificationIssue(
                    path=_join(path, "type"),
                    message=(
                        f"explicit type {type_name!r} conflicts with type "
                        f"{inferred.name!r} inferred from the uncertainty domain"
                    ),
                )
            )
    return issues


def _canonicalise_nested_definition(raw: Any) -> Any:
    """Map full uncertainty/distribution class names to canonical short names."""
    if not isinstance(raw, dict):
        return raw
    document = dict(raw)
    type_name = document.get("type")
    if isinstance(type_name, str):
        canonical = canonical_uncertainty_type_name(type_name)
        if canonical is not None:
            document["type"] = canonical
    parameters = document.get("parameters")
    if isinstance(parameters, dict):
        canonicalised = dict(parameters)
        for key, value in parameters.items():
            if isinstance(value, dict) and "type" in value:
                nested_type = value["type"]
                if isinstance(nested_type, str):
                    distribution_name = canonical_distribution_type_name(nested_type)
                    if distribution_name is not None:
                        updated = dict(value)
                        updated["type"] = distribution_name
                        canonicalised[key] = updated
        document["parameters"] = canonicalised
    return document


def _build_registry_object(cls: type, parameters: dict[str, Any]) -> Any:
    """Construct one live object from classified fields and document values.

    Nested distribution slots are built recursively; generator fields receive
    a ``numpy.random.default_rng`` built from the document ``seed``
    (ADR-0002 decision 5). Runtime validation (``__post_init__``) fires here
    and its exceptions propagate unwrapped (ADR-0002 decision 15).
    """
    kwargs: dict[str, Any] = {}
    for definition_field in _definition_fields(cls).values():
        if definition_field.kind == "generator":
            kwargs[definition_field.name] = np.random.default_rng(
                parameters.get(_GENERATOR_SEED_FIELD)
            )
        elif definition_field.kind == "nested_distribution":
            kwargs[definition_field.name] = _build_distribution(
                parameters[definition_field.doc_name]
            )
        elif definition_field.doc_name in parameters:
            kwargs[definition_field.name] = parameters[definition_field.doc_name]
    return cls(**kwargs)


def _build_distribution(raw: dict[str, Any]) -> Distribution:
    """Internal: construct a live distribution from a validated definition."""
    cls = resolve_registered_type(raw.get("type"), "distribution")
    parameters = raw.get("parameters") or {}
    return _build_registry_object(cls, parameters)


def _build_uncertainty(raw: dict[str, Any] | None) -> Uncertainty:
    """Internal: construct a live uncertainty from a validated definition."""
    if raw is None:
        return NoUncertainty()
    cls = resolve_registered_type(raw.get("type"), "uncertainty")
    parameters = raw.get("parameters") or {}
    return _build_registry_object(cls, parameters)


def resolve_registered_type(type_name: Any, kind: str) -> type:
    """Resolve a nested definition ``type`` through its registry.

    Raises
    ------
    SpecificationValidationError
        If the name is not registered.
    """
    lookup = (
        lookup_distribution_type if kind == "distribution" else lookup_uncertainty_type
    )
    names = (
        distribution_type_names if kind == "distribution" else uncertainty_type_names
    )
    cls = lookup(type_name) if isinstance(type_name, str) else None
    if cls is None:
        raise SpecificationValidationError(
            [
                SpecificationIssue(
                    path="type",
                    message=(
                        f"unknown {kind} type {type_name!r}; "
                        f"supported types: {names()}"
                    ),
                )
            ]
        )
    return cls


def _coerce_document_scalars(value: Any) -> Any:
    """Recursively normalise a definition payload to JSON-native values.

    NumPy scalars become Python scalars and tuples become lists
    (ADR-0002 decision 4), so ``to_dict``/``save_specification`` never emit
    values that JSON or YAML cannot represent.
    """
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, dict):
        return {key: _coerce_document_scalars(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_coerce_document_scalars(item) for item in value]
    return value


class ParameterDefinition(BaseModel):
    """A named parameter configuration in an uncertainty specification.

    The document mapping key becomes the live parameter's ``name`` at
    construction time and is therefore not a field of the definition itself.

    Parameters
    ----------
    nominal_value : str | int | float | bool
        The base (unperturbed) value, normalised to a Python scalar.
        Booleans are legitimate and infer a ``BINARY`` parameter, and NumPy
        scalars are accepted and coerced (ADR-0002 decisions 4 and 14);
        ``Enum`` values are runtime-only and not documentable.
    uncertainty : dict, optional
        Nested tagged uncertainty definition; ``None`` means
        ``NoUncertainty``.
    type : str, optional
        ``ParameterType`` member name. Absent means construction-time
        inference; explicit values are honoured.
    infer_type_from_data : bool, optional
        Passed through to the runtime constructor; defaults to ``True``.
    metadata : dict, optional
        Accepted verbatim; not interpreted by this layer.
    """

    model_config = ConfigDict(extra="forbid")

    nominal_value: Any
    uncertainty: dict[str, Any] | None = None
    type: str | None = None
    infer_type_from_data: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _coerce_numpy_scalars(cls, document: Any) -> Any:
        """Normalise NumPy scalars and tuples in the raw definition payload."""
        if isinstance(document, dict):
            return _coerce_document_scalars(document)
        return document

    @model_validator(mode="before")
    @classmethod
    def _reject_unknown_keys(cls, document: Any) -> Any:
        """Reject unknown keys inside the public exception family."""
        if isinstance(document, dict):
            unknown = [key for key in document if key not in _PARAMETER_DEFINITION_KEYS]
            if unknown:
                raise SpecificationValidationError(
                    [
                        SpecificationIssue(
                            path=str(key),
                            message=(
                                "unknown key; allowed: "
                                f"{sorted(_PARAMETER_DEFINITION_KEYS)}"
                            ),
                        )
                        for key in unknown
                    ]
                )
        return document

    @field_validator("uncertainty", mode="before")
    @classmethod
    def _canonicalise_uncertainty(cls, value: Any) -> Any:
        """Map full uncertainty/distribution class names to short names."""
        return _canonicalise_nested_definition(value)

    @model_validator(mode="after")
    def _validate_against_registries(self) -> "ParameterDefinition":
        issues = _validate_parameter_mapping(
            {
                "nominal_value": self.nominal_value,
                "uncertainty": self.uncertainty,
                "type": self.type,
                "infer_type_from_data": self.infer_type_from_data,
                "metadata": self.metadata,
            },
            path="",
        )
        if issues:
            raise SpecificationValidationError(issues)
        return self

    def create_parameter(self, name: str) -> Parameter:
        """Construct a live parameter from this definition.

        Parameters
        ----------
        name : str
            The document mapping key, used as the parameter name.

        Returns
        -------
        Parameter
            A live ``hydroforge.uncertainty.Parameter``. Runtime semantic
            validation fires in the constructors and propagates unwrapped.

        Raises
        ------
        SpecificationValidationError
            If a nested type is not registered (defensive; load validates first).
        """
        parameter_type = (
            ParameterType[self.type]
            if self.type is not None
            else ParameterType.UNDEFINED
        )
        return Parameter(
            name=name,
            nominal_value=self.nominal_value,
            uncertainty=_build_uncertainty(self.uncertainty),
            type=parameter_type,
            infer_type_from_data=self.infer_type_from_data,
            metadata=dict(self.metadata),
        )

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serialisable dictionary for this definition."""
        return self.model_dump(exclude_none=True)


# ---------------------------------------------------------------------------
# Stage 4 dependence and scenario definitions (issue #72)
# ---------------------------------------------------------------------------


class DependenceGroupDefinition(BaseModel):
    """A named Gaussian-copula dependence group.

    The group lists parameter names that are sampled jointly through a
    latent normal correlation matrix.  The matrix is a *latent* correlation:
    it is not promised to equal the observed Pearson or rank correlation
    after marginal transforms.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    parameters: list[str]
    name: str | None = None
    type: str | None = None
    correlation: list[list[float]] = Field(
        validation_alias=AliasChoices(
            "correlation",
            "matrix",
            "correlation_matrix",
            "latent_correlation",
            "latent_correlation_matrix",
            "R",
            "r",
        )
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, document: Any) -> Any:
        if isinstance(document, dict):
            document = dict(document)
        return document

    @model_validator(mode="after")
    def _validate_group(self) -> "DependenceGroupDefinition":
        if not isinstance(self.parameters, list) or not self.parameters:
            raise ValueError("dependence group parameters must be a non-empty list")
        if any(not isinstance(item, str) or not item for item in self.parameters):
            raise ValueError("dependence group parameters must be non-empty strings")
        if len(set(self.parameters)) != len(self.parameters):
            raise ValueError("dependence group parameters must be unique")
        if not isinstance(self.correlation, list) or not self.correlation:
            raise ValueError("correlation matrix must be a non-empty square matrix")
        d = len(self.parameters)
        if len(self.correlation) != d:
            raise ValueError(
                f"correlation matrix must have {d} rows, got {len(self.correlation)}"
            )
        matrix: list[list[float]] = []
        for row in self.correlation:
            if not isinstance(row, (list, tuple)) or len(row) != d:
                raise ValueError(f"correlation matrix must be {d}x{d}, got ragged rows")
            converted: list[float] = []
            for value in row:
                if isinstance(value, bool) or not isinstance(
                    value, (int, float, np.integer, np.floating)
                ):
                    raise ValueError("correlation entries must be numbers")
                number = float(value)
                if not np.isfinite(number):
                    raise ValueError("correlation entries must be finite")
                converted.append(number)
            matrix.append(converted)

        arr = np.asarray(matrix, dtype=float)
        eps = float(np.finfo(float).eps)
        tol = 100.0 * eps * d * max(1.0, float(np.linalg.norm(arr, 2)))

        # range
        if np.any(arr < -1.0 - tol) or np.any(arr > 1.0 + tol):
            raise ValueError("correlation entries must lie in [-1, 1]")
        # unit diagonal
        if np.any(np.abs(np.diag(arr) - 1.0) > tol):
            raise ValueError("correlation matrix must have a unit diagonal")
        # symmetry
        if np.any(np.abs(arr - arr.T) > tol):
            raise ValueError("correlation matrix must be symmetric")
        # PSD
        try:
            eigvals = np.linalg.eigvalsh((arr + arr.T) / 2.0)
        except np.linalg.LinAlgError as exc:
            raise ValueError(
                "correlation matrix must be positive semidefinite"
            ) from exc
        if float(eigvals.min()) < -tol:
            raise ValueError("correlation matrix must be positive semidefinite")

        self.correlation = matrix
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


# Aliases for compatibility with alternate naming.
DependenceGroup = DependenceGroupDefinition
DependenceDefinition = DependenceGroupDefinition
GaussianCopulaDependenceGroup = DependenceGroupDefinition


class ScenarioBranchDefinition(BaseModel):
    """A finite conditional scenario branch.

    A branch carries an explicit probability and may fix deterministic
    parameter values and/or override parameter marginals.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    probability: float = Field(
        validation_alias=AliasChoices("probability", "prob", "p")
    )
    name: str | None = None
    values: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices(
            "values", "value", "fixed_values", "fixed", "deterministic"
        ),
    )
    overrides: dict[str, ParameterDefinition] | None = Field(
        default_factory=dict,
        validation_alias=AliasChoices(
            "overrides",
            "override",
            "marginals",
            "marginal_overrides",
            "parameters",
            "conditional",
            "conditional_marginals",
            "conditional_overrides",
        ),
    )
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("probability", mode="before")
    @classmethod
    def _coerce_probability(cls, value: Any) -> Any:
        if isinstance(value, (np.integer, np.floating)):
            return float(value)
        return value

    @model_validator(mode="after")
    def _validate_branch(self) -> "ScenarioBranchDefinition":
        if isinstance(self.probability, bool) or not isinstance(
            self.probability, (int, float, np.integer, np.floating)
        ):
            raise ValueError("probability must be a number")
        probability = float(self.probability)
        if not np.isfinite(probability):
            raise ValueError("probability must be finite")
        if probability < 0.0 or probability > 1.0:
            raise ValueError("probability must lie in [0, 1]")
        self.probability = probability
        if self.overrides is None:
            self.overrides = {}
        if self.values is None:
            self.values = {}
        if self.metadata is None:
            self.metadata = {}
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


ScenarioBranch = ScenarioBranchDefinition
ScenarioDefinition = ScenarioBranchDefinition
ConditionalScenarioDefinition = ScenarioBranchDefinition
ScenarioBranchSpec = ScenarioBranchDefinition


class UncertaintySpecification(BaseModel):
    """An uncertainty specification document.

    Parameters
    ----------
    schema_version : str
        Version of the specification format.
    sensors : dict[str, SensorDefinition]
        Named sensor definitions attached to observation points.
    model : dict[str, Any], optional
        Reserved pass-through section; interpreted by scenario generation,
        not by this layer (ADR-0002 decision 11).
    parameters : dict[str, ParameterDefinition], optional
        Named parameter definitions (Stage 2); validated and interpreted.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: str
    sensors: dict[str, SensorDefinition] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("sensors", "measurements"),
    )
    model: dict[str, Any] | None = None
    parameters: dict[str, ParameterDefinition] | None = None
    dependence: dict[str, DependenceGroupDefinition] | None = None
    scenarios: (
        list[ScenarioBranchDefinition] | dict[str, ScenarioBranchDefinition] | None
    ) = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_stage4_sections(cls, document: Any) -> Any:
        if isinstance(document, dict):
            document = dict(document)
            dependence = document.get("dependence")
            if isinstance(dependence, list):
                normalized: dict[str, Any] = {}
                for index, item in enumerate(dependence):
                    if isinstance(item, dict):
                        item = dict(item)
                        name = item.get("name")
                        if not isinstance(name, str) or not name:
                            name = f"group_{index}"
                        normalized[name] = item
                    else:
                        normalized[f"group_{index}"] = item
                document["dependence"] = normalized
        return document

    @model_validator(mode="before")
    @classmethod
    def _collect_semantic_errors(cls, document: Any) -> Any:
        """Collect all problems in the document before Pydantic builds it.

        Running before field validation lets structural problems (unknown
        top-level keys) and semantic problems (bad schema version, invalid
        sensor definitions) be reported together, so one load reports
        everything the researcher needs to fix.
        """
        if not isinstance(document, dict):
            return document

        issues: list[SpecificationIssue] = []

        for key in document:
            if key not in _SPECIFICATION_KEYS:
                issues.append(
                    SpecificationIssue(
                        path=str(key),
                        message=f"unknown key; allowed: {sorted(_SPECIFICATION_KEYS)}",
                    )
                )

        if "sensors" in document and "measurements" in document:
            issues.append(
                SpecificationIssue(
                    path="sensors",
                    message=(
                        "both 'sensors' and 'measurements' were provided; "
                        "use only 'sensors'"
                    ),
                )
            )

        version = document.get("schema_version")
        if version is None:
            issues.append(
                SpecificationIssue(
                    path="schema_version", message="missing required field"
                )
            )
        elif not isinstance(version, str) or version not in SUPPORTED_SCHEMA_VERSIONS:
            issues.append(
                SpecificationIssue(
                    path="schema_version",
                    message=(
                        f"unsupported schema version {version!r}; "
                        f"supported: {sorted(SUPPORTED_SCHEMA_VERSIONS)}"
                    ),
                )
            )

        raw_parameters = document.get("parameters")
        raw_parameter_names: set[str] = (
            set(raw_parameters) if isinstance(raw_parameters, dict) else set()
        )

        raw_sensors = document.get("sensors", document.get("measurements"))
        if isinstance(raw_sensors, dict):
            for name, raw in raw_sensors.items():
                if not isinstance(name, str):
                    issues.append(
                        SpecificationIssue(
                            path=f"sensors.{name}",
                            message="sensor names must be strings",
                        )
                    )
                    continue
                issues.extend(
                    _validate_sensor_mapping(
                        raw, f"sensors.{name}", raw_parameter_names
                    )
                )

        if raw_parameters is not None and not isinstance(raw_parameters, dict):
            issues.append(
                SpecificationIssue(
                    path="parameters",
                    message="expected a mapping of parameter names to definitions",
                )
            )
        elif isinstance(raw_parameters, dict):
            for name, raw in raw_parameters.items():
                if not isinstance(name, str):
                    issues.append(
                        SpecificationIssue(
                            path=f"parameters.{name}",
                            message="parameter names must be strings",
                        )
                    )
                    continue
                issues.extend(_validate_parameter_mapping(raw, f"parameters.{name}"))

        # Validate Stage 4 dependence and scenario sections.
        raw_dependence = document.get("dependence")
        raw_scenarios = document.get("scenarios")

        # Dependence groups.
        dependence_group_names: list[str] = []
        group_param_map: dict[str, list[str]] = {}
        all_group_params: list[str] = []
        if raw_dependence is not None:
            if isinstance(raw_dependence, dict):
                group_items = list(raw_dependence.items())
            elif isinstance(raw_dependence, list):
                group_items = []
                for index, item in enumerate(raw_dependence):
                    if isinstance(item, dict) and "name" in item:
                        group_items.append((str(item.get("name")), item))
                    else:
                        group_items.append((f"group_{index}", item))
            else:
                issues.append(
                    SpecificationIssue(
                        path="dependence",
                        message="expected a mapping or list of dependence groups",
                    )
                )
                group_items = []

            # Normalise list input to a mapping for downstream validation paths.
            for group_name, raw_group in group_items:
                if not isinstance(group_name, str) or not group_name:
                    issues.append(
                        SpecificationIssue(
                            path="dependence",
                            message="dependence group names must be non-empty strings",
                        )
                    )
                    continue
                gpath = f"dependence.{group_name}"
                if not isinstance(raw_group, dict):
                    issues.append(
                        SpecificationIssue(
                            path=gpath,
                            message="expected a dependence group definition",
                        )
                    )
                    continue
                # unknown keys
                allowed_group_keys = {
                    "parameters",
                    "correlation",
                    "matrix",
                    "correlation_matrix",
                    "latent_correlation",
                    "latent_correlation_matrix",
                    "R",
                    "r",
                    "name",
                    "type",
                }
                for key in raw_group:
                    if key not in allowed_group_keys:
                        issues.append(
                            SpecificationIssue(
                                path=f"{gpath}.{key}",
                                message=(
                                    "unknown key; allowed: "
                                    f"{sorted(allowed_group_keys - {'name', 'type'})}"
                                ),
                            )
                        )
                params = raw_group.get("parameters")
                if not isinstance(params, list) or not params:
                    issues.append(
                        SpecificationIssue(
                            path=f"{gpath}.parameters",
                            message="expected a non-empty list of parameter names",
                        )
                    )
                    params = []
                else:
                    for index, item in enumerate(params):
                        if not isinstance(item, str) or not item:
                            issues.append(
                                SpecificationIssue(
                                    path=f"{gpath}.parameters.{index}",
                                    message="expected a non-empty parameter name string",
                                )
                            )
                    if len(set(params)) != len(params):
                        issues.append(
                            SpecificationIssue(
                                path=f"{gpath}.parameters",
                                message="duplicate parameter references in dependence group",
                            )
                        )
                # matrix key presence
                matrix_key = None
                for candidate in (
                    "correlation",
                    "matrix",
                    "correlation_matrix",
                    "latent_correlation",
                    "latent_correlation_matrix",
                    "R",
                    "r",
                ):
                    if candidate in raw_group:
                        matrix_key = candidate
                        break
                if matrix_key is None:
                    issues.append(
                        SpecificationIssue(
                            path=f"{gpath}.correlation",
                            message="missing correlation matrix",
                        )
                    )
                else:
                    matrix = raw_group.get(matrix_key)
                    if not isinstance(matrix, list):
                        issues.append(
                            SpecificationIssue(
                                path=f"{gpath}.{matrix_key}",
                                message="expected a square matrix",
                            )
                        )
                    elif (
                        params
                        and isinstance(params, list)
                        and all(isinstance(x, str) and x for x in params)
                    ):
                        d = len(params)
                        if len(matrix) != d:
                            issues.append(
                                SpecificationIssue(
                                    path=f"{gpath}.{matrix_key}",
                                    message=f"correlation matrix must have {d} rows",
                                )
                            )
                        else:
                            # validate entries via numpy
                            try:
                                arr = np.asarray(matrix, dtype=float)
                            except (TypeError, ValueError):
                                issues.append(
                                    SpecificationIssue(
                                        path=f"{gpath}.{matrix_key}",
                                        message="correlation entries must be numbers",
                                    )
                                )
                                arr = None
                            if arr is not None:
                                if arr.ndim != 2 or arr.shape != (d, d):
                                    issues.append(
                                        SpecificationIssue(
                                            path=f"{gpath}.{matrix_key}",
                                            message=f"correlation matrix must be {d}x{d}",
                                        )
                                    )
                                else:
                                    eps = float(np.finfo(float).eps)
                                    tol = (
                                        100.0
                                        * eps
                                        * d
                                        * max(1.0, float(np.linalg.norm(arr, 2)))
                                    )
                                    if not np.all(np.isfinite(arr)):
                                        issues.append(
                                            SpecificationIssue(
                                                path=f"{gpath}.{matrix_key}",
                                                message="correlation entries must be finite",
                                            )
                                        )
                                    elif np.any(arr < -1.0 - tol) or np.any(
                                        arr > 1.0 + tol
                                    ):
                                        issues.append(
                                            SpecificationIssue(
                                                path=f"{gpath}.{matrix_key}",
                                                message="correlation entries must lie in [-1, 1]",
                                            )
                                        )
                                    elif np.any(np.abs(np.diag(arr) - 1.0) > tol):
                                        issues.append(
                                            SpecificationIssue(
                                                path=f"{gpath}.{matrix_key}",
                                                message="correlation matrix must have a unit diagonal",
                                            )
                                        )
                                    elif np.any(np.abs(arr - arr.T) > tol):
                                        issues.append(
                                            SpecificationIssue(
                                                path=f"{gpath}.{matrix_key}",
                                                message="correlation matrix must be symmetric",
                                            )
                                        )
                                    else:
                                        try:
                                            eigvals = np.linalg.eigvalsh(
                                                (arr + arr.T) / 2.0
                                            )
                                            if float(eigvals.min()) < -tol:
                                                issues.append(
                                                    SpecificationIssue(
                                                        path=f"{gpath}.{matrix_key}",
                                                        message="correlation matrix must be positive semidefinite",
                                                    )
                                                )
                                        except np.linalg.LinAlgError:
                                            issues.append(
                                                SpecificationIssue(
                                                    path=f"{gpath}.{matrix_key}",
                                                    message="correlation matrix must be positive semidefinite",
                                                )
                                            )

                # parameter support & stochastic checks
                if isinstance(params, list) and all(
                    isinstance(x, str) and x for x in params
                ):
                    for index, pname in enumerate(params):
                        if pname not in raw_parameter_names:
                            issues.append(
                                SpecificationIssue(
                                    path=f"{gpath}.parameters.{index}",
                                    message=(
                                        f"unknown parameter reference {pname!r}; "
                                        f"defined parameters: {sorted(raw_parameter_names)}"
                                    ),
                                )
                            )
                            continue
                        raw_param = (
                            raw_parameters.get(pname)
                            if isinstance(raw_parameters, dict)
                            else None
                        )
                        # supported domain
                        explicit_type = (
                            raw_param.get("type")
                            if isinstance(raw_param, dict)
                            else None
                        )
                        inferred = _infer_parameter_type_from_uncertainty(
                            raw_param.get("uncertainty")
                            if isinstance(raw_param, dict)
                            else None
                        )
                        ptype_name = (
                            explicit_type
                            if explicit_type is not None
                            else (inferred.name if inferred is not None else None)
                        )
                        if ptype_name is None:
                            # fall back to nominal value
                            nominal = (
                                raw_param.get("nominal_value")
                                if isinstance(raw_param, dict)
                                else None
                            )
                            if isinstance(nominal, bool):
                                ptype_name = "BINARY"
                            elif isinstance(nominal, str):
                                ptype_name = "CATEGORICAL"
                            elif isinstance(
                                nominal, (int, float, np.integer, np.floating)
                            ):
                                ptype_name = "NUMERICAL"
                        if ptype_name not in ("NUMERICAL", "DISCRETE", "BINARY"):
                            issues.append(
                                SpecificationIssue(
                                    path=f"{gpath}.parameters.{index}",
                                    message=(
                                        "parameter is not in a supported "
                                        "continuous, ordered-discrete, or "
                                        "binary domain"
                                    ),
                                )
                            )
                        # stochastic
                        if isinstance(raw_param, dict):
                            uncertainty_raw = raw_param.get("uncertainty")
                            if uncertainty_raw is None:
                                issues.append(
                                    SpecificationIssue(
                                        path=f"{gpath}.parameters.{index}",
                                        message=(
                                            "constant or non-stochastic parameter "
                                            "is not allowed in a dependence group"
                                        ),
                                    )
                                )
                            elif isinstance(uncertainty_raw, dict):
                                utype = uncertainty_raw.get("type")
                                canonical_utype = None
                                if isinstance(utype, str):
                                    from .registry import (
                                        canonical_uncertainty_type_name,
                                    )

                                    canonical_utype = canonical_uncertainty_type_name(
                                        utype
                                    )
                                    if canonical_utype is None:
                                        canonical_utype = utype
                                if canonical_utype in (
                                    "No",
                                    "Bias",
                                    "NoUncertainty",
                                    "BiasUncertainty",
                                ):
                                    issues.append(
                                        SpecificationIssue(
                                            path=f"{gpath}.parameters.{index}",
                                            message=(
                                                "constant or non-stochastic parameter "
                                                "is not allowed in a dependence group"
                                            ),
                                        )
                                    )
                                # dirac delta check
                                dist_raw = None
                                params_unc = uncertainty_raw.get("parameters")
                                if isinstance(params_unc, dict):
                                    dist_raw = params_unc.get("distribution")
                                    if dist_raw is None:
                                        dist_raw = params_unc.get(
                                            "replacement_distribution"
                                        )
                                if isinstance(dist_raw, dict):
                                    dtype = dist_raw.get("type")
                                    if isinstance(dtype, str) and "DiracDelta" in dtype:
                                        issues.append(
                                            SpecificationIssue(
                                                path=f"{gpath}.parameters.{index}",
                                                message=(
                                                    "constant or non-stochastic parameter "
                                                    "is not allowed in a dependence group"
                                                ),
                                            )
                                        )
                        # overlap tracking
                    group_param_map[group_name] = (
                        list(params) if isinstance(params, list) else []
                    )
            dependence_group_names.extend(group_param_map.keys())

        # Overlap / disjointness checks.
        for gname, gparams in group_param_map.items():
            for pname in gparams:
                if pname in all_group_params:
                    for og, ogparams in group_param_map.items():
                        if og != gname and pname in ogparams:
                            break
                    issues.append(
                        SpecificationIssue(
                            path=f"dependence.{gname}.parameters",
                            message=(
                                f"parameter {pname!r} appears in multiple "
                                f"dependence groups"
                            ),
                        )
                    )
                all_group_params.append(pname)
        # empty group already handled.

        # Scenario branches.
        scenario_list: list[tuple[str, Any]] = []
        if raw_scenarios is not None:
            if isinstance(raw_scenarios, list):
                for index, item in enumerate(raw_scenarios):
                    name = None
                    if isinstance(item, Mapping):
                        name = item.get("name")
                    else:
                        name = getattr(item, "name", None)
                    if not name:
                        name = str(index)
                    scenario_list.append((str(name), item))
            elif isinstance(raw_scenarios, dict):
                for key, item in raw_scenarios.items():
                    scenario_list.append((str(key), item))
            else:
                issues.append(
                    SpecificationIssue(
                        path="scenarios",
                        message="expected a list or mapping of scenario branches",
                    )
                )

        branch_probs: list[float] = []
        seen_branch_names: list[str] = []
        for spath_key, raw_branch in scenario_list:
            if spath_key in seen_branch_names:
                issues.append(
                    SpecificationIssue(
                        path=f"scenarios.{spath_key}",
                        message=f"duplicate scenario branch name {spath_key!r}",
                    )
                )
            else:
                seen_branch_names.append(spath_key)
            spath = f"scenarios.{spath_key}"
            if not isinstance(raw_branch, dict):
                issues.append(
                    SpecificationIssue(
                        path=spath, message="expected a scenario branch definition"
                    )
                )
                continue
            # probability
            prob = None
            prob_key = None
            for candidate in ("probability", "prob", "p"):
                if candidate in raw_branch:
                    prob_key = candidate
                    prob = raw_branch.get(candidate)
                    break
            if prob_key is None:
                issues.append(
                    SpecificationIssue(
                        path=f"{spath}.probability",
                        message="missing required field 'probability'",
                    )
                )
            else:
                if isinstance(prob, bool) or not isinstance(
                    prob, (int, float, np.integer, np.floating)
                ):
                    issues.append(
                        SpecificationIssue(
                            path=f"{spath}.probability", message="expected a number"
                        )
                    )
                else:
                    pval = float(prob)
                    if not np.isfinite(pval) or pval < 0.0 or pval > 1.0:
                        issues.append(
                            SpecificationIssue(
                                path=f"{spath}.probability",
                                message="probability must lie in [0, 1]",
                            )
                        )
                    else:
                        branch_probs.append(pval)
            # values
            values_raw = None
            for candidate in (
                "values",
                "value",
                "fixed_values",
                "fixed",
                "deterministic",
            ):
                if candidate in raw_branch:
                    values_raw = raw_branch.get(candidate)
                    break
            if values_raw is None:
                values_raw = {}
            if not isinstance(values_raw, dict):
                issues.append(
                    SpecificationIssue(
                        path=f"{spath}.values", message="expected a mapping"
                    )
                )
                values_raw = {}
            # overrides
            overrides_raw = None
            for candidate in (
                "overrides",
                "override",
                "marginals",
                "marginal_overrides",
                "parameters",
                "conditional",
                "conditional_marginals",
                "conditional_overrides",
            ):
                if candidate in raw_branch:
                    overrides_raw = raw_branch.get(candidate)
                    break
            if overrides_raw is None:
                overrides_raw = {}
            if not isinstance(overrides_raw, dict):
                issues.append(
                    SpecificationIssue(
                        path=f"{spath}.overrides", message="expected a mapping"
                    )
                )
                overrides_raw = {}
            else:
                for pname, praw in overrides_raw.items():
                    if not isinstance(pname, str):
                        issues.append(
                            SpecificationIssue(
                                path=f"{spath}.overrides",
                                message="parameter names must be strings",
                            )
                        )
                        continue
                    if not isinstance(praw, dict):
                        issues.append(
                            SpecificationIssue(
                                path=f"{spath}.overrides.{pname}",
                                message="expected a parameter definition",
                            )
                        )
                        continue
                    issues.extend(
                        _validate_parameter_mapping(praw, f"{spath}.overrides.{pname}")
                    )
            # branch cannot fix a dependence-group member
            group_members = set(all_group_params)
            for vname in values_raw:
                if vname in group_members:
                    issues.append(
                        SpecificationIssue(
                            path=f"{spath}.values.{vname}",
                            message="scenario branch may not fix a dependence-group member",
                        )
                    )
            # unknown keys? not strict

        # probability sum check
        if branch_probs:
            k = len(branch_probs)
            eps = float(np.finfo(float).eps)
            prob_tol = (
                100.0
                * eps
                * max(1, k)
                * max(1.0, float(sum(abs(p) for p in branch_probs)))
            )
            if abs(sum(branch_probs) - 1.0) > prob_tol:
                issues.append(
                    SpecificationIssue(
                        path="scenarios",
                        message="scenario branch probabilities must sum to 1",
                    )
                )

        # Version 1.0 documents are accepted only without the removed sensor
        # location field; normalize accepted documents to the current schema.
        if version == "1.0":
            if isinstance(raw_sensors, dict):
                for name, raw in raw_sensors.items():
                    if isinstance(raw, dict) and "location" in raw:
                        issues.append(
                            SpecificationIssue(
                                path=f"sensors.{name}.location",
                                message=(
                                    "sensor locations are no longer part of the "
                                    "generic specification; configure the sensor "
                                    "location in the backend mapper configuration"
                                ),
                            )
                        )

        if not issues:
            if version in ("1.0", "2.0"):
                document["schema_version"] = "3.0"

        if issues:
            raise SpecificationValidationError(issues)
        return document

    @classmethod
    def from_dict(cls, document: dict[str, Any]) -> "UncertaintySpecification":
        """Build a specification from a dictionary, wrapping Pydantic errors.

        Parameters
        ----------
        document : dict
            The parsed specification document.

        Raises
        ------
        SpecificationValidationError
            If the dictionary is not a valid specification.
        """
        try:
            return cls.model_validate(document)
        except pydantic.ValidationError as exc:
            raise _convert_validation_error(exc) from exc

    def create_sensor(self, name: str) -> Sensor:
        """Construct a live sensor by name.

        Raises
        ------
        SpecificationError
            If no sensor is defined under ``name``.
        """
        if name not in self.sensors:
            raise SpecificationError(
                f"unknown sensor {name!r}; defined sensors: {sorted(self.sensors)}"
            )
        return self.sensors[name].create_sensor()

    def create_parameter(self, name: str) -> Parameter:
        """Construct a live uncertain parameter by name.

        Parameters
        ----------
        name : str
            Key of the parameter definition in the ``parameters`` section.

        Returns
        -------
        Parameter
            A live ``hydroforge.uncertainty.Parameter`` built from the
            definition, including its nested uncertainty and distribution
            objects. Semantic validation runs in the runtime constructors and
            propagates unwrapped (ADR-0002 decision 15).

        Raises
        ------
        SpecificationError
            If no parameter is defined under ``name``.
        """
        if self.parameters is None or name not in self.parameters:
            raise SpecificationError(
                f"unknown parameter {name!r}; defined parameters: "
                f"{sorted(self.parameters or {})}"
            )
        return self.parameters[name].create_parameter(name=name)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serialisable dictionary for this specification."""
        return self.model_dump(exclude_none=True)

    @classmethod
    def json_schema(cls) -> dict[str, Any]:
        """Return the JSON Schema for the specification envelope."""
        return cls.model_json_schema()


def _build_sensor_definition(document: Any) -> SensorDefinition:
    """Validate a raw nested sensor definition through the public exception family.

    Raises
    ------
    SpecificationValidationError
        If the nested document is not a valid sensor definition.
    """
    try:
        return SensorDefinition.model_validate(document)
    except pydantic.ValidationError as exc:
        raise _convert_validation_error(exc) from exc


def _convert_validation_error(
    exc: pydantic.ValidationError,
) -> SpecificationValidationError:
    """Convert a Pydantic validation error into the public exception type."""
    issues = []
    for error in exc.errors():
        path = ".".join(str(part) for part in error["loc"])
        issues.append(SpecificationIssue(path=path, message=error["msg"]))
    return SpecificationValidationError(issues)
