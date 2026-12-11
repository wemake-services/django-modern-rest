"""Parts of an OpenAPI document."""

import dataclasses
from collections.abc import Iterator
from typing import final, get_args
from urllib.parse import quote, unquote

import jsonschema_rs
from typing_extensions import TypeIs

from dmr.openapi.breaking.changes import (
    Direction,
    JsonObject,
    Level,
    ParameterKey,
)
from dmr.openapi.breaking.keywords import (
    EXPLODED_STYLES,
    FORM_LOCATIONS,
    PATH_PARAMETER,
    REFERENCE,
)
from dmr.openapi.breaking.pointers import as_object, join
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from dmr.openapi.objects.parameter import ParameterLocation
from dmr.openapi.objects.path_item import STANDARD_HTTP_METHODS
from dmr.types import Json


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class PairKey:
    """Pointers to the same schema in the old and in the new document."""

    old: str
    new: str


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class ComparedKey:
    """A pair of schemas and the direction they are compared in."""

    direction: Direction
    pair: PairKey


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Node:
    """A part of the document with the JSON pointer to it."""

    spec: JsonObject
    pointer: str
    resolver: jsonschema_rs.Resolver
    exists: bool = True

    def child(self, key: str) -> 'Node':
        """The part under the key."""
        return Node(
            spec=as_object(self.spec.get(key)),
            pointer=join(self.pointer, key),
            resolver=self.resolver,
            exists=key in self.spec,
        )

    def elements(self, key: str) -> list['Node']:
        """The parts in the list under the key."""
        found = self.spec.get(key)
        listed = found if isinstance(found, list) else ()
        return [
            Node(
                spec=element,
                pointer=join(self.pointer, key, index),
                resolver=self.resolver,
            )
            for index, element in enumerate(listed)
            if isinstance(element, dict)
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
class Parameter:
    """A parameter of an operation."""

    node: Node
    location: ParameterLocation
    name: str
    path_names: tuple[str, ...]

    @property
    def key(self) -> ParameterKey:
        """Path parameters are matched by position, others by name."""
        if self.location == 'path' and self.name in self.path_names:
            return self.location, self.path_names.index(self.name)
        if is_case_insensitive(self.location):
            return self.location, self.name.lower()
        return self.location, self.name

    @property
    def label(self) -> str:
        """How messages name the parameter."""
        return f'{self.location} parameter "{self.name}"'

    @property
    def style(self) -> str:
        """How the parameter value is serialized."""
        written = self.node.text('style')
        if written is not None:
            return written
        return 'form' if self.location in FORM_LOCATIONS else 'simple'

    @property
    def is_exploded(self) -> bool:
        """Whether array items and object properties are sent separately."""
        written = self.node.spec.get('explode')
        if isinstance(written, bool):
            return written
        return self.style in EXPLODED_STYLES


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Operation:
    """An API operation."""

    path: str
    method: str
    node: Node
    path_items: tuple[Node, ...]
    document: Node

    @property
    def key(self) -> tuple[str, str]:
        """Path parameters can be renamed freely."""
        return PATH_PARAMETER.sub('{}', self.path), self.method

    @property
    def label(self) -> str:
        """How changes name the operation."""
        verb = self.method.upper()
        return f'{verb} {self.path}'

    @property
    def request_parameters(self) -> dict[ParameterKey, Parameter]:
        """Operation parameters override the path item ones."""
        path_names = tuple(PATH_PARAMETER.findall(self.path))
        return {
            parameter.key: parameter
            for owner in (*self.path_items, self.node)
            for parameter in _described_parameters(owner, path_names)
        }


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Flow:
    """A way to get an OAuth token."""

    name: str
    authorization_url: str | None
    token_url: str | None
    device_authorization_url: str | None


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Credential:
    """
    What a client sends to authenticate.

    Attributes:
        kind: Type of the security scheme.
        location: Where an API key is sent.
        name: Name of an API key, an HTTP authentication scheme,
            an OpenID Connect discovery URL, or a security scheme
            of a type that defines nothing to compare.
        flow: How an OAuth token is obtained.

    """

    kind: str | None
    name: str | None = None
    location: str | None = None
    flow: Flow | None = None

    def described(self, scheme: str) -> str:
        """How messages name the credential of the security scheme."""
        quoted = f'"{scheme}"'
        if self.flow is None:
            return quoted
        return f'{quoted} flow "{self.flow.name}"'  # noqa: WPS237


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class SecurityRequirement:
    """One of the ways to authenticate."""

    schemes: dict[str, Credential]
    credentials: dict[Credential, frozenset[str]]

    def shared_with(self, other: 'SecurityRequirement') -> int:
        """How many credentials both requirements ask for."""
        return len(self.credentials.keys() & other.credentials.keys())

    def names_sending(self, credential: Credential) -> list[str]:
        """Quoted names of the security schemes that send the credential."""
        return [
            f'"{name}"'
            for name, sent in self.schemes.items()
            if sent == credential
        ]

    def names_missing_in(self, other: 'SecurityRequirement') -> list[str]:
        """Schemes for credentials the other requirement does not ask for."""
        return [
            sent.described(name)
            for name, sent in self.schemes.items()
            if sent not in other.credentials
        ]

    def is_satisfied_by(self, client: 'SecurityRequirement') -> bool:
        """Whether the client requirement sends everything this one asks for."""
        return all(
            sent in client.credentials and scopes <= client.credentials[sent]
            for sent, scopes in self.credentials.items()
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class MediaTypePair:
    """Old and new ``content`` keys that describe the same media type."""

    old: str
    new: str


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class StatusPair:
    """Old and new ``responses`` keys that describe the same status code."""

    old: str | None
    new: str


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Finding:
    """A change before it is assigned to operations."""

    location: str
    message: str
    level: Level = 'breaking'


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
        path_items = _path_items(paths.child(path))
        for path_item in path_items:
            yield from _path_item_operations(
                path,
                path_item,
                path_items,
                document,
            )


def _path_item_operations(
    path: str,
    path_item: Node,
    path_items: tuple[Node, ...],
    document: Node,
) -> Iterator[Operation]:
    for method, node in _by_method(path_item).items():
        yield Operation(
            path=path,
            method=method,
            node=node,
            path_items=path_items,
            document=document,
        )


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


def is_case_insensitive(location: str | None) -> bool:
    """Header names are case-insensitive."""
    return location == 'header'


def lowercase(text: str | None) -> str | None:
    """The text in lowercase, if there is any."""
    return None if text is None else text.lower()


def _is_parameter_location(location: Json) -> TypeIs[ParameterLocation]:
    return location in get_args(ParameterLocation)


def _described_parameters(
    owner: Node,
    path_names: tuple[str, ...],
) -> Iterator[Parameter]:
    for element in owner.elements('parameters'):
        node = element.resolved()
        location = node.spec.get('in')
        name = node.spec.get('name')
        # Narrows types, the specification requires both fields:
        if (  # pragma: no branch
            _is_parameter_location(location) and isinstance(name, str)
        ):
            yield Parameter(
                node=node,
                location=location,
                name=name,
                path_names=path_names,
            )


def uri(node: Node) -> str:
    """The absolute reference to the part."""
    base_uri = node.resolver.base_uri
    fragment = quote(node.pointer, safe='/~')
    return f'{base_uri}#{fragment}'
