"""Objects that accept undeclared properties with any value."""

from collections.abc import Set

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import (
    ADDITIONAL_PROPERTIES,
    ANNOTATIONS,
    OWN_PROPERTIES,
    PROPERTIES,
    REFERENCE,
    REQUIRED,
)
from dmr.openapi.breaking.pointers import as_object, is_list, is_object


def declared_only_by(declaring: Node, other: Node) -> frozenset[str]:
    """Objects that share no property are different objects."""
    if not (is_open_object(declaring.spec) and is_open_object(other.spec)):
        return frozenset()
    declared = declared_properties(declaring).keys()
    known = declared_properties(other).keys()
    if known and not known & declared:
        return frozenset()
    required = other.spec.get(REQUIRED)
    return frozenset(declared - known).difference(
        map(str, required if is_list(required) else ()),
    )


def declared_properties(schema: Node) -> JsonObject:
    """Schemas of the properties by name, nothing if none are declared."""
    return as_object(schema.spec.get(PROPERTIES))


def hides_properties(declaring: Node, other: Node) -> bool:
    """Whether other keywords can also describe a property one side lacks."""
    declared = declared_properties(declaring).keys()
    return bool(declared - declared_properties(other).keys()) and not (
        _is_plain_object(declaring.spec) and _is_plain_object(other.spec)
    )


def reference_target(schema: Node) -> Node:
    """Other keywords next to a reference apply together with its target."""
    seen: set[str] = set()
    while has_only(schema.spec, {REFERENCE}) and schema.pointer not in seen:
        seen.add(schema.pointer)
        schema = schema.followed()
    return schema


def has_only(schema: JsonObject, keywords: Set[str]) -> bool:
    """Whether nothing else limits the value: extensions do not."""
    return all(
        keyword in keywords
        or keyword in ANNOTATIONS
        or keyword.startswith('x-')
        for keyword in schema
    )


def is_open_object(schema: JsonObject) -> bool:
    """Whether undeclared properties are accepted with any value."""
    undeclared = schema.get(ADDITIONAL_PROPERTIES, True)
    return _is_plain_object(schema) and (
        undeclared is True or (is_object(undeclared) and not undeclared)
    )


def _is_plain_object(schema: JsonObject) -> bool:
    return schema.get('type') == 'object' and has_only(schema, OWN_PROPERTIES)
