"""Changes in operations of two OpenAPI documents."""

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
        self._schemas = SchemaComparison(registry)

    def detect(self) -> list[Change]:
        """Changes in the operations that the old document has."""
        new_operations = {
            operation.key: operation
            for operation in document_operations(self._new)
        }
        for old_operation in document_operations(self._old):
            self._operation(
                old_operation,
                new_operations.get(old_operation.key),
            )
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
        self._media_types(
            old_operation.node.referenced('requestBody'),
            new_operation.node.referenced('requestBody'),
            new_operation,
            'request',
        )
        self._responses(old_operation, new_operation)

    def _responses(self, old: Operation, new: Operation) -> None:
        old_responses = old.node.child('responses')
        new_responses = new.node.child('responses')
        for status in old_responses.spec:
            self._media_types(
                old_responses.referenced(status),
                new_responses.referenced(status),
                new,
                'response',
            )

    def _media_types(
        self,
        old_owner: Node,
        new_owner: Node,
        operation: Operation,
        direction: Direction,
    ) -> None:
        old_content = old_owner.child(MEDIA_TYPES)
        new_content = new_owner.child(MEDIA_TYPES)
        for media_type in old_content.spec:
            for finding in self._schemas.findings(
                old_content.referenced(media_type),
                new_content.referenced(media_type),
                direction,
            ):
                self._report.add(
                    finding,
                    direction=direction,
                    operation=operation.label,
                )
