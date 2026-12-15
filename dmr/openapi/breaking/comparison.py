"""Comparison of old and new schemas."""

from collections.abc import Iterator
from typing import Final, final

import jsonschema_rs

from dmr.openapi.breaking.changes import Direction, Level
from dmr.openapi.breaking.documents import Node, uri
from dmr.openapi.breaking.engine import DRAFT
from dmr.openapi.breaking.keywords import REFERENCE, SCHEMA_KEYWORDS
from dmr.openapi.breaking.report import Finding
from dmr.openapi.breaking.schemas import is_unchanged

_NARROWED: Final = 'some values are no longer accepted'
_WIDENED: Final = 'new values may now be returned'
_UNKNOWN: Final = 'schema changed, compatibility unknown'


@final
class SchemaComparison:
    """Compares JSON Schemas as sets of values they accept."""

    __slots__ = ('_registry',)

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        """Compare schemas that references in the registry can reach."""
        self._registry = registry

    def findings(
        self,
        old_owner: Node,
        new_owner: Node,
        direction: Direction,
    ) -> Iterator[Finding]:
        """A finding for each schema of the owners that may break clients."""
        for keyword in SCHEMA_KEYWORDS:
            if keyword not in old_owner.spec or keyword not in new_owner.spec:
                continue
            new = new_owner.child(keyword)
            message = self._message(old_owner.child(keyword), new, direction)
            if message is not None:
                yield Finding(
                    location=new.pointer,
                    message=message,
                    level=Level.unknown,
                )

    def _message(
        self,
        old: Node,
        new: Node,
        direction: Direction,
    ) -> str | None:
        if is_unchanged(old, new):
            return None
        try:
            containment = self._containment(old, new, direction)
        except jsonschema_rs.canonical.CanonicalizationError:
            return _UNKNOWN
        if containment == jsonschema_rs.canonical.Containment.YES:
            return None
        if containment == jsonschema_rs.canonical.Containment.NO:
            return _NARROWED if direction == 'request' else _WIDENED
        return _UNKNOWN

    def _containment(
        self,
        old: Node,
        new: Node,
        direction: Direction,
    ) -> (
        jsonschema_rs.canonical.Containment
        | jsonschema_rs.canonical.UnknownContainmentReason
    ):
        """Requests must stay accepted, responses must stay expected."""
        old_accepted = self._canonicalize(old)
        new_accepted = self._canonicalize(new)
        if direction == 'request':
            return new_accepted.covers(old_accepted)
        return old_accepted.covers(new_accepted)

    def _canonicalize(self, schema: Node) -> jsonschema_rs.CanonicalSchema:
        return jsonschema_rs.canonicalize(
            {REFERENCE: uri(schema)},
            registry=self._registry,
            draft=DRAFT,
            validate_formats=True,
        )
