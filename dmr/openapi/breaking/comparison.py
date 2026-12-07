"""Comparison of old and new schemas."""

from collections.abc import Iterator
from typing import TypeAlias, final

import jsonschema_rs

from dmr.openapi.breaking.changes import Direction, Level
from dmr.openapi.breaking.declared import ComparedSchemas, OwnDeclarations
from dmr.openapi.breaking.documents import Finding, Node, PairKey
from dmr.openapi.breaking.engine import STRUCTURED_LEVELS
from dmr.openapi.breaking.keywords import MAX_COMPARED
from dmr.openapi.breaking.levels import Levels, Rests, Witnesses
from dmr.openapi.breaking.schemas import (
    Differences,
    SchemaPair,
    declares_only,
    of_types,
    reference_target,
    schema_pairs,
)


@final
class SchemaComparison:
    """Finds where JSON Schemas stopped being compatible."""

    __slots__ = (
        '_declarations',
        '_differences',
        '_levels',
        '_rests',
        '_witnesses',
    )

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        """Compare schemas that references in the registry can reach."""
        self._declarations = OwnDeclarations()
        self._differences = Differences(registry)
        self._levels = Levels(registry)
        self._rests = Rests(registry, self._differences)
        self._witnesses = Witnesses(registry, self._levels)

    def findings(
        self,
        old_owner: Node,
        new_owner: Node,
        direction: Direction,
    ) -> Iterator[Finding]:
        """A finding with its own level for each nested schema that differs."""
        for pair in schema_pairs(old_owner, new_owner):
            if self._differences.unchanged.includes(pair.old, pair.new):
                continue
            level = self._levels.level(pair, direction)
            if level is None:
                continue
            causes = self._witnesses.losing(
                pair,
                self._explaining(pair, direction),
                level,
                direction,
            )
            for cause in causes:
                cause_level = self._witnesses.level(
                    pair,
                    cause,
                    self._levels.cause_level(
                        cause,
                        level,
                        direction,
                        is_only=len(causes) == 1,
                    ),
                    direction,
                )
                yield Finding(
                    location=cause.new.pointer,
                    message=self._levels.message(cause, cause_level, direction),
                    level=cause_level,
                )

    def structured_level(
        self,
        owner: Node,
        unaffected: frozenset[str],
    ) -> Level | None:
        """Level of a change in how values of other types are serialized."""
        schema = owner.child('schema')
        try:
            containment = of_types(unaffected).covers(
                self._levels.canonicalize(schema),
            )
        except jsonschema_rs.canonical.CanonicalizationError:
            if declares_only(reference_target(schema), unaffected):
                return None
            return 'unknown'
        return STRUCTURED_LEVELS[containment]

    def _explaining(
        self,
        pair: SchemaPair,
        direction: Direction,
    ) -> list[SchemaPair]:
        """Nested schemas that differ, or the schema itself without them."""
        located: dict[PairKey, list[SchemaPair]] = {}
        causes = self._located(pair, direction, located)
        if causes or self._declarations.explain(located):
            return causes
        return [self._differences.resolved(pair)]

    def _located(
        self,
        written: SchemaPair,
        direction: Direction,
        located: dict[PairKey, list[SchemaPair]],
    ) -> list[SchemaPair]:
        """The most nested schemas that explain the change.

        Nothing when the schema only leads back to one that is being located.
        """
        pair = self._declarations.shared(self._differences.resolved(written))
        if pair.key not in located:
            located[pair.key] = []
            located[pair.key] = self._causes(pair, direction, located)
        return located[pair.key]

    def _causes(
        self,
        pair: SchemaPair,
        direction: Direction,
        located: dict[PairKey, list[SchemaPair]],
    ) -> list[SchemaPair]:
        if len(located) > MAX_COMPARED or not self._rests.is_kept(
            pair,
            direction,
        ):
            return [pair]
        causes = {
            cause.key: cause
            for nested in self._differences.nested(pair)
            if not self._is_covered(nested, direction)
            for cause in self._located(nested, direction, located)
        }
        if len(causes) > 1 and not any(
            self._levels.level(cause, direction) == 'breaking'
            for cause in causes.values()
        ):
            return [pair]
        return list(causes.values())

    def _is_covered(self, written: SchemaPair, direction: Direction) -> bool:
        """Compatible where the schemas differ, or as they are written."""
        resolved = self._differences.resolved(written)
        return (
            self._levels.level(resolved, direction) is None
            or self._levels.level(written, direction) is None
        )


Schemas: TypeAlias = 'SchemaComparison | ComparedSchemas'
