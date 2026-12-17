"""Comparison of old and new schemas."""

import dataclasses
from collections.abc import Iterator
from typing import Final, TypeAlias, final

import jsonschema_rs

from dmr.openapi.breaking.changes import Direction, Level
from dmr.openapi.breaking.declared import OneSidedProperties
from dmr.openapi.breaking.documents import Node, uri
from dmr.openapi.breaking.engine import (
    NEW_URI,
    OLD_URI,
    Engine,
    schema_registry,
)
from dmr.openapi.breaking.keywords import SCHEMA_KEYWORDS
from dmr.openapi.breaking.open_objects import reference_target
from dmr.openapi.breaking.removed import RemovedProperties
from dmr.openapi.breaking.report import Finding
from dmr.openapi.breaking.schemas import is_unchanged
from dmr.openapi.mappers.schema_normalization import DumpedSchema

_NARROWED: Final = 'some values are no longer accepted'
_WIDENED: Final = 'new values may now be returned'
_UNKNOWN: Final = 'schema changed, compatibility unknown'


# Absolute references to the old and the new schema, and the direction:
_ComparedKey: TypeAlias = tuple[str, str, Direction]


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Compared:
    """Schemas that differ, compared before anything is removed."""

    old: Node
    new: Node
    is_covered: bool | None
    # Nothing when the schemas differ where they cannot be paired:
    one_sided: OneSidedProperties | None


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Decided:
    """What is known once one-sided properties are out of both documents."""

    is_covered: bool | None
    is_paired: bool


@final
@dataclasses.dataclass(slots=True)
class SchemaComparison:
    """Compares JSON Schemas of two documents as sets of values they accept.

    All schemas are compared first: properties that only one side declares
    are then removed from one copy of both documents for all of them.
    A schema that several bodies refer to is compared once.
    """

    _old: DumpedSchema
    _new: DumpedSchema
    # Compares schemas of both documents:
    _engine: Engine
    _compared: dict[_ComparedKey, _Compared] = dataclasses.field(
        init=False,
        default_factory=dict[_ComparedKey, _Compared],
    )
    _decided: dict[_ComparedKey, _Decided] | None = dataclasses.field(
        init=False,
        default=None,
    )

    def compare(
        self,
        old_owner: Node,
        new_owner: Node,
        direction: Direction,
    ) -> None:
        """Compare each schema both owners have, as the schemas are written."""
        for old, new, _ in _schemas(old_owner, new_owner):
            key = (uri(old), uri(new), direction)
            if key not in self._compared and not is_unchanged(old, new):
                self._compared[key] = self._compare(old, new, direction)

    def findings(
        self,
        old_owner: Node,
        new_owner: Node,
        direction: Direction,
    ) -> Iterator[Finding]:
        """A finding for each compared schema that may break clients."""
        decided = self._decide() if self._decided is None else self._decided
        for old, new, location in _schemas(old_owner, new_owner):
            found = decided.get((uri(old), uri(new), direction))
            if found is not None:
                yield from _findings(found, location, direction)

    def _compare(self, old: Node, new: Node, direction: Direction) -> _Compared:
        verdict = self._engine.is_covered(old, new, direction)
        one_sided = OneSidedProperties()
        return _Compared(
            old=old,
            new=new,
            is_covered=verdict,
            one_sided=(
                one_sided
                if not verdict and one_sided.collect(old, new)
                else None
            ),
        )

    def _decide(self) -> dict[_ComparedKey, _Decided]:
        removed = RemovedProperties(
            found.one_sided
            for found in self._compared.values()
            if found.one_sided is not None
        )
        trimmed = self._engine
        if removed:
            trimmed = Engine(
                schema_registry(
                    removed.without(self._old, OLD_URI),
                    removed.without(self._new, NEW_URI),
                ),
            )
        self._decided = {
            key: _decided(found, removed, trimmed, key[2])
            for key, found in self._compared.items()
        }
        return self._decided


def _schemas(
    old_owner: Node,
    new_owner: Node,
) -> Iterator[tuple[Node, Node, str]]:
    """Schemas both owners have, and where the new one is written.

    A schema that only refers to another one is compared as that one.
    """
    for keyword in SCHEMA_KEYWORDS:
        if keyword in old_owner.spec and keyword in new_owner.spec:
            written = new_owner.child(keyword)
            yield (
                _target(old_owner.child(keyword)),
                _target(written),
                written.pointer,
            )


def _target(schema: Node) -> Node:
    """A reference that leads nowhere is compared as it is written."""
    try:
        return reference_target(schema)
    except jsonschema_rs.ReferencingError:
        return schema


def _decided(
    found: _Compared,
    removed: RemovedProperties,
    trimmed: Engine,
    direction: Direction,
) -> _Decided:
    if found.one_sided and removed.allows(found.one_sided):
        return _Decided(
            is_covered=trimmed.is_covered(found.old, found.new, direction),
            is_paired=True,
        )
    return _Decided(
        is_covered=found.is_covered,
        # Paired with nothing to remove:
        is_paired=found.one_sided is not None and not found.one_sided,
    )


def _findings(
    found: _Decided,
    location: str,
    direction: Direction,
) -> Iterator[Finding]:
    if found.is_covered is None:
        yield Finding(
            location=location,
            message=_UNKNOWN,
            level=Level.unknown,
        )
    elif not found.is_covered:
        yield Finding(
            location=location,
            message=_NARROWED if direction == 'request' else _WIDENED,
            level=Level.breaking if found.is_paired else Level.unknown,
        )
