"""Properties removed from both documents before schemas are compared."""

from collections.abc import Iterable, Iterator
from typing import final

from jsonschema_rs.canonical.schema import clone

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.declared import OneSidedProperties, SchemaKey
from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import PROPERTIES
from dmr.openapi.breaking.pointers import as_object, found_at
from dmr.openapi.breaking.schemas import references
from dmr.openapi.mappers.schema_normalization import DumpedSchema


@final
class RemovedProperties:
    """One-sided properties that all comparisons of two documents agree on."""

    __slots__ = ('_disputed', '_holders', '_names')

    def __init__(self, collected: Iterable[OneSidedProperties]) -> None:
        """Remember the schemas that comparisons expect different names in."""
        self._names: dict[SchemaKey, frozenset[str]] = {}
        self._disputed: set[SchemaKey] = set()
        for one_sided in collected:
            for schema, names in one_sided.names.items():
                if self._names.setdefault(schema, names) != names:
                    self._disputed.add(schema)
        self._holders = {
            holder
            for trimmed, removed in self._names.items()
            if removed
            for holder in trimmed.holders()
        }

    def __bool__(self) -> bool:
        """Whether any property is removed."""
        return any(self._names.values())

    def allows(self, one_sided: OneSidedProperties) -> bool:
        """Whether the comparison reads every schema the way it expects."""
        return self._disputed.isdisjoint(
            one_sided.names,
        ) and self._holders.isdisjoint(_read(one_sided.unpaired))

    def without(self, document: DumpedSchema, base_uri: str) -> DumpedSchema:
        """The document without the properties."""
        trimmed = clone(document)
        for schema, names in self._names.items():
            if schema.base_uri == base_uri:
                _remove(as_object(found_at(trimmed, schema.pointer)), names)
        return trimmed


def _remove(schema: JsonObject, names: Iterable[str]) -> None:
    declared = as_object(schema.get(PROPERTIES))
    for name in names:
        declared.pop(name, None)


def _read(unpaired: Iterable[Node]) -> set[SchemaKey]:
    """The parts with everything they refer to, directly or not."""
    read: set[SchemaKey] = set()
    pending = list(unpaired)
    while pending:
        found = pending.pop()
        read.update(_own_parts(found))
        for target in map(found.followed_to, references(found.spec)):
            if SchemaKey.of(target) not in read:
                read.add(SchemaKey.of(target))
                pending.append(target)
    return read


def _own_parts(unpaired: Node) -> Iterator[SchemaKey]:
    for keyword in unpaired.spec:
        if keyword == PROPERTIES:
            declared = unpaired.child(PROPERTIES)
            yield from map(SchemaKey.of, map(declared.child, declared.spec))
        else:
            yield SchemaKey.of(unpaired.child(keyword))
