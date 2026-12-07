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
    FIRST_ITEMS,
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
    canonicalize_rest,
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

    def cause_level(
        self,
        cause: SchemaPair,
        level: Level,
        direction: Direction,
        *,
        is_only: bool,
    ) -> Level:
        """Unknown for one of several nested schemas with a different level."""
        if is_only or self.level(cause, direction) == level:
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
        kept = self.canonicalize(narrower)
        subject = schema_subject(
            defined(accepted.subtract(kept)),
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
                    kept,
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
            containment = Containment.UNKNOWN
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
    kept: jsonschema_rs.CanonicalSchema,
    limit: jsonschema_rs.CanonicalSchema,
) -> bool:
    """Whether some values satisfy the limit and all of them are kept."""
    limited = accepted.intersect(limit)
    if limited.satisfiability() == Satisfiability.NO:
        return False
    return kept.covers(limited) == Containment.YES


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
            self.pair.old.elements(FIRST_ITEMS)
            or self.pair.new.elements(FIRST_ITEMS)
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
    whole: SchemaPair,
    cause: PairKey,
    *,
    through_alternatives: bool,
) -> list[_Step] | None:
    """Properties and items that lead to the schema on both sides.

    A value has to match the schema of each property and item it holds,
    and may match another alternative instead of the one it is in.
    """
    pending = [_Reached(pair=whole, steps=[])]
    seen: set[PairKey] = set()
    while pending:
        reached = pending.pop()
        pair = SchemaPair(
            old=reference_target(reached.pair.old),
            new=reference_target(reached.pair.new),
        )
        if pair.key == cause:
            return reached.steps
        if pair.key not in seen:
            seen.add(pair.key)
            found = _Reached(pair=pair, steps=reached.steps)
            pending.extend(found.nested())
            if through_alternatives:
                pending.extend(found.alternatives())
    return None


@final
class Witnesses:
    """Finds values that show a nested change breaks the whole schema."""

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
        whole: SchemaPair,
        cause: SchemaPair,
        level: Level,
        direction: Direction,
    ) -> Level:
        """Breaking when the whole schema loses a value the cause loses."""
        if (
            level != 'unknown'
            or self._levels.level(cause, direction) != 'breaking'
        ):
            return level
        steps = _steps_to(whole, cause.key, through_alternatives=False)
        if steps is None:
            return level
        if direction == 'response':
            whole = SchemaPair(old=whole.new, new=whole.old)
            cause = SchemaPair(old=cause.new, new=cause.old)
        try:
            taken = self._taken(whole, cause, steps)
        except ValueError:
            return level
        if taken.satisfiability() == Satisfiability.YES:
            return 'breaking'
        return level

    def losing(
        self,
        whole: SchemaPair,
        causes: list[SchemaPair],
        level: Level,
        direction: Direction,
    ) -> list[SchemaPair]:
        """Causes without those whose lost values the whole schema keeps."""
        if level != 'breaking' or len(causes) == 1:
            return causes
        return [
            cause
            for cause in causes
            if not self._is_kept(whole, cause, direction)
        ] or causes

    def _is_kept(
        self,
        whole: SchemaPair,
        cause: SchemaPair,
        direction: Direction,
    ) -> bool:
        """Whether the whole schema keeps every value the cause loses."""
        steps = _steps_to(whole, cause.key, through_alternatives=True)
        if steps is None:
            return False
        if direction == 'response':
            whole = SchemaPair(old=whole.new, new=whole.old)
            cause = SchemaPair(old=cause.new, new=cause.old)
        lost = None
        with contextlib.suppress(ValueError):
            lost = self._taken(whole, cause, steps).subtract(
                self._levels.canonicalize(whole.new),
            )
        return lost is not None and lost.satisfiability() == Satisfiability.NO

    def _taken(
        self,
        whole: SchemaPair,
        cause: SchemaPair,
        steps: list[_Step],
    ) -> jsonschema_rs.CanonicalSchema:
        """Old values that hold a value only the old nested schema accepts."""
        witness: JsonObject = {
            ALL_OF: [
                {REFERENCE: uri(cause.old)},
                {'not': {REFERENCE: uri(cause.new)}},
            ],
        }
        for step in reversed(steps):
            witness = step.holding(witness)
        return self._levels.canonicalize(whole.old).intersect(
            _canonical_limit(witness, self._registry),
        )


@final
class Rests:
    """Compares schemas without what both sides have nested in them."""

    __slots__ = ('_differences', '_kept', '_registry')

    def __init__(
        self,
        registry: jsonschema_rs.Registry,
        differences: Differences,
    ) -> None:
        """Compare schemas where the given differences are found."""
        self._registry = registry
        self._differences = differences
        self._kept: dict[ComparedKey, bool] = {}

    def is_kept(self, pair: SchemaPair, direction: Direction) -> bool:
        """Whether the schemas are compatible apart from shared nested ones."""
        compared = _compared(pair, direction)
        if compared not in self._kept:
            self._kept[compared] = self._is_kept(pair, direction)
        return self._kept[compared]

    def _is_kept(self, pair: SchemaPair, direction: Direction) -> bool:
        alternatives = self._differences.shared_alternatives(pair)
        old_rest = _rest(
            pair.old,
            pair,
            [alternative.old for alternative in alternatives],
        )
        new_rest = _rest(
            pair.new,
            pair,
            [alternative.new for alternative in alternatives],
        )
        if self._differences.unchanged.includes(old_rest, new_rest):
            return True
        try:
            containment = _containment(
                canonicalize_rest(old_rest, self._registry),
                canonicalize_rest(new_rest, self._registry),
                direction,
            )
        except ValueError:
            return False
        return containment == Containment.YES


def _as_level(
    containment: jsonschema_rs.canonical.Containment,
) -> Level | None:
    if containment == Containment.YES:
        return None
    return 'breaking' if containment == Containment.NO else 'unknown'


def _containment(
    old_accepted: jsonschema_rs.CanonicalSchema,
    new_accepted: jsonschema_rs.CanonicalSchema,
    direction: Direction,
) -> jsonschema_rs.canonical.Containment:
    """Requests must stay accepted, responses must stay expected."""
    if direction == 'request':
        return new_accepted.covers(old_accepted)
    return old_accepted.covers(new_accepted)


def _rest(
    schema: Node,
    pair: SchemaPair,
    alternatives: list[Node],
) -> Node:
    """Nested schemas that both sides have accept anything here.

    Alternatives that both sides have accept nothing.
    """
    rest = {
        **_without_alternatives(schema.spec, alternatives),
        **{keyword: {} for keyword in pair.shared_keywords},
    }
    if pair.shared_first_items:
        rest[FIRST_ITEMS] = [{} for _ in pair.shared_first_items]
    properties = rest.get(PROPERTIES)
    if is_object(properties):
        rest[PROPERTIES] = {
            **properties,
            **{name: {} for name in pair.shared_properties},
        }
    return dataclasses.replace(schema, spec=rest)


def _without_alternatives(
    schema: JsonObject,
    alternatives: list[Node],
) -> JsonObject:
    rest = dict(schema)
    for alternative in alternatives:
        *_, keyword, index = alternative.pointer.split('/')
        offered = list(as_list(rest[keyword]))
        offered[int(index)] = {'not': {}}
        rest[keyword] = offered
    return rest
