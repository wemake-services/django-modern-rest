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
    is_covered,
    schema_registry,
)
from dmr.openapi.breaking.keywords import SCHEMA_KEYWORDS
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
    """Schemas that differ, compared as they are written."""

    old: Node
    new: Node
    is_covered: bool | None
    # Nothing when the schemas differ where they cannot be paired:
    one_sided: OneSidedProperties | None


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Trimmed:
    """Both documents without the properties only one side declares."""

    removed: RemovedProperties
    registry: jsonschema_rs.Registry


@final
@dataclasses.dataclass(slots=True)
class SchemaComparison:
    """Compares JSON Schemas of two documents as sets of values they accept.

    All schemas are compared first: properties that only one side declares
    are then removed from one copy of both documents for all of them.
    """

    _old: DumpedSchema
    _new: DumpedSchema
    # Holds both documents:
    _registry: jsonschema_rs.Registry
    _compared: dict[_ComparedKey, _Compared] = dataclasses.field(
        init=False,
        default_factory=dict[_ComparedKey, _Compared],
    )
    _trimmed: _Trimmed | None = dataclasses.field(init=False, default=None)

    def compare(
        self,
        old_owner: Node,
        new_owner: Node,
        direction: Direction,
    ) -> None:
        """Compare each schema both owners have, as the schemas are written."""
        for old, new in _schemas(old_owner, new_owner):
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
        trimmed = self._trimmed or self._trim()
        for old, new in _schemas(old_owner, new_owner):
            found = self._compared.get((uri(old), uri(new), direction))
            if found is not None:
                yield from _findings(found, trimmed, direction)

    def _compare(self, old: Node, new: Node, direction: Direction) -> _Compared:
        verdict = is_covered(self._registry, old, new, direction)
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

    def _trim(self) -> _Trimmed:
        removed = RemovedProperties(
            found.one_sided
            for found in self._compared.values()
            if found.one_sided is not None
        )
        self._trimmed = _Trimmed(
            removed=removed,
            registry=schema_registry(
                removed.without(self._old, OLD_URI),
                removed.without(self._new, NEW_URI),
            ),
        )
        return self._trimmed


def _schemas(old_owner: Node, new_owner: Node) -> Iterator[tuple[Node, Node]]:
    for keyword in SCHEMA_KEYWORDS:
        if keyword in old_owner.spec and keyword in new_owner.spec:
            yield old_owner.child(keyword), new_owner.child(keyword)


def _findings(
    found: _Compared,
    trimmed: _Trimmed,
    direction: Direction,
) -> Iterator[Finding]:
    verdict = found.is_covered
    is_paired = found.one_sided is not None
    if found.one_sided:
        is_paired = trimmed.removed.allows(found.one_sided)
        if is_paired:
            verdict = is_covered(
                trimmed.registry,
                found.old,
                found.new,
                direction,
            )
    if verdict is None:
        yield Finding(
            location=found.new.pointer,
            message=_UNKNOWN,
            level=Level.unknown,
        )
    elif not verdict:
        yield Finding(
            location=found.new.pointer,
            message=_NARROWED if direction == 'request' else _WIDENED,
            level=Level.breaking if is_paired else Level.unknown,
        )
