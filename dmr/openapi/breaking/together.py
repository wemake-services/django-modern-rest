"""Schemas of two compared schemas that ``allOf`` applies to one value."""

from collections.abc import Set
from itertools import chain
from typing import Final, TypeAlias

from dmr.openapi.breaking.alternatives import MatchedSchemas
from dmr.openapi.breaking.documents import Node, uri
from dmr.openapi.breaking.keywords import (
    ALL_OF,
    REFERENCE,
    REQUIRED,
)
from dmr.openapi.breaking.open_objects import (
    declared_properties,
    has_only,
    is_open_object,
    reference_target,
)
from dmr.openapi.breaking.pointers import as_list

_Pair: TypeAlias = tuple[Node, Node]

_NOT_MATCHED: Final = MatchedSchemas(pairs=[], unpaired=[], is_complete=False)


def match_applied_together(old: Node, new: Node) -> MatchedSchemas | None:
    """Nothing unless all schemas applied together are open objects.

    A schema without ``allOf`` is the only schema of its side.
    """
    old_listed = _listed(old)
    new_listed = _listed(new)
    if not (old_listed or new_listed):
        return None
    sides = (old_listed or [old], new_listed or [new])
    targets = map(reference_target, chain(*sides))
    if not all(is_open_object(found.spec) for found in targets):
        return None
    pairs = _counterparts(*sides)
    if pairs is None or _mention_same_property(pairs):
        return _NOT_MATCHED
    return MatchedSchemas(pairs=pairs, unpaired=[], is_complete=True)


def _listed(schema: Node) -> list[Node]:
    """Schemas that alone limit the values of the schema."""
    if has_only(schema.spec, {ALL_OF}):
        return schema.elements(ALL_OF)
    return []


def _counterparts(old: list[Node], new: list[Node]) -> list[_Pair] | None:
    """Schemas are told apart by their references: nothing if some are not."""
    references = {found.text(REFERENCE): found for found in new}
    references.pop(None, None)
    pairs = [
        (found, references[found.text(REFERENCE)])
        for found in old
        if found.text(REFERENCE) in references
    ]
    old_alone = _without(old, references.keys())
    new_alone = _without(new, {found.text(REFERENCE) for found, _ in pairs})
    if len(old_alone) == len(new_alone) == 1:
        return [*pairs, (old_alone[0], new_alone[0])]
    return None if old_alone or new_alone else pairs


def _without(schemas: list[Node], references: Set[str | None]) -> list[Node]:
    return [
        found for found in schemas if found.text(REFERENCE) not in references
    ]


def _mention_same_property(pairs: list[_Pair]) -> bool:
    """Whether schemas that are not counterparts describe the same property."""
    targets = (tuple(map(reference_target, pair)) for pair in pairs)
    listed_once = {tuple(map(uri, pair)): pair for pair in targets}
    mentioned = [
        name for pair in listed_once.values() for name in _mentioned(pair)
    ]
    return len(mentioned) != len(set(mentioned))


def _mentioned(schemas: tuple[Node, ...]) -> set[str]:
    """Names of the properties that the schemas declare or require."""
    names: set[str] = set()
    for schema in schemas:
        required = as_list(schema.spec.get(REQUIRED))
        names.update(declared_properties(schema))
        names.update(name for name in required if isinstance(name, str))
    return names
