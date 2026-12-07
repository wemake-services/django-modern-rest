"""Properties that only one of two compared schemas declares."""

import copy
import dataclasses
import itertools
from collections.abc import Iterable, Iterator, Set
from typing import final

from dmr.openapi.breaking.changes import Direction, JsonObject, Level
from dmr.openapi.breaking.documents import Finding, Node, PairKey, uri
from dmr.openapi.breaking.engine import NEW_URI, OLD_URI, schema_registry
from dmr.openapi.breaking.keywords import (
    ADDITIONAL_PROPERTIES,
    ALL_OF,
    DATA_KEYWORDS,
    NAMED_SCHEMAS,
    OWN_PROPERTIES,
    PROPERTIES,
    REFERENCE,
    REQUIRED,
    SCHEMA,
)
from dmr.openapi.breaking.messages import without
from dmr.openapi.breaking.pointers import (
    as_list,
    as_object,
    element_at,
    is_list,
    is_object,
    is_within,
    join,
    reference_pointer,
    unescape,
)
from dmr.openapi.breaking.schemas import (
    Differences,
    SchemaPair,
    has_only,
    is_undescribed,
    reference_target,
    references,
    schema_alternatives,
    schema_pairs,
)
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from dmr.types import Json


@final
class ComparedSchemas:
    """Collects the schemas that get compared."""

    __slots__ = ('pairs', 'undescribed')

    def __init__(self) -> None:
        """Start with nothing collected."""
        self.pairs: list[SchemaPair] = []
        # Owners without a schema that the other side has:
        self.undescribed: list[Node] = []

    def findings(
        self,
        old_owner: Node,
        new_owner: Node,
        direction: Direction,
    ) -> Iterator[Finding]:
        """Remember the schemas of the owners, report nothing."""
        self.pairs.extend(schema_pairs(old_owner, new_owner))
        for owner, other in ((old_owner, new_owner), (new_owner, old_owner)):
            if is_undescribed(owner) and other.child(SCHEMA).exists:
                self.undescribed.append(owner)
        return iter(())

    def structured_level(
        self,
        owner: Node,
        unaffected: frozenset[str],
    ) -> Level | None:
        """A level, without comparing anything."""
        return 'breaking'


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Declaring:
    """An object schema in one of the documents."""

    document: str
    schema: str


@final
class _OneSidedProperties:
    """Properties that only one of the compared schemas declares."""

    __slots__ = ('_names',)

    def __init__(self) -> None:
        self._names: dict[_Declaring, frozenset[str]] = {}

    def compare(self, declaring: Node, other: Node) -> None:
        """A schema compared with several others keeps what any of them has."""
        schema = _Declaring(
            document=declaring.resolver.base_uri,
            schema=declaring.pointer,
        )
        names = _declared_only_by(declaring, other)
        self._names[schema] = self._names.get(schema, names) & names

    def pointers(self, document: str) -> list[str]:
        return [
            join(declaring.schema, PROPERTIES, name)
            for declaring, names in self._names.items()
            if declaring.document == document
            for name in names
        ]


def declared_alike(
    old: DumpedSchema,
    new: DumpedSchema,
    compared: ComparedSchemas,
) -> tuple[DumpedSchema, DumpedSchema]:
    """Documents without the properties only one compared schema declares.

    Objects that allow undeclared properties accept them with any value,
    but clients do not send, and do not rely on, what was never declared.
    """
    one_sided = _OneSidedProperties()
    differences = Differences(schema_registry(old, new))
    for paired in _compared_pairs(compared.pairs, differences):
        one_sided.compare(paired.old, paired.new)
        one_sided.compare(paired.new, paired.old)
    return (
        _with_removed(
            old,
            _declared_apart(old, new, one_sided.pointers(OLD_URI)),
            _Walk(
                compared=frozenset(pair.old.pointer for pair in compared.pairs),
                followed=frozenset(key.old for key in differences.followed),
            ),
        ),
        _with_removed(
            new,
            _declared_apart(new, old, one_sided.pointers(NEW_URI)),
            _Walk(
                compared=frozenset(pair.new.pointer for pair in compared.pairs),
                followed=frozenset(key.new for key in differences.followed),
            ),
        ),
    )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Walk:
    """Pointers to the compared schemas and to those reached by reference."""

    compared: frozenset[str]
    followed: frozenset[str]


def _with_removed(
    document: DumpedSchema,
    pointers: list[str],
    walk: _Walk,
) -> DumpedSchema:
    """A removed property no longer uses the schemas it refers to."""
    removed = [
        pointer for pointer in pointers if not _is_referenced(document, pointer)
    ]
    while removed:
        trimmed = copy.deepcopy(document)
        for removed_pointer in removed:
            _remove_property(trimmed, removed_pointer)
        read = _read_schemas(trimmed, walk)
        still_read = {
            pointer for pointer in removed if is_within(pointer, read)
        }
        if not still_read:
            return trimmed
        removed = [pointer for pointer in removed if pointer not in still_read]
    return document


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _DeclaredProperties:
    """Names of the properties an object schema declares."""

    schema: str
    names: frozenset[str]


