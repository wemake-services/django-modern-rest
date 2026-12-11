"""Pairs of old and new schemas and where they differ."""

import dataclasses
import functools
from collections.abc import Iterable, Iterator, Set
from typing import Final, final

import jsonschema_rs

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.documents import Node, PairKey, uri
from dmr.openapi.breaking.engine import DRAFT, Containment
from dmr.openapi.breaking.keywords import (
    ANNOTATIONS,
    ANY_OF,
    DATA_KEYWORDS,
    DESCRIBED_BY,
    EACH_ITEM,
    EXTENSION_PREFIX,
    NAMED_SCHEMAS,
    ONE_OF,
    PATTERN_PROPERTIES,
    PREFIX_ITEMS,
    PROPERTIES,
    REFERENCE,
    REFERENCE_KEYWORDS,
    SCHEMA_KEYWORDS,
)
from dmr.openapi.breaking.messages import referenced_name
from dmr.openapi.breaking.pointers import as_list, as_object, is_list, is_object
from dmr.types import Json


def _is_same(old: object, new: object) -> bool:
    """Values are equal when their types are equal too."""
    if is_object(old) and is_object(new):
        return old.keys() == new.keys() and all(
            _is_same(old_nested, new[key]) for key, old_nested in old.items()
        )
    if is_list(old) and is_list(new):
        has_same_length = len(old) == len(new)
        return has_same_length and all(map(_is_same, old, new))
    return (old.__class__, old) == (new.__class__, new)


def references(found: Json) -> Iterator[str]:
    """Reference strings at any depth, those inside data keywords included."""
    nested: Iterable[Json] = ()
    if isinstance(found, dict):
        yield from (
            reference
            for keyword, reference in found.items()
            if keyword in REFERENCE_KEYWORDS and isinstance(reference, str)
        )
        nested = found.values()
    elif isinstance(found, list):
        nested = found
    for element in nested:
        yield from references(element)


@functools.cache
def of_types(types: frozenset[str]) -> jsonschema_rs.CanonicalSchema:
    """The canonical schema that accepts values of the types."""
    return jsonschema_rs.canonicalize(
        {'type': sorted(types)},
        draft=DRAFT,
        validate_formats=True,
    )


def declares_only(schema: Node, types: frozenset[str]) -> bool:
    """Whether ``type`` allows nothing but the given types."""
    declared = schema.spec.get('type')
    listed = declared if isinstance(declared, list) else [declared]
    return all(
        isinstance(allowed, str) and allowed in types for allowed in listed
    )


def reference_target(schema: Node) -> Node:
    """Other keywords next to a reference apply together with its target."""
    seen: set[str] = set()
    while _has_only_reference(schema) and schema.pointer not in seen:
        seen.add(schema.pointer)
        schema = schema.followed()
    return schema


def _has_only_reference(schema: Node) -> bool:
    return schema.text(REFERENCE) is not None and has_only(
        schema.spec,
        {REFERENCE},
    )


def has_only(schema: JsonObject, keywords: Set[str]) -> bool:
    """Whether nothing else limits the value: extensions do not."""
    return all(
        keyword in keywords
        or keyword in ANNOTATIONS
        or keyword.startswith(EXTENSION_PREFIX)
        for keyword in schema
    )


def _has_same(old: JsonObject, new: JsonObject, keyword: str) -> bool:
    """Whether the keyword describes the same names or positions."""
    old_described = old.get(keyword)
    new_described = new.get(keyword)
    return (
        len(as_list(old_described)) == len(as_list(new_described))
        and as_object(old_described).keys() == as_object(new_described).keys()
    )


def schema_alternatives(schema: Node) -> list[Node]:
    """Schemas under ``anyOf`` that nothing else limits, or ``oneOf``."""
    if has_only(schema.spec, {ANY_OF}):
        return schema.elements(ANY_OF)
    return schema.elements(ONE_OF)


def _referring(schemas: list[Node]) -> dict[str, Node]:
    """Schemas with a reference, by the reference."""
    return {
        reference: schema
        for schema in schemas
        if (reference := schema.text(REFERENCE)) is not None
    }


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _NestedKeyword:
    """A keyword with one schema for values other keywords do not describe."""

    name: str
    described_by: tuple[str, ...]

    def is_shared(self, old: JsonObject, new: JsonObject) -> bool:
        """Whether both schemas exist and apply to the same values."""
        old_schema = old.get(self.name)
        new_schema = new.get(self.name)
        if not (is_object(old_schema) and is_object(new_schema)):
            return False
        return all(
            _has_same(old, new, keyword) for keyword in self.described_by
        )


