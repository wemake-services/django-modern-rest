"""Levels of schema changes."""

import contextlib
import dataclasses
from collections.abc import Iterator
from typing import final

import jsonschema_rs

from dmr.openapi.breaking.changes import Direction, JsonObject, Level
from dmr.openapi.breaking.documents import ComparedKey, Node, PairKey, uri
from dmr.openapi.breaking.engine import DRAFT, Containment, Satisfiability
from dmr.openapi.breaking.keywords import (
    ALL_OF,
    EACH_ITEM,
    PREFIX_ITEMS,
    PROPERTIES,
    REFERENCE,
    REQUIRED,
)
from dmr.openapi.breaking.messages import (
    DIRECTION_MESSAGES,
    defined,
    object_limits,
    schema_subject,
)
from dmr.openapi.breaking.pointers import as_list, is_object
from dmr.openapi.breaking.schemas import (
    Differences,
    SchemaPair,
    canonicalize_inline,
    reference_target,
    replacement_message,
)


def _compared(pair: SchemaPair, direction: Direction) -> ComparedKey:
    return ComparedKey(direction=direction, pair=pair.key)


@final
class Levels:
    """Compares JSON Schemas as sets of values they accept."""

    __slots__ = ('_canonical', '_levels', '_registry')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        """Compare schemas that references in the registry can reach."""
        self._registry = registry
        self._levels: dict[ComparedKey, Level | None] = {}
        self._canonical: dict[str, jsonschema_rs.CanonicalSchema] = {}

    def level(self, pair: SchemaPair, direction: Direction) -> Level | None:
        """The level of the change between the two schemas."""
        compared = _compared(pair, direction)
        if compared not in self._levels:
            self._levels[compared] = self._level(pair, direction)
        return self._levels[compared]

    def nested_level(
        self,
        nested: SchemaPair,
        level: Level,
        direction: Direction,
        *,
        is_only: bool,
    ) -> Level:
        """Unknown for one of several nested schemas with a different level."""
        if is_only or self.level(nested, direction) == level:
            return level
        return 'unknown'

    def canonicalize(self, schema: Node) -> jsonschema_rs.CanonicalSchema:
        """The canonical form of the schema."""
        reference = uri(schema)
        if reference not in self._canonical:
            self._canonical[reference] = jsonschema_rs.canonicalize(
                {REFERENCE: reference},
                registry=self._registry,
                draft=DRAFT,
                validate_formats=True,
            )
        return self._canonical[reference]

    def message(
        self,
        pair: SchemaPair,
        level: Level,
        direction: Direction,
    ) -> str:
        """Says what exactly changed when the change is simple."""
        replaced = replacement_message(pair)
        if level == 'unknown':
            changed = replaced or 'schema changed'
            return f'{changed}, compatibility unknown'
        explained = None
        with contextlib.suppress(jsonschema_rs.canonical.CanonicalizationError):
            explained = self._explained(pair, direction)
        return explained or replaced or DIRECTION_MESSAGES[direction]

    def _explained(
        self,
        pair: SchemaPair,
        direction: Direction,
    ) -> str | None:
        """Requests lose accepted values, responses gain returned ones."""
        wider, narrower = (
            (pair.old, pair.new)
            if direction == 'request'
            else (pair.new, pair.old)
        )
        accepted = self.canonicalize(wider)
        remaining = self.canonicalize(narrower)
        subject = schema_subject(
            defined(accepted.subtract(remaining)),
            defined(accepted),
        )
        if subject is not None:
            return subject.message(direction)
        return next(
            (
                limit.messages[direction]
                for limit in object_limits(
                    reference_target(wider),
                    reference_target(narrower),
                )
                if _is_limited_to(
                    accepted,
                    remaining,
                    _canonical_limit(limit.schema, self._registry),
                )
            ),
            None,
        )

    def _level(self, pair: SchemaPair, direction: Direction) -> Level | None:
        try:
            containment = _containment(
                self.canonicalize(pair.old),
                self.canonicalize(pair.new),
                direction,
            )
        except jsonschema_rs.canonical.CanonicalizationError:
            return 'unknown'
        return _as_level(containment)


def _canonical_limit(
    limit: JsonObject,
    registry: jsonschema_rs.Registry,
) -> jsonschema_rs.CanonicalSchema:
    return jsonschema_rs.canonicalize(
        limit,
        registry=registry,
        draft=DRAFT,
        validate_formats=True,
    )


