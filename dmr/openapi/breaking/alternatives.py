"""Schemas listed under ``anyOf`` or ``oneOf`` of two compared schemas."""

import dataclasses
from typing import final

from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import (
    ALTERNATIVES,
    REFERENCE,
)
from dmr.openapi.breaking.open_objects import has_only, reference_target


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class MatchedSchemas:
    """Schemas two compared schemas list, each paired with its counterpart."""

    pairs: list[tuple[Node, Node]]
    # Schemas without a counterpart:
    unpaired: list[Node]
    # Whether every schema with a counterpart is paired with it:
    is_complete: bool


def match_alternatives(old: Node, new: Node) -> MatchedSchemas | None:
    """Nothing when neither schema lists alternatives.

    A schema that lists none is the only alternative of its side.
    """
    old_listed = _listed(old)
    new_listed = _listed(new)
    if not (old_listed or new_listed):
        return None
    return _matched(
        _by_type(old_listed or [old]),
        _by_type(new_listed or [new]),
    )


def _matched(
    old_types: dict[str | None, list[Node]],
    new_types: dict[str | None, list[Node]],
) -> MatchedSchemas:
    types = old_types.keys() | new_types.keys()
    matched = [
        _match(old_types.get(schema_type, []), new_types.get(schema_type, []))
        for schema_type in types
    ]
    return MatchedSchemas(
        pairs=[pair for found in matched for pair in found.pairs],
        unpaired=[schema for found in matched for schema in found.unpaired],
        is_complete=None not in types
        and all(found.is_complete for found in matched),
    )


def _listed(schema: Node) -> list[Node]:
    """Alternatives of a schema that limits values with nothing else."""
    keywords = [keyword for keyword in ALTERNATIVES if keyword in schema.spec]
    if len(keywords) == 1 and has_only(schema.spec, set(keywords)):
        return schema.elements(keywords[0])
    return []


def _by_type(alternatives: list[Node]) -> dict[str | None, list[Node]]:
    by_type: dict[str | None, list[Node]] = {}
    for alternative in alternatives:
        schema_type = reference_target(alternative).text('type')
        by_type.setdefault(schema_type, []).append(alternative)
    return by_type


def _match(old: list[Node], new: list[Node]) -> MatchedSchemas:
    """Alternatives of one type are told apart by their references."""
    if len(old) == len(new) == 1:
        return MatchedSchemas(
            pairs=[(old[0], new[0])],
            unpaired=[],
            is_complete=True,
        )
    old_references = {found.text(REFERENCE): found for found in old}
    new_references = {found.text(REFERENCE): found for found in new}
    shared = (old_references.keys() & new_references.keys()) - {None}
    alone = [
        [found for found in side if found.text(REFERENCE) not in shared]
        for side in (old, new)
    ]
    return MatchedSchemas(
        pairs=[
            (old_references[reference], new_references[reference])
            for reference in shared
        ],
        unpaired=[*alone[0], *alone[1]],
        is_complete=not (alone[0] and alone[1]),
    )
