"""Comparison of old and new schemas."""

from collections.abc import Iterator
from typing import TypeAlias, final

import jsonschema_rs

from dmr.openapi.breaking.changes import Direction, Level
from dmr.openapi.breaking.declared import ComparedSchemas, OwnDeclarations
from dmr.openapi.breaking.documents import Finding, Node, PairKey
from dmr.openapi.breaking.engine import STRUCTURED_LEVELS
from dmr.openapi.breaking.keywords import MAX_COMPARED
from dmr.openapi.breaking.levels import BreakingValues, Levels, StrippedSchemas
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
        '_breaking_values',
        '_declarations',
        '_differences',
        '_levels',
        '_stripped',
    )

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        """Compare schemas that references in the registry can reach."""
        self._declarations = OwnDeclarations()
        self._differences = Differences(registry)
        self._levels = Levels(registry)
        self._stripped = StrippedSchemas(registry, self._differences)
        self._breaking_values = BreakingValues(registry, self._levels)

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
            nested_pairs = self._breaking_values.losing(
                pair,
                self._explaining(pair, direction),
                level,
                direction,
            )
            for nested_pair in nested_pairs:
                nested_level = self._breaking_values.level(
                    pair,
                    nested_pair,
                    self._levels.nested_level(
                        nested_pair,
                        level,
                        direction,
                        is_only=len(nested_pairs) == 1,
                    ),
                    direction,
                )
                yield Finding(
                    location=nested_pair.new.pointer,
                    message=self._levels.message(
                        nested_pair,
                        nested_level,
                        direction,
                    ),
                    level=nested_level,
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
        nested_pairs = self._located(pair, direction, located)
        if nested_pairs or self._declarations.explain(located):
            return nested_pairs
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
            located[pair.key] = self._nested_pairs(pair, direction, located)
        return located[pair.key]

    def _nested_pairs(
        self,
        pair: SchemaPair,
        direction: Direction,
        located: dict[PairKey, list[SchemaPair]],
    ) -> list[SchemaPair]:
        if len(located) > MAX_COMPARED or not self._stripped.is_compatible(
            pair,
            direction,
        ):
            return [pair]
        nested_pairs = {
            nested_pair.key: nested_pair
            for nested in self._differences.nested(pair)
            if not self._is_covered(nested, direction)
            for nested_pair in self._located(nested, direction, located)
        }
        if len(nested_pairs) > 1 and not any(
            self._levels.level(nested_pair, direction) == 'breaking'
            for nested_pair in nested_pairs.values()
        ):
            return [pair]
        return list(nested_pairs.values())

    def _is_covered(self, written: SchemaPair, direction: Direction) -> bool:
        """Compatible where the schemas differ, or as they are written."""
        resolved = self._differences.resolved(written)
        return (
            self._levels.level(resolved, direction) is None
            or self._levels.level(written, direction) is None
        )


Schemas: TypeAlias = 'SchemaComparison | ComparedSchemas'
