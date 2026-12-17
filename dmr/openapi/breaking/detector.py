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
from dmr.openapi.breaking.engine import NEW_URI, OLD_URI, Engine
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
        self._schemas = SchemaComparison(old, new, Engine(registry))

    def detect(self) -> list[Change]:
        """Changes in the operations that the old document has."""
        operations = _paired_operations(self._old, self._new)
        for compared in operations:
            for body in compared.bodies:
                self._schemas.compare(body.old, body.new, body.direction)
        for found in operations:
            self._operation(found)
        return self._report.changes()

    def _operation(self, operation: '_PairedOperation') -> None:
        if operation.new is None:
            self._report.add(
                Finding(
                    location=operation.old.node.pointer,
                    message='operation removed',
                ),
                direction='request',
                operation=operation.old.label,
            )
            return
        for body in operation.bodies:
            for finding in self._schemas.findings(
                body.old,
                body.new,
                body.direction,
            ):
                self._report.add(
                    finding,
                    direction=body.direction,
                    operation=operation.new.label,
                )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Body:
    """A request or a response body with one media type."""

    old: Node
    new: Node
    direction: Direction


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _PairedOperation:
    """An old operation with the new one, if it is still there."""

    old: Operation
    new: Operation | None
    bodies: list[_Body]


def _paired_operations(old: Node, new: Node) -> list[_PairedOperation]:
    new_operations = {
        operation.key: operation for operation in document_operations(new)
    }
    paired: list[_PairedOperation] = []
    for operation in document_operations(old):
        found = new_operations.get(operation.key)
        paired.append(
            _PairedOperation(
                old=operation,
                new=found,
                bodies=[] if found is None else list(_bodies(operation, found)),
            ),
        )
    return paired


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