def _declared_apart(
    document: DumpedSchema,
    counterpart: DumpedSchema,
    pointers: list[str],
) -> list[str]:
    together = _declared_together(document, counterpart)
    return [pointer for pointer in pointers if pointer not in together]


def _declared_together(
    document: DumpedSchema,
    counterpart: DumpedSchema,
) -> set[str]:
    """Properties several schemas applied to the same value declare.

    Such schemas can declare a property in either document.
    """
    pointers: set[str] = set()
    for applied in _applied_together(document, document, ''):
        elsewhere = [
            *applied.members,
            *_members(counterpart, applied.pointer),
        ]
        pointers.update(
            join(declared.schema, PROPERTIES, name)
            for declared in applied.members
            for name in declared.names
            if any(
                name in other.names and other.schema != declared.schema
                for other in elsewhere
            )
        )
    return pointers


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _AppliedTogether:
    """A schema with ``allOf`` and the schemas listed there."""

    pointer: str
    members: list[_DeclaredProperties]


def _members(document: DumpedSchema, pointer: str) -> list[_DeclaredProperties]:
    listed = as_list(as_object(found_at(document, pointer)).get(ALL_OF))
    return [
        _declared_properties(document, pointer),
        *(
            _declared_properties(document, join(pointer, ALL_OF, index))
            for index in range(len(listed))
        ),
    ]


def _applied_together(
    document: DumpedSchema,
    found: Json,
    pointer: str,
) -> Iterator[_AppliedTogether]:
    nested: Iterable[tuple[str | int, Json]] = ()
    if is_list(found):
        nested = enumerate(found)
    elif is_object(found):
        nested = found.items()
        if as_list(found.get(ALL_OF)):
            yield _AppliedTogether(
                pointer=pointer,
                members=_members(document, pointer),
            )
    for key, element in nested:
        yield from _applied_together(document, element, join(pointer, key))


def _declared_properties(
    document: DumpedSchema,
    pointer: str,
) -> _DeclaredProperties:
    """Properties of the schema, or of the one it refers to."""
    seen: set[str] = set()
    schema = as_object(found_at(document, pointer))
    while pointer not in seen and isinstance(schema.get(REFERENCE), str):
        seen.add(pointer)
        pointer = reference_pointer(str(schema[REFERENCE]))
        schema = as_object(found_at(document, pointer))
    return _DeclaredProperties(
        schema=pointer,
        names=frozenset(as_object(schema.get(PROPERTIES))),
    )


def _read_schemas(document: DumpedSchema, walk: _Walk) -> set[str]:
    """Schemas a comparison reads without pairing them with a counterpart."""
    return _reaching(
        document,
        (
            target
            for pointer in _reaching(document, walk.compared)
            for target in _targets_not_followed(
                found_at(document, pointer),
                pointer,
                walk.followed,
            )
        ),
    )


def _reaching(document: DumpedSchema, pointers: Iterable[str]) -> set[str]:
    """The schemas with everything they refer to."""
    reached: set[str] = set()
    pending = list(pointers)
    while pending:
        pointer = pending.pop()
        if pointer not in reached:
            reached.add(pointer)
            pending.extend(
                map(reference_pointer, references(found_at(document, pointer))),
            )
    return reached


def _targets_not_followed(
    found: Json,
    pointer: str,
    followed: Set[str],
) -> Iterator[str]:
    """A comparison follows a reference that stands alone in a schema."""
    nested: Iterable[tuple[str | int, Json]] = ()
    if is_list(found):
        nested = enumerate(found)
    elif is_object(found):
        nested = found.items()
        if pointer not in followed or not has_only(found, {REFERENCE}):
            yield from map(reference_pointer, references(_own_keywords(found)))
    for key, element in nested:
        yield from _targets_not_followed(
            element,
            join(pointer, key),
            followed,
        )


def _own_keywords(schema: JsonObject) -> JsonObject:
    return {
        keyword: found
        for keyword, found in schema.items()
        if not isinstance(found, (dict, list))
    }


def _compared_pairs(
    compared: list[SchemaPair],
    differences: Differences,
) -> Iterator[SchemaPair]:
    pending = list(compared)
    seen: set[PairKey] = set()
    while pending:
        differing = differences.resolved(pending.pop())
        pair = SchemaPair(
            old=reference_target(differing.old),
            new=reference_target(differing.new),
        )
        if pair.key not in seen:
            seen.add(pair.key)
            yield pair
            pending.extend(differences.nested(pair))
            pending.extend(_at_same_positions(pair))
            pending.extend(_alternatives_alike(pair))


def _at_same_positions(pair: SchemaPair) -> Iterator[SchemaPair]:
    """Schemas both sides have under the same keyword, name or index."""
    for keyword in pair.old.spec.keys() & pair.new.spec.keys():
        if keyword not in DATA_KEYWORDS:
            yield from _under_keyword(pair, keyword)


