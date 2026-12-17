"""Schemas that the old and the new schema have at the same positions."""

import dataclasses
from collections.abc import Iterator, Set

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import (
    EACH_ITEM,
    PROPERTIES,
    REFERENCE_KEYWORDS,
)
from dmr.openapi.breaking.open_objects import declared_properties
from dmr.openapi.breaking.pointers import is_list, is_object
from dmr.openapi.breaking.schemas import is_unchanged


def at_same_positions(old: Node, new: Node) -> Iterator[tuple[Node, Node]]:
    """Schemas both sides have under the same property name or as items."""
    old_declared = old.child(PROPERTIES)
    new_declared = new.child(PROPERTIES)
    for name in old_declared.spec:
        if name in new_declared.spec:
            yield old_declared.child(name), new_declared.child(name)
    if EACH_ITEM in _paired_keywords(old, new):
        yield old.child(EACH_ITEM), new.child(EACH_ITEM)


def unpaired_part(schema: Node, other: Node, one_sided: Set[str]) -> Node:
    """Keywords and properties that the other schema has nothing against.

    One-sided properties are those only the schema declares.
    """
    paired = _paired_keywords(schema, other)
    known = declared_properties(other)
    return Node(
        spec={
            **{
                keyword: found
                for keyword, found in schema.spec.items()
                if keyword not in paired
            },
            PROPERTIES: {
                name: found
                for name, found in declared_properties(schema).items()
                if name not in known and name not in one_sided
            },
        },
        pointer=schema.pointer,
        resolver=schema.resolver,
    )


def differ_in_nested_schemas(old: Node, new: Node) -> bool:
    """Whether a part that is not compared position by position changed."""
    return any(
        _hides_change(old, new, keyword)
        for keyword in (old.spec.keys() | new.spec.keys())
        - _paired_keywords(old, new)
    ) or any(
        not (is_object(old_schema) and is_object(new_schema))
        and old_schema != new_schema
        for old_schema, new_schema in _same_names(old, new)
    )


def _same_names(old: Node, new: Node) -> Iterator[tuple[object, object]]:
    old_declared = declared_properties(old)
    new_declared = declared_properties(new)
    for name in old_declared.keys() & new_declared.keys():
        yield old_declared[name], new_declared[name]


def _paired_keywords(schema: Node, other: Node) -> set[str]:
    """Keywords whose schemas are compared one by one."""
    paired = {PROPERTIES}
    if is_object(schema.spec.get(EACH_ITEM)) and is_object(
        other.spec.get(EACH_ITEM),
    ):
        paired.add(EACH_ITEM)
    return paired


def _hides_change(old: Node, new: Node, keyword: str) -> bool:
    """Whether the keyword changed and holds schemas or leads to them."""
    old_part = _only(old.spec, keyword)
    new_part = _only(new.spec, keyword)
    return any(
        keyword in REFERENCE_KEYWORDS
        or is_object(found)
        or (
            is_list(found)
            and any(isinstance(nested, (dict, list)) for nested in found)
        )
        for found in (*old_part.values(), *new_part.values())
    ) and not is_unchanged(
        dataclasses.replace(old, spec=old_part),
        dataclasses.replace(new, spec=new_part),
    )


def _only(schema: JsonObject, keyword: str) -> JsonObject:
    return {keyword: schema[keyword]} if keyword in schema else {}
