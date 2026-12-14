"""Changes in operations of two OpenAPI documents."""

from typing import final

import jsonschema_rs

from dmr.openapi.breaking.changes import Change
from dmr.openapi.breaking.documents import document_operations, root
from dmr.openapi.breaking.engine import NEW_URI, OLD_URI
from dmr.openapi.mappers.schema_normalization import DumpedSchema


@final
class Detector:
    """Finds the changes between two OpenAPI documents."""

    __slots__ = ('_new', '_old')

    def __init__(
        self,
        old: DumpedSchema,
        new: DumpedSchema,
        registry: jsonschema_rs.Registry,
    ) -> None:
        """Compare the old document with the new one."""
        self._old = root(old, registry.resolver(OLD_URI))
        self._new = root(new, registry.resolver(NEW_URI))

    def detect(self) -> list[Change]:
        """Changes in the operations that the old document has."""
        kept = {operation.key for operation in document_operations(self._new)}
        return [
            Change(
                location=operation.location,
                message='operation removed',
                operations=(operation.label,),
            )
            for operation in document_operations(self._old)
            if operation.key not in kept
        ]
