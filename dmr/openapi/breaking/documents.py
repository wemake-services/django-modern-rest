"""Parts of an OpenAPI document."""

import dataclasses
from collections.abc import Iterator
from typing import final
from urllib.parse import quote, unquote

import jsonschema_rs

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.keywords import (
    PATH_PARAMETER,
    REFERENCE,
)
from dmr.openapi.breaking.pointers import as_list, as_object, join
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from dmr.openapi.objects.path_item import STANDARD_HTTP_METHODS


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Node:
    """A part of the document with the JSON pointer to it."""

    spec: JsonObject
    pointer: str
    resolver: jsonschema_rs.Resolver

    def child(self, key: str) -> 'Node':
        """The part under the key."""
        return Node(
            spec=as_object(self.spec.get(key)),
            pointer=join(self.pointer, key),
            resolver=self.resolver,
        )

    def elements(self, key: str) -> list['Node']:
        """The parts listed under the key."""
        pointer = join(self.pointer, key)
        return [
            Node(
                spec=as_object(element),
                pointer=join(pointer, index),
                resolver=self.resolver,
            )
            for index, element in enumerate(as_list(self.spec.get(key)))
        ]

    def text(self, key: str) -> str | None:
        """The string under the key."""
        found = self.spec.get(key)
        return found if isinstance(found, str) else None

    def referenced(self, key: str) -> 'Node':
        """The part under the key, with references followed."""
        return self.child(key).resolved()

    def resolved(self) -> 'Node':
        """Follows references to other parts of the document."""
        target = self
        seen: set[str] = set()
        while target.text(REFERENCE) is not None and target.pointer not in seen:
            seen.add(target.pointer)
            target = target.followed()
        return target

    def followed(self) -> 'Node':
        """Follows one reference."""
        reference = self.spec.get(REFERENCE)
        return (
            self.followed_to(reference) if isinstance(reference, str) else self
        )

    def followed_to(self, reference: str) -> 'Node':
        """The part that the reference leads to."""
        found = self.resolver.lookup(reference)
        _, _, fragment = reference.partition('#')
        return Node(
            spec=as_object(found.contents),
            pointer=unquote(fragment),
            resolver=found.resolver,
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Operation:
    """An API operation."""

    path: str
    method: str
    node: Node

    @property
    def key(self) -> tuple[str, str]:
        """Path parameters can be renamed freely."""
        return PATH_PARAMETER.sub('{}', self.path), self.method

    @property
    def label(self) -> str:
        """How changes name the operation."""
        verb = self.method.upper()
        return f'{verb} {self.path}'


def root(document: DumpedSchema, resolver: jsonschema_rs.Resolver) -> Node:
    """The whole document."""
    return Node(spec=document, pointer='', resolver=resolver)


def _path_items(written: Node) -> tuple[Node, ...]:
    """Fields can be written next to a reference to another path item."""
    target = written.resolved()
    return (written,) if target is written else (written, target)


def document_operations(document: Node) -> Iterator[Operation]:
    """All operations of the document."""
    paths = document.child('paths')
    for path in paths.spec:
        for path_item in _path_items(paths.child(path)):
            for method, node in _by_method(path_item).items():
                yield Operation(path=path, method=method, node=node)


def _by_method(path_item: Node) -> dict[str, Node]:
    """Operations of a path item, those with custom methods included."""
    custom = path_item.child('additionalOperations')
    return {
        **{
            method: path_item.child(method)
            for method in path_item.spec
            if method in STANDARD_HTTP_METHODS
        },
        **{method: custom.child(method) for method in custom.spec},
    }


def uri(node: Node) -> str:
    """The absolute reference to the part."""
    base_uri = node.resolver.base_uri
    fragment = quote(node.pointer, safe='/~')
    return f'{base_uri}#{fragment}'
