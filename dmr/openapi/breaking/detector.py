"""Changes in operations of two OpenAPI documents."""

import dataclasses
from collections.abc import Iterator
from typing import final

import jsonschema_rs

from dmr.openapi.breaking.changes import Change, Direction
from dmr.openapi.breaking.comparison import SchemaComparison
from dmr.openapi.breaking.documents import (
    Node,
    Operation,
    document_operations,
    root,
)
from dmr.openapi.breaking.engine import NEW_URI, OLD_URI
from dmr.openapi.breaking.keywords import MEDIA_TYPES
from dmr.openapi.breaking.report import Finding, Report
from dmr.openapi.mappers.schema_normalization import DumpedSchema


@final
class Detector:
    """Finds the changes between two OpenAPI documents."""

    __slots__ = ('_new', '_old', '_report', '_schemas')

    def __init__(
        self,
        old: DumpedSchema,
        new: DumpedSchema,
        registry: jsonschema_rs.Registry,
    ) -> None:
        """Compare the old document with the new one."""
        self._old = root(old, registry.resolver(OLD_URI))
        self._new = root(new, registry.resolver(NEW_URI))
        self._report = Report()
        self._schemas = SchemaComparison(old, new, registry)

    def detect(self) -> list[Change]:
        """Changes in the operations that the old document has."""
        new_operations = {
            operation.key: operation
            for operation in document_operations(self._new)
        }
        operations = [
            (old_operation, new_operations.get(old_operation.key))
            for old_operation in document_operations(self._old)
        ]
        for old_operation, new_operation in operations:
            if new_operation is not None:
                for body in _bodies(old_operation, new_operation):
                    self._schemas.compare(body.old, body.new, body.direction)
        for old_operation, new_operation in operations:  # noqa: WPS440
            self._operation(old_operation, new_operation)
        return self._report.changes()

    def _operation(
        self,
        old_operation: Operation,
        new_operation: Operation | None,
    ) -> None:
        if new_operation is None:
            self._report.add(
                Finding(
                    location=old_operation.node.pointer,
                    message='operation removed',
                ),
                direction='request',
                operation=old_operation.label,
            )
            return
        for body in _bodies(old_operation, new_operation):
            for finding in self._schemas.findings(
                body.old,
                body.new,
                body.direction,
            ):
                self._report.add(
                    finding,
                    direction=body.direction,
                    operation=new_operation.label,
                )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Body:
    """A request or a response body with one media type."""

    old: Node
    new: Node
    direction: Direction


def _bodies(old: Operation, new: Operation) -> Iterator[_Body]:
    yield from _media_types(
        old.node.referenced('requestBody'),
        new.node.referenced('requestBody'),
        'request',
    )
    old_responses = old.node.child('responses')
    new_responses = new.node.child('responses')
    for status in old_responses.spec:
        yield from _media_types(
            old_responses.referenced(status),
            new_responses.referenced(status),
            'response',
        )


def _media_types(
    old_owner: Node,
    new_owner: Node,
    direction: Direction,
) -> Iterator[_Body]:
    old_content = old_owner.child(MEDIA_TYPES)
    new_content = new_owner.child(MEDIA_TYPES)
    for media_type in old_content.spec:
        yield _Body(
            old=old_content.referenced(media_type),
            new=new_content.referenced(media_type),
            direction=direction,
        )