def _is_limited_to(
    accepted: jsonschema_rs.CanonicalSchema,
    remaining: jsonschema_rs.CanonicalSchema,
    limit: jsonschema_rs.CanonicalSchema,
) -> bool:
    """Whether some values satisfy the limit and all of them remain."""
    limited = accepted.intersect(limit)
    if limited.satisfiability() == Satisfiability.NO:
        return False
    return remaining.covers(limited) == Containment.YES


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Step:
    """A property or the items a nested schema describes."""

    property_name: str | None = None

    def holding(self, nested: JsonObject) -> JsonObject:
        """Values that hold a nested value at this step."""
        if self.property_name is None:
            return {'type': 'array', 'minItems': 1, EACH_ITEM: nested}
        return {
            'type': 'object',
            REQUIRED: [self.property_name],
            PROPERTIES: {self.property_name: nested},
        }

    def within(self, pair: SchemaPair) -> SchemaPair:
        if self.property_name is None:
            return SchemaPair(
                old=pair.old.child(EACH_ITEM),
                new=pair.new.child(EACH_ITEM),
            )
        return SchemaPair(
            old=pair.old.child(PROPERTIES).child(self.property_name),
            new=pair.new.child(PROPERTIES).child(self.property_name),
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Reached:
    pair: SchemaPair
    steps: list[_Step]

    def nested(self) -> Iterator['_Reached']:
        """Schemas of the properties and items both sides describe."""
        steps = [
            _Step(property_name=name) for name in self.pair.shared_properties
        ]
        if EACH_ITEM in self.pair.shared_keywords and not (
            self.pair.old.elements(PREFIX_ITEMS)
            or self.pair.new.elements(PREFIX_ITEMS)
        ):
            steps.append(_Step())
        for step in steps:
            yield _Reached(
                pair=step.within(self.pair),
                steps=[*self.steps, step],
            )

    def alternatives(self) -> Iterator['_Reached']:
        """Alternatives both sides refer to, reached by the same steps."""
        for alternative in self.pair.shared_alternatives:
            yield _Reached(pair=alternative, steps=self.steps)


def _steps_to(
    enclosing: SchemaPair,
    nested: PairKey,
    *,
    through_alternatives: bool,
) -> list[_Step] | None:
    """Properties and items that lead to the schema on both sides.

    A value has to match the schema of each property and item it holds,
    and may match another alternative instead of the one it is in.
    """
    pending = [_Reached(pair=enclosing, steps=[])]
    seen: set[PairKey] = set()
    while pending:
        reached = pending.pop()
        pair = SchemaPair(
            old=reference_target(reached.pair.old),
            new=reference_target(reached.pair.new),
        )
        if pair.key == nested:
            return reached.steps
        if pair.key not in seen:
            seen.add(pair.key)
            found = _Reached(pair=pair, steps=reached.steps)
            pending.extend(found.nested())
            if through_alternatives:
                pending.extend(found.alternatives())
    return None


@final
class BreakingValues:
    """Finds values that show a nested change breaks the enclosing schema."""

    __slots__ = ('_levels', '_registry')

    def __init__(
        self,
        registry: jsonschema_rs.Registry,
        levels: Levels,
    ) -> None:
        """Look for values with the given comparison of schemas."""
        self._registry = registry
        self._levels = levels

    def level(
        self,
        enclosing: SchemaPair,
        nested: SchemaPair,
        level: Level,
        direction: Direction,
    ) -> Level:
        """Breaking when a value the nested schema loses is lost here too."""
        if (
            level != 'unknown'
            or self._levels.level(nested, direction) != 'breaking'
        ):
            return level
        steps = _steps_to(enclosing, nested.key, through_alternatives=False)
        if steps is None:
            return level
        if direction == 'response':
            enclosing = SchemaPair(old=enclosing.new, new=enclosing.old)
            nested = SchemaPair(old=nested.new, new=nested.old)
        try:
            taken = self._taken(enclosing, nested, steps)
        except ValueError:
            return level
        if taken.satisfiability() == Satisfiability.YES:
            return 'breaking'
        return level

    def losing(
        self,
        enclosing: SchemaPair,
        nested_pairs: list[SchemaPair],
        level: Level,
        direction: Direction,
    ) -> list[SchemaPair]:
        """Nested pairs whose lost values the enclosing schema loses too."""
        if level != 'breaking' or len(nested_pairs) == 1:
            return nested_pairs
        return [
            nested
            for nested in nested_pairs
            if not self._is_still_accepted(enclosing, nested, direction)
        ] or nested_pairs

    def _is_still_accepted(
        self,
        enclosing: SchemaPair,
        nested: SchemaPair,
        direction: Direction,
    ) -> bool:
        """Whether every value the nested schema loses is still accepted."""
        steps = _steps_to(enclosing, nested.key, through_alternatives=True)
        if steps is None:
            return False
        if direction == 'response':
            enclosing = SchemaPair(old=enclosing.new, new=enclosing.old)
            nested = SchemaPair(old=nested.new, new=nested.old)
        lost = None
        with contextlib.suppress(ValueError):
            lost = self._taken(enclosing, nested, steps).subtract(
                self._levels.canonicalize(enclosing.new),
            )
        return lost is not None and lost.satisfiability() == Satisfiability.NO

    def _taken(
        self,
        enclosing: SchemaPair,
        nested: SchemaPair,
        steps: list[_Step],
    ) -> jsonschema_rs.CanonicalSchema:
        """Old values that hold a value only the old nested schema accepts."""
        holding_lost: JsonObject = {
            ALL_OF: [
                {REFERENCE: uri(nested.old)},
                {'not': {REFERENCE: uri(nested.new)}},
            ],
        }
        for step in reversed(steps):
            holding_lost = step.holding(holding_lost)
        return self._levels.canonicalize(enclosing.old).intersect(
            _canonical_limit(holding_lost, self._registry),
        )


@final
class StrippedSchemas:
    """Compares schemas without what both sides have nested in them."""

    __slots__ = ('_compatible', '_differences', '_registry')

    def __init__(
        self,
        registry: jsonschema_rs.Registry,
        differences: Differences,
    ) -> None:
        """Compare schemas where the given differences are found."""
        self._registry = registry
        self._differences = differences
        self._compatible: dict[ComparedKey, bool] = {}

    def is_compatible(self, pair: SchemaPair, direction: Direction) -> bool:
        """Whether the schemas are compatible apart from shared nested ones."""
        compared = _compared(pair, direction)
        if compared not in self._compatible:
            self._compatible[compared] = self._is_compatible(pair, direction)
        return self._compatible[compared]

    def _is_compatible(self, pair: SchemaPair, direction: Direction) -> bool:
        alternatives = self._differences.shared_alternatives(pair)
        old_stripped = _stripped(
            pair.old,
            pair,
            [alternative.old for alternative in alternatives],
        )
        new_stripped = _stripped(
            pair.new,
            pair,
            [alternative.new for alternative in alternatives],
        )
        if self._differences.unchanged.includes(old_stripped, new_stripped):
            return True
        try:
            containment = _containment(
                canonicalize_inline(old_stripped, self._registry),
                canonicalize_inline(new_stripped, self._registry),
                direction,
            )
        except ValueError:
            return False
        return containment == Containment.YES


def _as_level(
    containment: (
        jsonschema_rs.canonical.Containment
        | jsonschema_rs.canonical.UnknownContainmentReason
    ),
) -> Level | None:
    if containment == Containment.YES:
        return None
    return 'breaking' if containment == Containment.NO else 'unknown'


def _containment(
    old_accepted: jsonschema_rs.CanonicalSchema,
    new_accepted: jsonschema_rs.CanonicalSchema,
    direction: Direction,
) -> (
    jsonschema_rs.canonical.Containment
    | jsonschema_rs.canonical.UnknownContainmentReason
):
    """Requests must stay accepted, responses must stay expected."""
    if direction == 'request':
        return new_accepted.covers(old_accepted)
    return old_accepted.covers(new_accepted)


def _stripped(
    schema: Node,
    pair: SchemaPair,
    alternatives: list[Node],
) -> Node:
    """Nested schemas that both sides have accept anything here.

    Alternatives that both sides have accept nothing.
    """
    stripped = {
        **_without_alternatives(schema.spec, alternatives),
        **{keyword: {} for keyword in pair.shared_keywords},
    }
    if pair.shared_prefix_items:
        stripped[PREFIX_ITEMS] = [{} for _ in pair.shared_prefix_items]
    properties = stripped.get(PROPERTIES)
    if is_object(properties):
        stripped[PROPERTIES] = {
            **properties,
            **{name: {} for name in pair.shared_properties},
        }
    return dataclasses.replace(schema, spec=stripped)


def _without_alternatives(
    schema: JsonObject,
    alternatives: list[Node],
) -> JsonObject:
    stripped = dict(schema)
    for alternative in alternatives:
        *_, keyword, index = alternative.pointer.split('/')
        offered = list(as_list(stripped[keyword]))
        offered[int(index)] = {'not': {}}
        stripped[keyword] = offered
    return stripped
