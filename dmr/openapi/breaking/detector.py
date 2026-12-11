"""Changes in operations of two OpenAPI documents."""

import itertools
from typing import final

import jsonschema_rs

from dmr.openapi.breaking.changes import Change
from dmr.openapi.breaking.comparison import Schemas
from dmr.openapi.breaking.documents import (
    Finding,
    Operation,
    document_operations,
    root,
)
from dmr.openapi.breaking.engine import NEW_URI, OLD_URI
from dmr.openapi.breaking.keywords import MEDIA_TYPES
from dmr.openapi.breaking.media_types import media_type_changes
from dmr.openapi.breaking.messages import Report
from dmr.openapi.breaking.parameters import is_required, parameter_changes
from dmr.openapi.breaking.responses import (
    added_status_message,
    response_changes,
    status_pairs,
)
from dmr.openapi.breaking.security import security_changes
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
        schemas: Schemas,
    ) -> None:
        """Compare the old document with the new one."""
        self._old = root(old, registry.resolver(OLD_URI))
        self._new = root(new, registry.resolver(NEW_URI))
        self._report = Report()
        self._schemas = schemas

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
        self._request(old_operation, new_operation)
        self._request_body(old_operation, new_operation)
        self._responses(old_operation, new_operation)

    def _request(self, old: Operation, new: Operation) -> None:
        for finding in itertools.chain(
            security_changes(old, new),
            parameter_changes(
                old.request_parameters,
                new.request_parameters,
                self._schemas,
            ),
        ):
            self._report.add(
                finding,
                direction='request',
                operation=new.label,
            )

    def _request_body(self, old: Operation, new: Operation) -> None:
        old_body = old.node.referenced('requestBody')
        new_body = new.node.referenced('requestBody')
        if not new_body.exists:
            if old_body.exists:
                self._report.add(
                    Finding(
                        location=old_body.pointer,
                        message='request body removed',
                    ),
                    direction='request',
                    operation=new.label,
                )
            return
        if is_required(new_body) and not is_required(old_body):
            message = (
                'request body became required'
                if old_body.exists
                else 'required request body added'
            )
            self._report.add(
                Finding(location=new_body.pointer, message=message),
                direction='request',
                operation=new.label,
            )
        for finding in media_type_changes(
            old_body.child(MEDIA_TYPES),
            new_body.child(MEDIA_TYPES),
            'request',
            self._schemas,
        ):
            self._report.add(
                finding,
                direction='request',
                operation=new.label,
            )

    def _responses(self, old: Operation, new: Operation) -> None:
        old_responses = old.node.child('responses')
        new_responses = new.node.child('responses')
        for pair in status_pairs(old_responses.spec, new_responses.spec):
            new_response = new_responses.referenced(pair.new)
            if pair.old is None:
                self._report.add(
                    Finding(
                        location=new_response.pointer,
                        message=added_status_message(pair.new),
                    ),
                    direction='response',
                    operation=new.label,
                )
                continue
            for finding in response_changes(
                old_responses.referenced(pair.old),
                new_response,
                self._schemas,
            ):
                self._report.add(
                    finding,
                    direction='response',
                    operation=new.label,
                )
