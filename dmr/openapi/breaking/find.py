"""Search for changes that break API clients."""

import copy
import dataclasses
import json
from collections.abc import Iterable
from typing import final
from urllib.parse import quote

import jsonschema_rs

from dmr.openapi.breaking.changes import Change, JsonObject
from dmr.openapi.breaking.comparison import SchemaComparison
from dmr.openapi.breaking.declared import (
    ComparedSchemas,
    declared_alike,
    found_at,
)
from dmr.openapi.breaking.detector import Detector
from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.engine import NEW_URI, OLD_URI, schema_registry
from dmr.openapi.breaking.keywords import (
    ANCHOR,
    DATA_KEYWORDS,
    IDENTIFIER,
    REFERENCE,
    SCHEMA,
)
from dmr.openapi.breaking.pointers import as_object, is_list, is_object, join
from dmr.openapi.config import MIN_OPENAPI_VERSION
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from dmr.types import Json


def find_breaking_changes(
    old: DumpedSchema,
    new: DumpedSchema,
) -> list[Change]:
    """
    Find changes in the new OpenAPI schema that break the old API clients.

    Raises:
        ValueError: if the ``openapi`` version of any schema is missing
            or older than ``3.1``, or a schema reference cannot be resolved.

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
    old = _referring_by_pointer(old)
    new = _referring_by_pointer(new)
    compared = _compared_schemas(old, new)
    described = _described_alike(old, new, compared.undescribed)
    old, new = declared_alike(described.old, described.new, compared)
    return [
        dataclasses.replace(
            change,
            location=described.locations.get(change.location, change.location),
        )
        for change in _detected(old, new)
    ]


@final
class _NamedSchemas:
    """Pointers to the schemas that declare ``$anchor`` or ``$id``."""

    __slots__ = ('anchors', 'identifiers')

    def __init__(self) -> None:
        self.anchors: dict[str, list[str]] = {}
        self.identifiers: dict[str, str] = {}

    def collect(self, found: Json, pointer: str) -> None:
        nested: Iterable[tuple[str | int, Json]] = ()
        if is_list(found):
            nested = enumerate(found)
        elif is_object(found):
            self._declare(found, pointer)
            nested = [
                (keyword, inner)
                for keyword, inner in found.items()
                if keyword not in DATA_KEYWORDS
            ]
        for key, element in nested:
            self.collect(element, join(pointer, key))

    def pointer(self, reference: str, base: str) -> str | None:
        """Where a reference leads from a schema with the given base."""
        identifier, _, fragment = reference.partition('#')
        if identifier and identifier not in self.identifiers:
            return None
        base = self.identifiers.get(identifier, base)
        if not fragment or fragment.startswith('/'):
            return f'{base}{fragment}'
        declared = self.anchors.get(fragment, [])
        return declared[0] if len(declared) == 1 else None

    def rewritten(self, found: Json, base: str, pointer: str) -> Json:
        """References as pointers from the document root."""
        if is_list(found):
            return [
                self.rewritten(element, base, join(pointer, index))
                for index, element in enumerate(found)
            ]
        if not is_object(found):
            return found
        if isinstance(found.get(IDENTIFIER), str):
            base = pointer
        return {
            keyword: self._keyword(keyword, inner, base, pointer)
            for keyword, inner in found.items()
        }

    def _declare(self, schema: JsonObject, pointer: str) -> None:
        anchor = schema.get(ANCHOR)
        if isinstance(anchor, str):
            self.anchors.setdefault(anchor, []).append(pointer)
        identifier = schema.get(IDENTIFIER)
        if isinstance(identifier, str):
            self.identifiers[identifier] = pointer

    def _keyword(
        self,
        keyword: str,
        found: Json,
        base: str,
        pointer: str,
    ) -> Json:
        if keyword in DATA_KEYWORDS:
            return found
        if keyword == REFERENCE and isinstance(found, str):
            target = self.pointer(found, base)
            return found if target is None else f'#{quote(target, safe="/~")}'
        return self.rewritten(found, base, join(pointer, keyword))


def _referring_by_pointer(document: DumpedSchema) -> DumpedSchema:
    """A document where references name no ``$anchor`` or ``$id``."""
    dumped = json.dumps(document)
    if ANCHOR not in dumped and IDENTIFIER not in dumped:
        return document
    named = _NamedSchemas()
    named.collect(document, '')
    return as_object(named.rewritten(document, '', ''))


def _detected(old: DumpedSchema, new: DumpedSchema) -> list[Change]:
    registry = schema_registry(old, new)
    return Detector(old, new, registry, SchemaComparison(registry)).detect()


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _DescribedAlike:
    """Documents where a schema is missing on both sides or on neither.

    Attributes:
        old: Old document.
        new: New document.
        locations: Where the new document has no schema, by the location
            of the schema that stands for it.

    """

    old: DumpedSchema
    new: DumpedSchema
    locations: dict[str, str]


def _compared_schemas(old: DumpedSchema, new: DumpedSchema) -> ComparedSchemas:
    compared = ComparedSchemas()
    Detector(old, new, schema_registry(old, new), compared).detect()
    return compared


def _described_alike(
    old: DumpedSchema,
    new: DumpedSchema,
    undescribed: list[Node],
) -> _DescribedAlike:
    """Anything is allowed where no schema says otherwise."""
    if not undescribed:
        return _DescribedAlike(old=old, new=new, locations={})
    documents = {OLD_URI: copy.deepcopy(old), NEW_URI: copy.deepcopy(new)}
    locations: dict[str, str] = {}
    for owner in undescribed:
        base_uri = owner.resolver.base_uri
        as_object(found_at(documents[base_uri], owner.pointer))[SCHEMA] = {}
        if base_uri == NEW_URI:
            locations[f'#{join(owner.pointer, SCHEMA)}'] = f'#{owner.pointer}'
    return _DescribedAlike(
        old=documents[OLD_URI],
        new=documents[NEW_URI],
        locations=locations,
    )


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
