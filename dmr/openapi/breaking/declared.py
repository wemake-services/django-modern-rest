"""Properties that only one of two compared schemas declares."""

import dataclasses
from collections.abc import Iterator
from typing import final

import jsonschema_rs

from dmr.openapi.breaking.alternatives import match_alternatives
from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.open_objects import (
    declared_only_by,
    hides_properties,
    reference_target,
)
from dmr.openapi.breaking.positions import (
    at_same_positions,
    differ_in_nested_schemas,
    unpaired_part,
)
from dmr.openapi.breaking.together import match_applied_together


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
            old, new = map(reference_target, pending.pop())
            if (old.pointer, new.pointer) in seen:
                continue
            seen.add((old.pointer, new.pointer))
            nested = self._nested(old, new)
            if nested is None:
                return False
            pending.extend(nested)
        return True

    def _nested(self, old: Node, new: Node) -> list[tuple[Node, Node]] | None:
        """Nothing when the schemas differ where they cannot be paired."""
        matched = match_alternatives(old, new) or match_applied_together(
            old,
            new,
        )
        if matched is not None:
            self.unpaired.extend(matched.unpaired)
            return matched.pairs if matched.is_complete else None
        if (
            _are_comparable(old, new)
            and self._declare(old, new)
            and self._declare(new, old)
        ):
            return list(at_same_positions(old, new))
        return None

    def _declare(self, declaring: Node, other: Node) -> bool:
        """A schema paired with several others must lose the same names."""
        names = declared_only_by(declaring, other)
        self.unpaired.append(unpaired_part(declaring, other, names))
        return self.names.setdefault(SchemaKey.of(declaring), names) == names


def _are_comparable(old: Node, new: Node) -> bool:
    """Whether every difference between the schemas can be found."""
    return not (
        differ_in_nested_schemas(old, new)
        or hides_properties(old, new)
        or hides_properties(new, old)
    )