def _under_keyword(pair: SchemaPair, keyword: str) -> Iterator[SchemaPair]:
    nested = SchemaPair(
        old=pair.old.child(keyword),
        new=pair.new.child(keyword),
    )
    if keyword in NAMED_SCHEMAS:
        yield from _at_same_names(nested)
    elif nested.old.spec and nested.new.spec:
        yield nested
    old_elements = pair.old.elements(keyword)
    new_elements = pair.new.elements(keyword)
    if len(old_elements) == len(new_elements):
        yield from map(_paired, old_elements, new_elements)


def _at_same_names(named: SchemaPair) -> Iterator[SchemaPair]:
    return (
        SchemaPair(old=named.old.child(name), new=named.new.child(name))
        for name in named.old.spec.keys() & named.new.spec.keys()
    )


def _paired(old: Node, new: Node) -> SchemaPair:
    return SchemaPair(old=old, new=new)


def _alternatives_alike(pair: SchemaPair) -> Iterator[SchemaPair]:
    """Alternatives that may describe the same values, in any order."""
    old_alternatives = schema_alternatives(pair.old) or [pair.old]
    new_alternatives = schema_alternatives(pair.new) or [pair.new]
    if len(old_alternatives) == len(new_alternatives) == 1:
        return
    is_single = 1 in {len(old_alternatives), len(new_alternatives)}
    for old, new in itertools.product(
        _nested_alternatives(old_alternatives),
        _nested_alternatives(new_alternatives),
    ):
        if is_single or _are_alike(old, new):
            yield SchemaPair(old=old, new=new)


def _nested_alternatives(alternatives: list[Node]) -> list[Node]:
    """Alternatives with the alternatives they consist of."""
    found: dict[str, Node] = {}
    pending = list(alternatives)
    while pending:
        alternative = pending.pop()
        if uri(alternative) not in found:
            found[uri(alternative)] = alternative
            pending.extend(schema_alternatives(reference_target(alternative)))
    return list(found.values())


def _are_alike(old: Node, new: Node) -> bool:
    """The same reference, or schemas that declare the same property."""
    if old.text(REFERENCE) is not None:
        return old.text(REFERENCE) == new.text(REFERENCE)
    declared = old.child(PROPERTIES).spec.keys()
    return not declared.isdisjoint(new.child(PROPERTIES).spec)


def _declared_only_by(declaring: Node, other: Node) -> frozenset[str]:
    """Objects that share no property are different objects."""
    if not (_is_open_object(declaring.spec) and _is_open_object(other.spec)):
        return frozenset()
    declared = declaring.child(PROPERTIES).spec.keys()
    known = other.child(PROPERTIES).spec.keys()
    if known and not known & declared:
        return frozenset()
    required = as_list(other.spec.get(REQUIRED))
    return frozenset(declared - known).difference(map(str, required))


def _is_open_object(schema: JsonObject) -> bool:
    """Whether undeclared properties are accepted with any value."""
    undeclared = schema.get(ADDITIONAL_PROPERTIES, True)
    return (
        schema.get('type') == 'object'
        and (undeclared is True or (is_object(undeclared) and not undeclared))
        and has_only(schema, OWN_PROPERTIES)
    )


def _is_referenced(document: JsonObject, pointer: str) -> bool:
    """Whether a reference leads to the schema or into it."""
    return any(
        is_within(reference_pointer(reference), {pointer})
        for reference in references(document)
    )


def _remove_property(document: JsonObject, pointer: str) -> None:
    schema, _, name = pointer.rpartition('/')
    as_object(found_at(document, schema)).pop(unescape(name))


def found_at(document: Json, pointer: str) -> Json:
    """Nothing when the pointer leads nowhere."""
    found = document
    for escaped in pointer.split('/')[1:]:
        found = element_at(found, unescape(escaped))
    return found


@final
class OwnDeclarations:
    """Removes the properties that only one of two compared schemas has."""

    __slots__ = ('_differing',)

    def __init__(self) -> None:
        """Start with no differing pairs."""
        self._differing: set[PairKey] = set()

    def shared(self, pair: SchemaPair) -> SchemaPair:
        """The schemas with the properties that both of them declare."""
        old_only = _declared_only_by(pair.old, pair.new)
        new_only = _declared_only_by(pair.new, pair.old)
        if not (old_only or new_only):
            return pair
        self._differing.add(pair.key)
        return SchemaPair(
            old=_without_properties(pair.old, old_only),
            new=_without_properties(pair.new, new_only),
        )

    def explain(self, pairs: Iterable[PairKey]) -> bool:
        """Whether any of the schemas differ in such properties."""
        return not self._differing.isdisjoint(pairs)


def _without_properties(schema: Node, names: frozenset[str]) -> Node:
    declared = schema.child(PROPERTIES).spec
    return dataclasses.replace(
        schema,
        spec={**schema.spec, PROPERTIES: without(declared, names)},
    )
