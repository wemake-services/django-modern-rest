"""Changes in parameters."""

from collections.abc import Iterator
from typing import Literal

from dmr.openapi.breaking.changes import Direction, Level, ParameterKey
from dmr.openapi.breaking.comparison import Schemas
from dmr.openapi.breaking.documents import Finding, Node, Parameter
from dmr.openapi.breaking.keywords import (
    MEDIA_TYPES,
    PREFIXED_STYLES,
    SCALAR_OR_ARRAY_TYPES,
    SCALAR_TYPES,
)
from dmr.openapi.breaking.media_types import media_type_changes
from dmr.openapi.breaking.messages import dumped_json


def is_required(node: Node) -> bool:
    """Whether the parameter, header or request body is required."""
    return node.spec.get('required') is True


def _requirement_change(
    old: Parameter | None,
    new: Parameter,
) -> str | None:
    if not is_required(new.node):
        return None
    if old is None:
        return f'required {new.label} added'
    if is_required(old.node):
        return None
    return f'{new.label} became required'


def _is_withdrawn(
    old: Parameter,
    new: Parameter,
    keyword: Literal['allowReserved', 'allowEmptyValue'],
) -> bool:
    return (
        old.node.spec.get(keyword) is True
        and new.node.spec.get(keyword) is not True
    )


def _style_message(old: Parameter, new: Parameter) -> str | None:
    if old.style != new.style:
        return f'{new.label} style changed from "{old.style}" to "{new.style}"'
    if old.is_exploded != new.is_exploded:
        return (
            f'{new.label} "explode" changed '
            f'from {dumped_json(old.is_exploded)} '
            f'to {dumped_json(new.is_exploded)}'
        )
    return None


def _style_changes(
    old: Parameter,
    new: Parameter,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    """Most styles only affect arrays and objects."""
    message = _style_message(old, new)
    if message is None:
        return
    level: Level | None = 'breaking'
    if old.style == new.style or not PREFIXED_STYLES.intersection((
        old.style,
        new.style,
    )):
        level = schemas.structured_level(old.node, _unaffected_types(old, new))
    if level is not None:
        yield Finding(location=new.node.pointer, message=message, level=level)


def _unaffected_types(old: Parameter, new: Parameter) -> frozenset[str]:
    if old.style == new.style == 'simple':
        return SCALAR_OR_ARRAY_TYPES
    return SCALAR_TYPES


def _serialization_changes(
    old: Parameter,
    new: Parameter,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    yield from _style_changes(old, new, schemas)
    location = new.node.pointer
    if _is_withdrawn(old, new, 'allowReserved'):
        yield Finding(
            location=location,
            message=f'{new.label} no longer allows reserved characters',
        )
    if _is_withdrawn(old, new, 'allowEmptyValue'):
        yield Finding(
            location=location,
            message=f'{new.label} no longer allows empty values',
        )


def _shared_parameter_changes(
    old: Parameter,
    new: Parameter,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    yield from _serialization_changes(old, new, schemas)
    yield from schemas.findings(old.node, new.node, 'request')
    yield from encoded_changes(old.node, new.node, 'request', schemas)


def parameter_changes(
    old: dict[ParameterKey, Parameter],
    new: dict[ParameterKey, Parameter],
    schemas: 'Schemas',
) -> Iterator[Finding]:
    """Changes in the parameters of an operation."""
    for key, new_parameter in new.items():
        old_parameter = old.get(key)
        message = _requirement_change(old_parameter, new_parameter)
        if message is not None:
            yield Finding(
                location=new_parameter.node.pointer,
                message=message,
            )
        if old_parameter is not None:
            yield from _shared_parameter_changes(
                old_parameter,
                new_parameter,
                schemas,
            )
    for key, removed in old.items():
        if key not in new:
            yield Finding(
                location=removed.node.pointer,
                message=f'{removed.label} removed',
            )


def encoded_changes(
    old: Node,
    new: Node,
    direction: Direction,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    """Changes of a parameter or a header that both sides describe as media."""
    old_content = old.child(MEDIA_TYPES)
    new_content = new.child(MEDIA_TYPES)
    if old_content.exists and new_content.exists:
        yield from media_type_changes(
            old_content,
            new_content,
            direction,
            schemas,
        )