_NESTED_KEYWORDS: Final = (
    _NestedKeyword(name=EACH_ITEM, described_by=(PREFIX_ITEMS,)),
    _NestedKeyword(
        name='additionalProperties',
        described_by=(PROPERTIES, PATTERN_PROPERTIES),
    ),
)


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SchemaPair:
    """The same schema in the old and in the new document."""

    old: Node
    new: Node

    @property
    def key(self) -> PairKey:
        """Pointers to both schemas."""
        return PairKey(old=self.old.pointer, new=self.new.pointer)

    @property
    def shared_properties(self) -> list[str]:
        """Names of the properties that both schemas declare."""
        old_properties = self.old.spec.get(PROPERTIES)
        new_properties = self.new.spec.get(PROPERTIES)
        if not (is_object(old_properties) and is_object(new_properties)):
            return []
        return [name for name in old_properties if name in new_properties]

    @property
    def shared_keywords(self) -> list[str]:
        """Keywords with one nested schema that both schemas have."""
        return [
            keyword.name
            for keyword in _NESTED_KEYWORDS
            if keyword.is_shared(self.old.spec, self.new.spec)
        ]

    @property
    def shared_prefix_items(self) -> list['SchemaPair']:
        """Pairs of the positional item schemas, if both have as many."""
        old_items = self.old.elements(PREFIX_ITEMS)
        new_items = self.new.elements(PREFIX_ITEMS)
        if len(old_items) != len(new_items):
            return []
        return [
            SchemaPair(old=old_item, new=new_item)
            for old_item, new_item in zip(old_items, new_items, strict=True)
        ]

    @property
    def shared_alternatives(self) -> list['SchemaPair']:
        """Alternatives that refer to the same schema on both sides."""
        new_alternatives = _referring(schema_alternatives(self.new))
        return [
            SchemaPair(old=alternative, new=new_alternatives[reference])
            for reference, alternative in _referring(
                schema_alternatives(self.old),
            ).items()
            if reference in new_alternatives
        ]

    def nested(self) -> Iterator['SchemaPair']:
        """Pairs of the schemas nested in both sides."""
        old_properties = self.old.child(PROPERTIES)
        new_properties = self.new.child(PROPERTIES)
        for name in self.shared_properties:
            yield SchemaPair(
                old=old_properties.child(name),
                new=new_properties.child(name),
            )
        for keyword in self.shared_keywords:
            yield SchemaPair(
                old=self.old.child(keyword),
                new=self.new.child(keyword),
            )
        yield from self.shared_prefix_items


@final
class _Alternatives:
    """Checks whether ``oneOf`` accepts values that match several schemas."""

    __slots__ = ('_exclusive', '_registry')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        self._registry = registry
        self._exclusive: dict[str, bool] = {}

    def accept_any(self, *schemas: Node) -> bool:
        """Whether no schema rejects a value that matches several ``oneOf``."""
        return all(
            ONE_OF not in schema.spec or self._is_exclusive(schema)
            for schema in schemas
        )

    def _is_exclusive(self, schema: Node) -> bool:
        """Whether ``oneOf`` accepts whatever matches any of its schemas."""
        reference = uri(schema)
        if reference not in self._exclusive:
            self._exclusive[reference] = self._covers_any(schema)
        return self._exclusive[reference]

    def _covers_any(self, schema: Node) -> bool:
        matching_any = dataclasses.replace(
            schema,
            spec={ANY_OF: schema.spec[ONE_OF]},
        )
        try:
            containment = canonicalize_inline(schema, self._registry).covers(
                canonicalize_inline(matching_any, self._registry),
            )
        except ValueError:
            return False
        return containment == Containment.YES


@final
class _UnchangedSchemas:
    """Finds schemas that are written the same way on both sides."""

    __slots__ = ('_same_targets',)

    def __init__(self) -> None:
        # Whether everything a reference leads to is equal on both sides:
        self._same_targets: dict[str, bool] = {}

    def includes(self, old: Node, new: Node) -> bool:
        """Equal schemas with equal reference targets accept the same values."""
        return _is_same(old.spec, new.spec) and all(
            self._has_same_targets(old, new, reference)
            for reference in references(old.spec)
        )

    def _has_same_targets(self, old: Node, new: Node, reference: str) -> bool:
        followed: set[str] = set()
        pending = [reference]
        while pending:
            found = pending.pop()
            if found in followed or self._same_targets.get(found):
                continue
            followed.add(found)
            old_target = _looked_up(old, found)
            if self._same_targets.get(found) is False or not _is_same(
                old_target,
                _looked_up(new, found),
            ):
                self._same_targets.update({reference: False, found: False})
                return False
            pending.extend(references(as_object(old_target)))
        self._same_targets.update(dict.fromkeys(followed, True))
        return True


