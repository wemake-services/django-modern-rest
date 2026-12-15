"""Objects that accept undeclared properties with any value."""

from collections.abc import Set

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import (
    ADDITIONAL_PROPERTIES,
    ANNOTATIONS,
    OWN_PROPERTIES,
    PROPERTIES,
    REQUIRED,
)
from dmr.openapi.breaking.pointers import is_list, is_object


def declared_only_by(declaring: Node, other: Node) -> frozenset[str]:
    """Objects that share no property are different objects."""
    if not (_is_open_object(declaring.spec) and _is_open_object(other.spec)):
        return frozenset()
    declared = declaring.child(PROPERTIES).spec.keys()
    known = other.child(PROPERTIES).spec.keys()
    if known and not known & declared:
        return frozenset()
    required = other.spec.get(REQUIRED)
    return frozenset(declared - known).difference(
        map(str, required if is_list(required) else ()),
    )


def hides_properties(declaring: Node, other: Node) -> bool:
    """Whether other keywords can also describe a property one side lacks."""
    declared = declaring.child(PROPERTIES).spec.keys()
    return bool(declared - other.child(PROPERTIES).spec.keys()) and not (
        _is_plain_object(declaring.spec) and _is_plain_object(other.spec)
    )


def has_only(schema: JsonObject, keywords: Set[str]) -> bool:
    """Whether nothing else limits the value: extensions do not."""
    return all(
        keyword in keywords
        or keyword in ANNOTATIONS
        or keyword.startswith('x-')
        for keyword in schema
    )


def _is_open_object(schema: JsonObject) -> bool:
    undeclared = schema.get(ADDITIONAL_PROPERTIES, True)
    return _is_plain_object(schema) and (
        undeclared is True or (is_object(undeclared) and not undeclared)
    )


def _is_plain_object(schema: JsonObject) -> bool:
    return schema.get('type') == 'object' and has_only(schema, OWN_PROPERTIES)
