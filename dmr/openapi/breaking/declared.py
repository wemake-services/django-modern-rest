"""Properties that only one of two compared schemas declares."""

import dataclasses
from collections.abc import Iterator
from typing import final

import jsonschema_rs

from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import REFERENCE
from dmr.openapi.breaking.open_objects import (
    declared_only_by,
    has_only,
    hides_properties,
)
from dmr.openapi.breaking.positions import (
    at_same_positions,
    differ_in_nested_schemas,
    unpaired_part,
)


@final
@dataclasses.dataclass(frozen=True, slots=True)
class SchemaKey:
    """A schema in one of the documents."""

    base_uri: str
    pointer: str

    @classmethod
    def of(cls, schema: Node) -> 'SchemaKey':
        """The key of the schema the node holds."""
        return cls(schema.resolver.base_uri, schema.pointer)

    def holders(self) -> Iterator['SchemaKey']:
        """The schema with every part of the document that holds it."""
        keys = self.pointer.split('/')
        for length in range(1, len(keys) + 1):
            yield SchemaKey(self.base_uri, '/'.join(keys[:length]))


@final
class OneSidedProperties:
    """Collects the properties that only one of the paired schemas declares.

    Objects that allow undeclared properties accept them with any value,
    but clients do not send, and do not rely on, what was never declared.
    """

    __slots__ = ('names', 'unpaired')

    def __init__(self) -> None:
        """Start with nothing collected."""
        self.names: dict[SchemaKey, frozenset[str]] = {}
        # Parts of the schemas that have no counterpart to compare with:
        self.unpaired: list[Node] = []

    def __bool__(self) -> bool:
        """Whether any property is declared by one side only."""
        return any(self.names.values())

    def collect(self, old_root: Node, new_root: Node) -> bool:
        """Whether every difference is found in schemas at same positions."""
        try:
            return self._pair(old_root, new_root)
        except jsonschema_rs.ReferencingError:
            return False

    def _pair(self, old_root: Node, new_root: Node) -> bool:
        seen: set[tuple[str, str]] = set()
        pending = [(old_root, new_root)]
        while pending:
            old, new = map(_reference_target, pending.pop())
            if (old.pointer, new.pointer) in seen:
                continue
            seen.add((old.pointer, new.pointer))
            if not (
                _are_comparable(old, new)
                and self._declare(old, new)
                and self._declare(new, old)
            ):
                return False
            pending.extend(at_same_positions(old, new))
        return True

    def _declare(self, declaring: Node, other: Node) -> bool:
        """A schema paired with several others must lose the same names."""
        self.unpaired.append(unpaired_part(declaring, other))
        names = declared_only_by(declaring, other)
        return self.names.setdefault(SchemaKey.of(declaring), names) == names


def _are_comparable(old: Node, new: Node) -> bool:
    """Whether every difference between the schemas can be found."""
    return not (
        differ_in_nested_schemas(old, new)
        or hides_properties(old, new)
        or hides_properties(new, old)
    )


def _reference_target(schema: Node) -> Node:
    """Other keywords next to a reference apply together with its target."""
    seen: set[str] = set()
    while has_only(schema.spec, {REFERENCE}) and schema.pointer not in seen:
        seen.add(schema.pointer)
        schema = schema.followed()
    return schema