@final
class Differences:
    """Finds the schemas that differ behind references and alternatives."""

    __slots__ = ('_alternatives', '_resolved', 'followed', 'unchanged')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        """Look for differences through references in the registry."""
        self._alternatives = _Alternatives(registry)
        self._resolved: dict[PairKey, SchemaPair] = {}
        self.followed: set[PairKey] = set()
        self.unchanged = _UnchangedSchemas()

    def resolved(self, written: SchemaPair) -> SchemaPair:
        """The schemas that differ: reference targets or one alternative.

        A schema replaced with another one is compared where it is used.
        """
        if written.key not in self._resolved:
            self._resolved[written.key] = self._resolve(written)
        return self._resolved[written.key]

    def shared_alternatives(self, pair: SchemaPair) -> list[SchemaPair]:
        """Alternatives to compare one by one."""
        shared = pair.shared_alternatives
        if shared and self._alternatives.accept_any(pair.old, pair.new):
            return shared
        return []

    def nested(self, pair: SchemaPair) -> list[SchemaPair]:
        """Schemas that both sides have for the same part of a value."""
        return [*pair.nested(), *self.shared_alternatives(pair)]

    def _resolve(self, pair: SchemaPair) -> SchemaPair:
        resolved: set[PairKey] = set()
        while pair.key not in resolved:
            resolved.add(pair.key)
            old = reference_target(pair.old)
            new = reference_target(pair.new)
            if old.pointer != new.pointer:
                break
            pair = self._changed_alternative(old, new) or SchemaPair(
                old=old,
                new=new,
            )
        self.followed.update(resolved)
        return pair

    def _changed_alternative(
        self,
        old: Node,
        new: Node,
    ) -> SchemaPair | None:
        """The only pair of alternatives that is not the same on both sides."""
        added = schema_alternatives(new)
        changed: list[Node] = []
        for alternative in schema_alternatives(old):
            same = next(
                (
                    found
                    for found in added
                    if self.unchanged.includes(alternative, found)
                ),
                None,
            )
            if same is None:
                changed.append(alternative)
            else:
                added.remove(same)
        if len(changed) != 1 or len(added) != 1:
            return None
        if not self._alternatives.accept_any(old, new):
            return None
        return SchemaPair(old=changed[0], new=added[0])


def _looked_up(schema: Node, reference: str) -> object:
    """Nothing for a reference-like string that leads nowhere."""
    try:
        return schema.resolver.lookup(reference).contents
    except jsonschema_rs.ReferencingError:
        return None


def is_undescribed(owner: Node) -> bool:
    """Whether nothing describes the values, so any value is allowed."""
    return owner.spec.keys().isdisjoint(DESCRIBED_BY)


def schema_pairs(old_owner: Node, new_owner: Node) -> Iterator[SchemaPair]:
    """Schemas missing on either side are not compared."""
    for keyword in SCHEMA_KEYWORDS:
        pair = SchemaPair(
            old=old_owner.child(keyword),
            new=new_owner.child(keyword),
        )
        if pair.old.exists and pair.new.exists:
            yield pair


def _with_absolute_references(spec: JsonObject, base_uri: str) -> JsonObject:
    """References with the document URI resolve in a schema taken alone."""
    absolute = {
        keyword: _absolute(keyword, found, base_uri)
        for keyword, found in spec.items()
    }
    reference = spec.get(REFERENCE)
    if isinstance(reference, str):
        absolute[REFERENCE] = f'{base_uri}{reference}'
    return absolute


def _absolute(keyword: str, found: Json, base_uri: str) -> Json:
    if keyword in DATA_KEYWORDS:
        return found
    if keyword in NAMED_SCHEMAS and isinstance(found, dict):
        return {
            name: _absolute_schema(schema, base_uri)
            for name, schema in found.items()
        }
    if isinstance(found, list):
        return [_absolute_schema(schema, base_uri) for schema in found]
    return _absolute_schema(found, base_uri)


def _absolute_schema(schema: Json, base_uri: str) -> Json:
    if isinstance(schema, dict):
        return _with_absolute_references(schema, base_uri)
    return schema


def canonicalize_inline(
    schema: Node,
    registry: jsonschema_rs.Registry,
) -> jsonschema_rs.CanonicalSchema:
    """The canonical form of the schema, with its references made absolute."""
    return jsonschema_rs.canonicalize(
        _with_absolute_references(schema.spec, schema.resolver.base_uri),
        registry=registry,
        draft=DRAFT,
        validate_formats=True,
    )


def replacement_message(pair: SchemaPair) -> str | None:
    """Names the schemas when a reference leads to another one."""
    old = pair.old.text(REFERENCE)
    new = pair.new.text(REFERENCE)
    if old is None or new is None or old == new:
        return None
    old_name = referenced_name(old)
    new_name = referenced_name(new)
    return f'schema "{old_name}" replaced with "{new_name}"'
