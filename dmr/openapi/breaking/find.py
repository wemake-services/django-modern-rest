"""Search for changes that break API clients."""

import jsonschema_rs

from dmr.openapi.breaking.changes import Change
from dmr.openapi.breaking.detector import Detector
from dmr.openapi.breaking.engine import schema_registry
from dmr.openapi.config import MIN_OPENAPI_VERSION
from dmr.openapi.mappers.schema_normalization import DumpedSchema


def find_breaking_changes(
    old: DumpedSchema,
    new: DumpedSchema,
) -> list[Change]:
    """
    Find changes in the new OpenAPI schema that break the old API clients.

    Raises:
        ValueError: if the ``openapi`` version of any schema is missing
            or older than ``3.1``, or a reference to an OpenAPI object
            cannot be resolved.

    .. versionadded:: 0.18.0

    """
    for document in (old, new):
        _validate_version(document)
    try:
        return _changes(old, new)
    except jsonschema_rs.ReferencingError as error:
        raise ValueError(
            f'Cannot resolve a schema reference: {error}',
        ) from None


def _changes(old: DumpedSchema, new: DumpedSchema) -> list[Change]:
    return Detector(old, new, schema_registry(old, new)).detect()


def _validate_version(document: DumpedSchema) -> None:
    version = document.get('openapi')
    if not _is_supported(version):
        minimum = '.'.join(map(str, MIN_OPENAPI_VERSION))
        reason = (
            'the "openapi" field is missing'
            if version is None
            else f'got {version}'
        )
        raise ValueError(
            f'Only OpenAPI {minimum}+ schemas are supported, {reason}',
        )


def _is_supported(version: object) -> bool:
    if not isinstance(version, str):
        return False
    try:
        major_minor = tuple(map(int, version.split('.')[:2]))
    except ValueError:
        return False
    return major_minor >= MIN_OPENAPI_VERSION
