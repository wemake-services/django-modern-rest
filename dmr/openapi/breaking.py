import contextlib
import copy
import dataclasses
import functools
import itertools
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from typing import Final, Literal, TypeAlias, final, get_args
from urllib.parse import quote, unquote

from django.http.request import MediaType
from typing_extensions import TypeIs

try:
    import jsonschema_rs
except ImportError:  # pragma: no cover
    print(  # noqa: WPS421
        'Looks like `jsonschema-rs` is not installed, '
        "consider using `pip install 'django-modern-rest[openapi]'`",
    )
    raise

from dmr.internal.compat import frozen
from dmr.openapi.config import MIN_OPENAPI_VERSION
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from dmr.openapi.objects.parameter import ParameterLocation
from dmr.openapi.objects.path_item import STANDARD_HTTP_METHODS
from dmr.types import Json

Direction: TypeAlias = Literal['request', 'response']
Level: TypeAlias = Literal['breaking', 'unknown']
_JsonObject: TypeAlias = dict[str, Json]
_ParameterKey: TypeAlias = tuple[str, str | int]

_PATH_PARAMETER: Final = re.compile(r'\{([^}]+)\}')
_EXTENSION_PREFIX: Final = 'x-'
_DEFAULT_STATUS: Final = 'default'
_STATUS_RANGE_SUFFIX: Final = 'XX'
_WILDCARD: Final = '*'
_SECURITY: Final = 'security'
_PROPERTIES: Final = 'properties'
_PATTERNS: Final = 'patternProperties'
_FIRST_ITEMS: Final = 'prefixItems'
_EACH_ITEM: Final = 'items'
_ALTERNATIVES: Final = 'anyOf'
_EXCLUSIVE: Final = 'oneOf'
_REFERENCE: Final = '$ref'
_REQUIRED: Final = 'required'
_ALL_OF: Final = 'allOf'
_UNDECLARED: Final = 'additionalProperties'
_REFERENCE_KEYWORDS: Final = frozenset((_REFERENCE, '$dynamicRef'))
_SCALAR_TYPES: Final = frozenset((
    'string',
    'number',
    'integer',
    'boolean',
    'null',
))
# The "simple" style serializes arrays the same way with any "explode":
_SCALAR_OR_ARRAY_TYPES: Final = _SCALAR_TYPES | {'array'}
# A change is located through at most this many pairs of schemas:
_MAX_COMPARED: Final = 64
# Values of these keywords are data, not schemas:
_DATA_KEYWORDS: Final = frozenset((
    'const',
    'enum',
    'default',
    'example',
    'examples',
))
# Values of these keywords are schemas by name:
_NAMED_SCHEMAS: Final = frozenset((_PROPERTIES, 'dependentSchemas'))
_ANNOTATIONS: Final = frozenset((
    'title',
    'description',
    'deprecated',
    'default',
    'examples',
    'readOnly',
    'writeOnly',
))
# Keywords of an object schema that can accept any undeclared property:
_OWN_PROPERTIES: Final = frozenset((
    'type',
    _PROPERTIES,
    _REQUIRED,
    _UNDECLARED,
    'dependentRequired',
    'minProperties',
    'maxProperties',
))
_FORM_LOCATIONS: Final[frozenset[ParameterLocation]] = frozenset((
    'query',
    'cookie',
))
_PREFIXED_STYLES: Final = frozenset(('label', 'matrix'))
_EXPLODED_STYLES: Final = frozenset(('form', 'cookie'))
_CONTENT_TYPE: Final = 'content-type'
_SCHEMA: Final = 'schema'
_ANCHOR: Final = '$anchor'
_IDENTIFIER: Final = '$id'
_MEDIA_TYPES: Final = 'content'
_SCHEMA_KEYWORDS: Final = (_SCHEMA, 'itemSchema')
_DESCRIBED_BY: Final = frozenset((*_SCHEMA_KEYWORDS, _MEDIA_TYPES))
_OLD_URI: Final = 'urn:dmr:old'
_NEW_URI: Final = 'urn:dmr:new'
_DRAFT: Final = jsonschema_rs.Draft202012
_Containment: Final = jsonschema_rs.canonical.Containment
_Satisfiability: Final = jsonschema_rs.canonical.Satisfiability
# Levels by whether unaffected types cover everything a schema accepts:
_STRUCTURED_LEVELS: Final[Mapping[object, 'Level | None']] = frozen({
    _Containment.YES: None,
    _Containment.NO: 'breaking',
    _Containment.UNKNOWN: 'unknown',
})


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    """
    A change that old API clients might not survive.

    Attributes:
        level: ``'breaking'`` when the change is proven to break clients,
            ``'unknown'`` when it can't be proven either way.
        direction: Whether requests or responses are affected.
        location: ``#`` and a JSON pointer to the changed part of the new
            schema, or of the old one when the part is removed.
        message: What has changed.
        operations: Affected API operations.

    .. versionadded:: 0.18.0

    """

    level: Level
    direction: Direction
    location: str
    message: str
    operations: tuple[str, ...]


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _PairKey:
    old: str
    new: str


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _ComparedKey:
    direction: Direction
    pair: _PairKey


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Node:
    """A part of the document with the JSON pointer to it."""

    spec: _JsonObject
    pointer: str
    resolver: jsonschema_rs.Resolver
    exists: bool = True

    def child(self, key: str) -> '_Node':
        return _Node(
            spec=_as_object(self.spec.get(key)),
            pointer=_join(self.pointer, key),
            resolver=self.resolver,
            exists=key in self.spec,
        )

    def elements(self, key: str) -> list['_Node']:
        found = self.spec.get(key)
        listed = found if isinstance(found, list) else ()
        return [
            _Node(
                spec=element,
                pointer=_join(self.pointer, key, index),
                resolver=self.resolver,
            )
            for index, element in enumerate(listed)
            if isinstance(element, dict)
        ]

    def text(self, key: str) -> str | None:
        found = self.spec.get(key)
        return found if isinstance(found, str) else None

    def referenced(self, key: str) -> '_Node':
        return self.child(key).resolved()

    def resolved(self) -> '_Node':
        """Follows references to other parts of the document."""
        target = self
        seen: set[str] = set()
        while (
            target.text(_REFERENCE) is not None and target.pointer not in seen
        ):
            seen.add(target.pointer)
            target = target.followed()
        return target

    def followed(self) -> '_Node':
        """Follows one reference."""
        reference = self.spec.get(_REFERENCE)
        return (
            self.followed_to(reference) if isinstance(reference, str) else self
        )

    def followed_to(self, reference: str) -> '_Node':
        found = self.resolver.lookup(reference)
        _, _, fragment = reference.partition('#')
        return _Node(
            spec=_as_object(found.contents),
            pointer=unquote(fragment),
            resolver=found.resolver,
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Parameter:
    node: _Node
    location: ParameterLocation
    name: str
    path_names: tuple[str, ...]

    @property
    def key(self) -> _ParameterKey:
        """Path parameters are matched by position, others by name."""
        if self.location == 'path' and self.name in self.path_names:
            return self.location, self.path_names.index(self.name)
        if _is_case_insensitive(self.location):
            return self.location, self.name.lower()
        return self.location, self.name

    @property
    def label(self) -> str:
        return f'{self.location} parameter "{self.name}"'

    @property
    def style(self) -> str:
        written = self.node.text('style')
        if written is not None:
            return written
        return 'form' if self.location in _FORM_LOCATIONS else 'simple'

    @property
    def is_exploded(self) -> bool:
        written = self.node.spec.get('explode')
        if isinstance(written, bool):
            return written
        return self.style in _EXPLODED_STYLES


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Operation:
    path: str
    method: str
    node: _Node
    path_items: tuple[_Node, ...]
    document: _Node

    @property
    def key(self) -> tuple[str, str]:
        """Path parameters can be renamed freely."""
        return _PATH_PARAMETER.sub('{}', self.path), self.method

    @property
    def label(self) -> str:
        verb = self.method.upper()
        return f'{verb} {self.path}'

    @property
    def request_parameters(self) -> dict[_ParameterKey, _Parameter]:
        """Operation parameters override the path item ones."""
        path_names = tuple(_PATH_PARAMETER.findall(self.path))
        return {
            parameter.key: parameter
            for owner in (*self.path_items, self.node)
            for parameter in _described_parameters(owner, path_names)
        }


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Flow:
    """A way to get an OAuth token."""

    name: str
    authorization_url: str | None
    token_url: str | None
    device_authorization_url: str | None


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Credential:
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
    flow: _Flow | None = None

    def described(self, scheme: str) -> str:
        quoted = f'"{scheme}"'
        if self.flow is None:
            return quoted
        return f'{quoted} flow "{self.flow.name}"'  # noqa: WPS237


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _SecurityRequirement:
    """One of the ways to authenticate."""

    schemes: dict[str, _Credential]
    credentials: dict[_Credential, frozenset[str]]

    def shared_with(self, other: '_SecurityRequirement') -> int:
        return len(self.credentials.keys() & other.credentials.keys())

    def names_sending(self, credential: _Credential) -> list[str]:
        return [
            f'"{name}"'
            for name, sent in self.schemes.items()
            if sent == credential
        ]

    def names_missing_in(self, other: '_SecurityRequirement') -> list[str]:
        """Schemes for credentials the other requirement does not ask for."""
        return [
            sent.described(name)
            for name, sent in self.schemes.items()
            if sent not in other.credentials
        ]

    def is_satisfied_by(self, client: '_SecurityRequirement') -> bool:
        return all(
            sent in client.credentials and scopes <= client.credentials[sent]
            for sent, scopes in self.credentials.items()
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _MediaTypePair:
    """Old and new ``content`` keys that describe the same media type."""

    old: str
    new: str


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _StatusPair:
    """Old and new ``responses`` keys that describe the same status code."""

    old: str | None
    new: str


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Finding:
    location: str
    message: str
    level: Level = 'breaking'


def _is_same(old: object, new: object) -> bool:
    """Values are equal when their types are equal too."""
    if _is_object(old) and _is_object(new):
        return old.keys() == new.keys() and all(
            _is_same(old_nested, new[key]) for key, old_nested in old.items()
        )
    if _is_list(old) and _is_list(new):
        has_same_length = len(old) == len(new)
        return has_same_length and all(map(_is_same, old, new))
    return (old.__class__, old) == (new.__class__, new)


def _references(found: Json) -> Iterator[str]:
    """Reference strings at any depth, those inside data keywords included."""
    nested: Iterable[Json] = ()
    if isinstance(found, dict):
        yield from (
            reference
            for keyword, reference in found.items()
            if keyword in _REFERENCE_KEYWORDS and isinstance(reference, str)
        )
        nested = found.values()
    elif isinstance(found, list):
        nested = found
    for element in nested:
        yield from _references(element)


@functools.cache
def _of_types(types: frozenset[str]) -> jsonschema_rs.CanonicalSchema:
    return jsonschema_rs.canonicalize(
        {'type': sorted(types)},
        draft=_DRAFT,
        validate_formats=True,
    )


def _declares_only(schema: _Node, types: frozenset[str]) -> bool:
    """Whether ``type`` allows nothing but the given types."""
    declared = schema.spec.get('type')
    listed = declared if isinstance(declared, list) else [declared]
    return all(
        isinstance(allowed, str) and allowed in types for allowed in listed
    )


def _target(schema: _Node) -> _Node:
    """Other keywords next to a reference apply together with its target."""
    seen: set[str] = set()
    while _has_only_reference(schema) and schema.pointer not in seen:
        seen.add(schema.pointer)
        schema = schema.followed()
    return schema


def _has_only_reference(schema: _Node) -> bool:
    return schema.text(_REFERENCE) is not None and _has_only(
        schema.spec,
        {_REFERENCE},
    )


def _has_only(schema: _JsonObject, keywords: Set[str]) -> bool:
    """Whether nothing else limits the value: extensions do not."""
    return all(
        keyword in keywords
        or keyword in _ANNOTATIONS
        or keyword.startswith(_EXTENSION_PREFIX)
        for keyword in schema
    )


def _has_same(old: _JsonObject, new: _JsonObject, keyword: str) -> bool:
    """Whether the keyword describes the same names or positions."""
    old_described = old.get(keyword)
    new_described = new.get(keyword)
    return (
        len(_as_list(old_described)) == len(_as_list(new_described))
        and _as_object(old_described).keys() == _as_object(new_described).keys()
    )


def _alternatives(schema: _Node) -> list[_Node]:
    """Schemas under ``anyOf`` that nothing else limits, or ``oneOf``."""
    if _has_only(schema.spec, {_ALTERNATIVES}):
        return schema.elements(_ALTERNATIVES)
    return schema.elements(_EXCLUSIVE)


def _referring(schemas: list[_Node]) -> dict[str, _Node]:
    """Schemas with a reference, by the reference."""
    return {
        reference: schema
        for schema in schemas
        if (reference := schema.text(_REFERENCE)) is not None
    }


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _NestedKeyword:
    """A keyword with one schema for values other keywords do not describe."""

    name: str
    described_by: tuple[str, ...]

    def is_shared(self, old: _JsonObject, new: _JsonObject) -> bool:
        """Whether both schemas exist and apply to the same values."""
        old_schema = old.get(self.name)
        new_schema = new.get(self.name)
        if not (_is_object(old_schema) and _is_object(new_schema)):
            return False
        return all(
            _has_same(old, new, keyword) for keyword in self.described_by
        )


_NESTED_KEYWORDS: Final = (
    _NestedKeyword(name=_EACH_ITEM, described_by=(_FIRST_ITEMS,)),
    _NestedKeyword(
        name='additionalProperties',
        described_by=(_PROPERTIES, _PATTERNS),
    ),
)


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _SchemaPair:
    """The same schema in the old and in the new document."""

    old: _Node
    new: _Node

    @property
    def key(self) -> _PairKey:
        return _PairKey(old=self.old.pointer, new=self.new.pointer)

    @property
    def shared_properties(self) -> list[str]:
        old_properties = self.old.spec.get(_PROPERTIES)
        new_properties = self.new.spec.get(_PROPERTIES)
        if not (_is_object(old_properties) and _is_object(new_properties)):
            return []
        return [name for name in old_properties if name in new_properties]

    @property
    def shared_keywords(self) -> list[str]:
        return [
            keyword.name
            for keyword in _NESTED_KEYWORDS
            if keyword.is_shared(self.old.spec, self.new.spec)
        ]

    @property
    def shared_first_items(self) -> list['_SchemaPair']:
        old_items = self.old.elements(_FIRST_ITEMS)
        new_items = self.new.elements(_FIRST_ITEMS)
        if len(old_items) != len(new_items):
            return []
        return [
            _SchemaPair(old=old_item, new=new_item)
            for old_item, new_item in zip(old_items, new_items, strict=True)
        ]

    @property
    def shared_alternatives(self) -> list['_SchemaPair']:
        """Alternatives that refer to the same schema on both sides."""
        new_alternatives = _referring(_alternatives(self.new))
        return [
            _SchemaPair(old=alternative, new=new_alternatives[reference])
            for reference, alternative in _referring(
                _alternatives(self.old),
            ).items()
            if reference in new_alternatives
        ]

    def nested(self) -> Iterator['_SchemaPair']:
        old_properties = self.old.child(_PROPERTIES)
        new_properties = self.new.child(_PROPERTIES)
        for name in self.shared_properties:
            yield _SchemaPair(
                old=old_properties.child(name),
                new=new_properties.child(name),
            )
        for keyword in self.shared_keywords:
            yield _SchemaPair(
                old=self.old.child(keyword),
                new=self.new.child(keyword),
            )
        yield from self.shared_first_items


@final
class _Alternatives:
    """Checks whether ``oneOf`` accepts values that match several schemas."""

    __slots__ = ('_exclusive', '_registry')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        self._registry = registry
        self._exclusive: dict[str, bool] = {}

    def accept_any(self, *schemas: _Node) -> bool:
        """Whether no schema rejects a value that matches several ``oneOf``."""
        return all(
            _EXCLUSIVE not in schema.spec or self._is_exclusive(schema)
            for schema in schemas
        )

    def _is_exclusive(self, schema: _Node) -> bool:
        """Whether ``oneOf`` accepts whatever matches any of its schemas."""
        reference = _uri(schema)
        if reference not in self._exclusive:
            self._exclusive[reference] = self._covers_any(schema)
        return self._exclusive[reference]

    def _covers_any(self, schema: _Node) -> bool:
        matching_any = dataclasses.replace(
            schema,
            spec={_ALTERNATIVES: schema.spec[_EXCLUSIVE]},
        )
        try:
            containment = _canonicalize_rest(schema, self._registry).covers(
                _canonicalize_rest(matching_any, self._registry),
            )
        except ValueError:
            return False
        return containment == _Containment.YES


@final
class _UnchangedSchemas:
    """Finds schemas that are written the same way on both sides."""

    __slots__ = ('_same_targets',)

    def __init__(self) -> None:
        # Whether everything a reference leads to is equal on both sides:
        self._same_targets: dict[str, bool] = {}

    def includes(self, old: _Node, new: _Node) -> bool:
        """Equal schemas with equal reference targets accept the same values."""
        return _is_same(old.spec, new.spec) and all(
            self._has_same_targets(old, new, reference)
            for reference in _references(old.spec)
        )

    def _has_same_targets(self, old: _Node, new: _Node, reference: str) -> bool:
        followed: set[str] = set()
        pending = [reference]
        while pending:
            found = pending.pop()
            if found in followed or self._same_targets.get(found):
                continue
            followed.add(found)
            old_target = _looked_up(old, found)
            if self._same_targets.get(found) is False or not _is_same(
                old_target,
                _looked_up(new, found),
            ):
                self._same_targets.update({reference: False, found: False})
                return False
            pending.extend(_references(_as_object(old_target)))
        self._same_targets.update(dict.fromkeys(followed, True))
        return True


@final
class _Differences:
    """Finds the schemas that differ behind references and alternatives."""

    __slots__ = ('_alternatives', '_resolved', 'followed', 'unchanged')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        self._alternatives = _Alternatives(registry)
        self._resolved: dict[_PairKey, _SchemaPair] = {}
        self.followed: set[_PairKey] = set()
        self.unchanged = _UnchangedSchemas()

    def resolved(self, written: _SchemaPair) -> _SchemaPair:
        """The schemas that differ: reference targets or one alternative.

        A schema replaced with another one is compared where it is used.
        """
        if written.key not in self._resolved:
            self._resolved[written.key] = self._resolve(written)
        return self._resolved[written.key]

    def shared_alternatives(self, pair: _SchemaPair) -> list[_SchemaPair]:
        """Alternatives to compare one by one."""
        shared = pair.shared_alternatives
        if shared and self._alternatives.accept_any(pair.old, pair.new):
            return shared
        return []

    def nested(self, pair: _SchemaPair) -> list[_SchemaPair]:
        """Schemas that both sides have for the same part of a value."""
        return [*pair.nested(), *self.shared_alternatives(pair)]

    def _resolve(self, pair: _SchemaPair) -> _SchemaPair:
        resolved: set[_PairKey] = set()
        while pair.key not in resolved:
            resolved.add(pair.key)
            old = _target(pair.old)
            new = _target(pair.new)
            if old.pointer != new.pointer:
                break
            pair = self._changed_alternative(old, new) or _SchemaPair(
                old=old,
                new=new,
            )
        self.followed.update(resolved)
        return pair

    def _changed_alternative(
        self,
        old: _Node,
        new: _Node,
    ) -> _SchemaPair | None:
        """The only pair of alternatives that is not the same on both sides."""
        added = _alternatives(new)
        changed: list[_Node] = []
        for alternative in _alternatives(old):
            kept = next(
                (
                    found
                    for found in added
                    if self.unchanged.includes(alternative, found)
                ),
                None,
            )
            if kept is None:
                changed.append(alternative)
            else:
                added.remove(kept)
        if len(changed) != 1 or len(added) != 1:
            return None
        if not self._alternatives.accept_any(old, new):
            return None
        return _SchemaPair(old=changed[0], new=added[0])


def _looked_up(schema: _Node, reference: str) -> object:
    """Nothing for a reference-like string that leads nowhere."""
    try:
        return schema.resolver.lookup(reference).contents
    except jsonschema_rs.ReferencingError:
        return None


def _is_undescribed(owner: _Node) -> bool:
    """Whether nothing describes the values, so any value is allowed."""
    return owner.spec.keys().isdisjoint(_DESCRIBED_BY)


def _schema_pairs(old_owner: _Node, new_owner: _Node) -> Iterator[_SchemaPair]:
    """Schemas missing on either side are not compared."""
    for keyword in _SCHEMA_KEYWORDS:
        pair = _SchemaPair(
            old=old_owner.child(keyword),
            new=new_owner.child(keyword),
        )
        if pair.old.exists and pair.new.exists:
            yield pair


def _compared(pair: _SchemaPair, direction: Direction) -> _ComparedKey:
    return _ComparedKey(direction=direction, pair=pair.key)


@final
class _Levels:
    """Compares JSON Schemas as sets of values they accept."""

    __slots__ = ('_canonical', '_levels', '_registry')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        self._registry = registry
        self._levels: dict[_ComparedKey, Level | None] = {}
        self._canonical: dict[str, jsonschema_rs.CanonicalSchema] = {}

    def level(self, pair: _SchemaPair, direction: Direction) -> Level | None:
        compared = _compared(pair, direction)
        if compared not in self._levels:
            self._levels[compared] = self._level(pair, direction)
        return self._levels[compared]

    def cause_level(
        self,
        cause: _SchemaPair,
        level: Level,
        direction: Direction,
        *,
        is_only: bool,
    ) -> Level:
        """Unknown for one of several nested schemas with a different level."""
        if is_only or self.level(cause, direction) == level:
            return level
        return 'unknown'

    def canonicalize(self, schema: _Node) -> jsonschema_rs.CanonicalSchema:
        reference = _uri(schema)
        if reference not in self._canonical:
            self._canonical[reference] = jsonschema_rs.canonicalize(
                {_REFERENCE: reference},
                registry=self._registry,
                draft=_DRAFT,
                validate_formats=True,
            )
        return self._canonical[reference]

    def message(
        self,
        pair: _SchemaPair,
        level: Level,
        direction: Direction,
    ) -> str:
        """Says what exactly changed when the change is simple."""
        replaced = _replaced(pair)
        if level == 'unknown':
            changed = replaced or 'schema changed'
            return f'{changed}, compatibility unknown'
        explained = None
        with contextlib.suppress(jsonschema_rs.canonical.CanonicalizationError):
            explained = self._explained(pair, direction)
        return explained or replaced or _DIRECTION_MESSAGES[direction]

    def _explained(
        self,
        pair: _SchemaPair,
        direction: Direction,
    ) -> str | None:
        """Requests lose accepted values, responses gain returned ones."""
        wider, narrower = (
            (pair.old, pair.new)
            if direction == 'request'
            else (pair.new, pair.old)
        )
        accepted = self.canonicalize(wider)
        kept = self.canonicalize(narrower)
        subject = _named(_defined(accepted.subtract(kept)), _defined(accepted))
        if subject is not None:
            return subject.message(direction)
        return next(
            (
                limit.messages[direction]
                for limit in _object_limits(_target(wider), _target(narrower))
                if _is_limited_to(
                    accepted,
                    kept,
                    _canonical_limit(limit.schema, self._registry),
                )
            ),
            None,
        )

    def _level(self, pair: _SchemaPair, direction: Direction) -> Level | None:
        try:
            containment = _containment(
                self.canonicalize(pair.old),
                self.canonicalize(pair.new),
                direction,
            )
        except jsonschema_rs.canonical.CanonicalizationError:
            containment = _Containment.UNKNOWN
        return _as_level(containment)


def _canonical_limit(
    limit: _JsonObject,
    registry: jsonschema_rs.Registry,
) -> jsonschema_rs.CanonicalSchema:
    return jsonschema_rs.canonicalize(
        limit,
        registry=registry,
        draft=_DRAFT,
        validate_formats=True,
    )


def _is_limited_to(
    accepted: jsonschema_rs.CanonicalSchema,
    kept: jsonschema_rs.CanonicalSchema,
    limit: jsonschema_rs.CanonicalSchema,
) -> bool:
    """Whether some values satisfy the limit and all of them are kept."""
    limited = accepted.intersect(limit)
    if limited.satisfiability() == _Satisfiability.NO:
        return False
    return kept.covers(limited) == _Containment.YES


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Step:
    """A property or the items a nested schema describes."""

    property_name: str | None = None

    def holding(self, nested: _JsonObject) -> _JsonObject:
        """Values that hold a nested value at this step."""
        if self.property_name is None:
            return {'type': 'array', 'minItems': 1, _EACH_ITEM: nested}
        return {
            'type': 'object',
            _REQUIRED: [self.property_name],
            _PROPERTIES: {self.property_name: nested},
        }

    def within(self, pair: _SchemaPair) -> _SchemaPair:
        if self.property_name is None:
            return _SchemaPair(
                old=pair.old.child(_EACH_ITEM),
                new=pair.new.child(_EACH_ITEM),
            )
        return _SchemaPair(
            old=pair.old.child(_PROPERTIES).child(self.property_name),
            new=pair.new.child(_PROPERTIES).child(self.property_name),
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Reached:
    pair: _SchemaPair
    steps: list[_Step]

    def nested(self) -> Iterator['_Reached']:
        """Schemas of the properties and items both sides describe."""
        steps = [
            _Step(property_name=name) for name in self.pair.shared_properties
        ]
        if _EACH_ITEM in self.pair.shared_keywords and not (
            self.pair.old.elements(_FIRST_ITEMS)
            or self.pair.new.elements(_FIRST_ITEMS)
        ):
            steps.append(_Step())
        for step in steps:
            yield _Reached(
                pair=step.within(self.pair),
                steps=[*self.steps, step],
            )

    def alternatives(self) -> Iterator['_Reached']:
        """Alternatives both sides refer to, reached by the same steps."""
        for alternative in self.pair.shared_alternatives:
            yield _Reached(pair=alternative, steps=self.steps)


def _steps_to(
    whole: _SchemaPair,
    cause: _PairKey,
    *,
    through_alternatives: bool,
) -> list[_Step] | None:
    """Properties and items that lead to the schema on both sides.

    A value has to match the schema of each property and item it holds,
    and may match another alternative instead of the one it is in.
    """
    pending = [_Reached(pair=whole, steps=[])]
    seen: set[_PairKey] = set()
    while pending:
        reached = pending.pop()
        pair = _SchemaPair(
            old=_target(reached.pair.old),
            new=_target(reached.pair.new),
        )
        if pair.key == cause:
            return reached.steps
        if pair.key not in seen:
            seen.add(pair.key)
            found = _Reached(pair=pair, steps=reached.steps)
            pending.extend(found.nested())
            if through_alternatives:
                pending.extend(found.alternatives())
    return None


@final
class _Witnesses:
    """Finds values that show a nested change breaks the whole schema."""

    __slots__ = ('_levels', '_registry')

    def __init__(
        self,
        registry: jsonschema_rs.Registry,
        levels: _Levels,
    ) -> None:
        self._registry = registry
        self._levels = levels

    def level(
        self,
        whole: _SchemaPair,
        cause: _SchemaPair,
        level: Level,
        direction: Direction,
    ) -> Level:
        """Breaking when the whole schema loses a value the cause loses."""
        if (
            level != 'unknown'
            or self._levels.level(cause, direction) != 'breaking'
        ):
            return level
        steps = _steps_to(whole, cause.key, through_alternatives=False)
        if steps is None:
            return level
        if direction == 'response':
            whole = _SchemaPair(old=whole.new, new=whole.old)
            cause = _SchemaPair(old=cause.new, new=cause.old)
        try:
            taken = self._taken(whole, cause, steps)
        except ValueError:
            return level
        if taken.satisfiability() == _Satisfiability.YES:
            return 'breaking'
        return level

    def losing(
        self,
        whole: _SchemaPair,
        causes: list[_SchemaPair],
        level: Level,
        direction: Direction,
    ) -> list[_SchemaPair]:
        """Causes without those whose lost values the whole schema keeps."""
        if level != 'breaking' or len(causes) == 1:
            return causes
        return [
            cause
            for cause in causes
            if not self._is_kept(whole, cause, direction)
        ] or causes

    def _is_kept(
        self,
        whole: _SchemaPair,
        cause: _SchemaPair,
        direction: Direction,
    ) -> bool:
        """Whether the whole schema keeps every value the cause loses."""
        steps = _steps_to(whole, cause.key, through_alternatives=True)
        if steps is None:
            return False
        if direction == 'response':
            whole = _SchemaPair(old=whole.new, new=whole.old)
            cause = _SchemaPair(old=cause.new, new=cause.old)
        lost = None
        with contextlib.suppress(ValueError):
            lost = self._taken(whole, cause, steps).subtract(
                self._levels.canonicalize(whole.new),
            )
        return lost is not None and lost.satisfiability() == _Satisfiability.NO

    def _taken(
        self,
        whole: _SchemaPair,
        cause: _SchemaPair,
        steps: list[_Step],
    ) -> jsonschema_rs.CanonicalSchema:
        """Old values that hold a value only the old nested schema accepts."""
        witness: _JsonObject = {
            _ALL_OF: [
                {_REFERENCE: _uri(cause.old)},
                {'not': {_REFERENCE: _uri(cause.new)}},
            ],
        }
        for step in reversed(steps):
            witness = step.holding(witness)
        return self._levels.canonicalize(whole.old).intersect(
            _canonical_limit(witness, self._registry),
        )


@final
class _Rests:
    """Compares schemas without what both sides have nested in them."""

    __slots__ = ('_differences', '_kept', '_registry')

    def __init__(
        self,
        registry: jsonschema_rs.Registry,
        differences: _Differences,
    ) -> None:
        self._registry = registry
        self._differences = differences
        self._kept: dict[_ComparedKey, bool] = {}

    def is_kept(self, pair: _SchemaPair, direction: Direction) -> bool:
        """Whether the schemas are compatible apart from shared nested ones."""
        compared = _compared(pair, direction)
        if compared not in self._kept:
            self._kept[compared] = self._is_kept(pair, direction)
        return self._kept[compared]

    def _is_kept(self, pair: _SchemaPair, direction: Direction) -> bool:
        alternatives = self._differences.shared_alternatives(pair)
        old_rest = _rest(
            pair.old,
            pair,
            [alternative.old for alternative in alternatives],
        )
        new_rest = _rest(
            pair.new,
            pair,
            [alternative.new for alternative in alternatives],
        )
        if self._differences.unchanged.includes(old_rest, new_rest):
            return True
        try:
            containment = _containment(
                _canonicalize_rest(old_rest, self._registry),
                _canonicalize_rest(new_rest, self._registry),
                direction,
            )
        except ValueError:
            return False
        return containment == _Containment.YES


@final
class _ComparedSchemas:
    """Collects the schemas that get compared."""

    __slots__ = ('pairs', 'undescribed')

    def __init__(self) -> None:
        self.pairs: list[_SchemaPair] = []
        # Owners without a schema that the other side has:
        self.undescribed: list[_Node] = []

    def findings(
        self,
        old_owner: _Node,
        new_owner: _Node,
        direction: Direction,
    ) -> Iterator[_Finding]:
        self.pairs.extend(_schema_pairs(old_owner, new_owner))
        for owner, other in ((old_owner, new_owner), (new_owner, old_owner)):
            if _is_undescribed(owner) and other.child(_SCHEMA).exists:
                self.undescribed.append(owner)
        return iter(())

    def structured_level(
        self,
        owner: _Node,
        unaffected: frozenset[str],
    ) -> Level | None:
        return 'breaking'


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Declaring:
    """An object schema in one of the documents."""

    document: str
    schema: str


@final
class _OneSidedProperties:
    """Properties that only one of the compared schemas declares."""

    __slots__ = ('_names',)

    def __init__(self) -> None:
        self._names: dict[_Declaring, frozenset[str]] = {}

    def compare(self, declaring: _Node, other: _Node) -> None:
        """A schema compared with several others keeps what any of them has."""
        schema = _Declaring(
            document=declaring.resolver.base_uri,
            schema=declaring.pointer,
        )
        names = _declared_only_by(declaring, other)
        self._names[schema] = self._names.get(schema, names) & names

    def pointers(self, document: str) -> list[str]:
        return [
            _join(declaring.schema, _PROPERTIES, name)
            for declaring, names in self._names.items()
            if declaring.document == document
            for name in names
        ]


def _declared_alike(
    old: DumpedSchema,
    new: DumpedSchema,
    compared: _ComparedSchemas,
) -> tuple[DumpedSchema, DumpedSchema]:
    """Documents without the properties only one compared schema declares.

    Objects that allow undeclared properties accept them with any value,
    but clients do not send, and do not rely on, what was never declared.
    """
    one_sided = _OneSidedProperties()
    differences = _Differences(_registry(old, new))
    for paired in _compared_pairs(compared.pairs, differences):
        one_sided.compare(paired.old, paired.new)
        one_sided.compare(paired.new, paired.old)
    return (
        _forgetting(
            old,
            _declared_apart(old, new, one_sided.pointers(_OLD_URI)),
            _Walk(
                compared=frozenset(pair.old.pointer for pair in compared.pairs),
                followed=frozenset(key.old for key in differences.followed),
            ),
        ),
        _forgetting(
            new,
            _declared_apart(new, old, one_sided.pointers(_NEW_URI)),
            _Walk(
                compared=frozenset(pair.new.pointer for pair in compared.pairs),
                followed=frozenset(key.new for key in differences.followed),
            ),
        ),
    )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Walk:
    """Pointers to the compared schemas and to those reached by reference."""

    compared: frozenset[str]
    followed: frozenset[str]


def _forgetting(
    document: DumpedSchema,
    pointers: list[str],
    walk: _Walk,
) -> DumpedSchema:
    """A forgotten property no longer uses the schemas it refers to."""
    forgotten = [
        pointer for pointer in pointers if not _is_referenced(document, pointer)
    ]
    while forgotten:
        forgetting = copy.deepcopy(document)
        for forgotten_pointer in forgotten:
            _forget(forgetting, forgotten_pointer)
        kept = _kept_schemas(forgetting, walk)
        remembered = {
            pointer for pointer in forgotten if _is_within(pointer, kept)
        }
        if not remembered:
            return forgetting
        forgotten = [
            pointer for pointer in forgotten if pointer not in remembered
        ]
    return document


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _DeclaredProperties:
    """Names of the properties an object schema declares."""

    schema: str
    names: frozenset[str]


def _declared_apart(
    document: DumpedSchema,
    counterpart: DumpedSchema,
    pointers: list[str],
) -> list[str]:
    together = _declared_together(document, counterpart)
    return [pointer for pointer in pointers if pointer not in together]


def _declared_together(
    document: DumpedSchema,
    counterpart: DumpedSchema,
) -> set[str]:
    """Properties several schemas applied to the same value declare.

    Such schemas can declare a property in either document.
    """
    pointers: set[str] = set()
    for applied in _applied_together(document, document, ''):
        elsewhere = [
            *applied.members,
            *_members(counterpart, applied.pointer),
        ]
        pointers.update(
            _join(declared.schema, _PROPERTIES, name)
            for declared in applied.members
            for name in declared.names
            if any(
                name in other.names and other.schema != declared.schema
                for other in elsewhere
            )
        )
    return pointers


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _AppliedTogether:
    """A schema with ``allOf`` and the schemas listed there."""

    pointer: str
    members: list[_DeclaredProperties]


def _members(document: DumpedSchema, pointer: str) -> list[_DeclaredProperties]:
    listed = _as_list(_as_object(_found_at(document, pointer)).get(_ALL_OF))
    return [
        _declared_properties(document, pointer),
        *(
            _declared_properties(document, _join(pointer, _ALL_OF, index))
            for index in range(len(listed))
        ),
    ]


def _applied_together(
    document: DumpedSchema,
    found: Json,
    pointer: str,
) -> Iterator[_AppliedTogether]:
    nested: Iterable[tuple[str | int, Json]] = ()
    if _is_list(found):
        nested = enumerate(found)
    elif _is_object(found):
        nested = found.items()
        if _as_list(found.get(_ALL_OF)):
            yield _AppliedTogether(
                pointer=pointer,
                members=_members(document, pointer),
            )
    for key, element in nested:
        yield from _applied_together(document, element, _join(pointer, key))


def _declared_properties(
    document: DumpedSchema,
    pointer: str,
) -> _DeclaredProperties:
    """Properties of the schema, or of the one it refers to."""
    seen: set[str] = set()
    schema = _as_object(_found_at(document, pointer))
    while pointer not in seen and isinstance(schema.get(_REFERENCE), str):
        seen.add(pointer)
        pointer = _pointer(str(schema[_REFERENCE]))
        schema = _as_object(_found_at(document, pointer))
    return _DeclaredProperties(
        schema=pointer,
        names=frozenset(_as_object(schema.get(_PROPERTIES))),
    )


def _kept_schemas(document: DumpedSchema, walk: _Walk) -> set[str]:
    """Schemas a comparison reads without pairing them with a counterpart."""
    return _reaching(
        document,
        (
            target
            for pointer in _reaching(document, walk.compared)
            for target in _targets_not_followed(
                _found_at(document, pointer),
                pointer,
                walk.followed,
            )
        ),
    )


def _reaching(document: DumpedSchema, pointers: Iterable[str]) -> set[str]:
    """The schemas with everything they refer to."""
    reached: set[str] = set()
    pending = list(pointers)
    while pending:
        pointer = pending.pop()
        if pointer not in reached:
            reached.add(pointer)
            pending.extend(
                map(_pointer, _references(_found_at(document, pointer))),
            )
    return reached


def _targets_not_followed(
    found: Json,
    pointer: str,
    followed: Set[str],
) -> Iterator[str]:
    """A comparison follows a reference that stands alone in a schema."""
    nested: Iterable[tuple[str | int, Json]] = ()
    if _is_list(found):
        nested = enumerate(found)
    elif _is_object(found):
        nested = found.items()
        if pointer not in followed or not _has_only(found, {_REFERENCE}):
            yield from map(_pointer, _references(_own_keywords(found)))
    for key, element in nested:
        yield from _targets_not_followed(
            element,
            _join(pointer, key),
            followed,
        )


def _own_keywords(schema: _JsonObject) -> _JsonObject:
    return {
        keyword: found
        for keyword, found in schema.items()
        if not isinstance(found, (dict, list))
    }


def _is_within(pointer: str, schemas: Set[str]) -> bool:
    return any(
        pointer == schema or pointer.startswith(f'{schema}/')
        for schema in schemas
    )


def _pointer(reference: str) -> str:
    return unquote(reference.partition('#')[2])


def _compared_pairs(
    compared: list[_SchemaPair],
    differences: _Differences,
) -> Iterator[_SchemaPair]:
    pending = list(compared)
    seen: set[_PairKey] = set()
    while pending:
        differing = differences.resolved(pending.pop())
        pair = _SchemaPair(
            old=_target(differing.old),
            new=_target(differing.new),
        )
        if pair.key not in seen:
            seen.add(pair.key)
            yield pair
            pending.extend(differences.nested(pair))
            pending.extend(_at_same_positions(pair))
            pending.extend(_alternatives_alike(pair))


def _at_same_positions(pair: _SchemaPair) -> Iterator[_SchemaPair]:
    """Schemas both sides have under the same keyword, name or index."""
    for keyword in pair.old.spec.keys() & pair.new.spec.keys():
        if keyword not in _DATA_KEYWORDS:
            yield from _under_keyword(pair, keyword)


def _under_keyword(pair: _SchemaPair, keyword: str) -> Iterator[_SchemaPair]:
    nested = _SchemaPair(
        old=pair.old.child(keyword),
        new=pair.new.child(keyword),
    )
    if keyword in _NAMED_SCHEMAS:
        yield from _at_same_names(nested)
    elif nested.old.spec and nested.new.spec:
        yield nested
    old_elements = pair.old.elements(keyword)
    new_elements = pair.new.elements(keyword)
    if len(old_elements) == len(new_elements):
        yield from map(_paired, old_elements, new_elements)


def _at_same_names(named: _SchemaPair) -> Iterator[_SchemaPair]:
    return (
        _SchemaPair(old=named.old.child(name), new=named.new.child(name))
        for name in named.old.spec.keys() & named.new.spec.keys()
    )


def _paired(old: _Node, new: _Node) -> _SchemaPair:
    return _SchemaPair(old=old, new=new)


def _alternatives_alike(pair: _SchemaPair) -> Iterator[_SchemaPair]:
    """Alternatives that may describe the same values, in any order."""
    old_alternatives = _alternatives(pair.old) or [pair.old]
    new_alternatives = _alternatives(pair.new) or [pair.new]
    if len(old_alternatives) == len(new_alternatives) == 1:
        return
    is_single = 1 in {len(old_alternatives), len(new_alternatives)}
    for old, new in itertools.product(
        _nested_alternatives(old_alternatives),
        _nested_alternatives(new_alternatives),
    ):
        if is_single or _are_alike(old, new):
            yield _SchemaPair(old=old, new=new)


def _nested_alternatives(alternatives: list[_Node]) -> list[_Node]:
    """Alternatives with the alternatives they consist of."""
    found: dict[str, _Node] = {}
    pending = list(alternatives)
    while pending:
        alternative = pending.pop()
        if _uri(alternative) not in found:
            found[_uri(alternative)] = alternative
            pending.extend(_alternatives(_target(alternative)))
    return list(found.values())


def _are_alike(old: _Node, new: _Node) -> bool:
    """The same reference, or schemas that declare the same property."""
    if old.text(_REFERENCE) is not None:
        return old.text(_REFERENCE) == new.text(_REFERENCE)
    declared = old.child(_PROPERTIES).spec.keys()
    return not declared.isdisjoint(new.child(_PROPERTIES).spec)


def _declared_only_by(declaring: _Node, other: _Node) -> frozenset[str]:
    """Objects that share no property are different objects."""
    if not (_is_open_object(declaring.spec) and _is_open_object(other.spec)):
        return frozenset()
    declared = declaring.child(_PROPERTIES).spec.keys()
    known = other.child(_PROPERTIES).spec.keys()
    if known and not known & declared:
        return frozenset()
    required = _as_list(other.spec.get(_REQUIRED))
    return frozenset(declared - known).difference(map(str, required))


def _is_open_object(schema: _JsonObject) -> bool:
    """Whether undeclared properties are accepted with any value."""
    return (
        schema.get('type') == 'object'
        and schema.get(_UNDECLARED, True) is True
        and _has_only(schema, _OWN_PROPERTIES)
    )


def _is_referenced(document: _JsonObject, pointer: str) -> bool:
    """Whether a reference leads to the schema or into it."""
    return any(
        _is_within(_pointer(reference), {pointer})
        for reference in _references(document)
    )


def _forget(document: _JsonObject, pointer: str) -> None:
    schema, _, name = pointer.rpartition('/')
    _as_object(_found_at(document, schema)).pop(_unescape(name))


def _found_at(document: Json, pointer: str) -> Json:
    """Nothing when the pointer leads nowhere."""
    found = document
    for escaped in pointer.split('/')[1:]:
        found = _element(found, _unescape(escaped))
    return found


def _unescape(key: str) -> str:
    return key.replace('~1', '/').replace('~0', '~')


def _element(found: Json, key: str) -> Json:
    if _is_list(found):
        is_index = key.isdecimal() and int(key) < len(found)
        return found[int(key)] if is_index else None
    return _as_object(found).get(key)


@final
class _OwnDeclarations:
    """Removes the properties that only one of two compared schemas has."""

    __slots__ = ('_differing',)

    def __init__(self) -> None:
        self._differing: set[_PairKey] = set()

    def shared(self, pair: _SchemaPair) -> _SchemaPair:
        """The schemas with the properties that both of them declare."""
        old_only = _declared_only_by(pair.old, pair.new)
        new_only = _declared_only_by(pair.new, pair.old)
        if not (old_only or new_only):
            return pair
        self._differing.add(pair.key)
        return _SchemaPair(
            old=_without_properties(pair.old, old_only),
            new=_without_properties(pair.new, new_only),
        )

    def explain(self, pairs: Iterable[_PairKey]) -> bool:
        """Whether any of the schemas differ in such properties."""
        return not self._differing.isdisjoint(pairs)


def _without_properties(schema: _Node, names: frozenset[str]) -> _Node:
    declared = schema.child(_PROPERTIES).spec
    return dataclasses.replace(
        schema,
        spec={**schema.spec, _PROPERTIES: _without(declared, names)},
    )


@final
class _SchemaComparison:
    """Finds where JSON Schemas stopped being compatible."""

    __slots__ = (
        '_declarations',
        '_differences',
        '_levels',
        '_rests',
        '_witnesses',
    )

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        self._declarations = _OwnDeclarations()
        self._differences = _Differences(registry)
        self._levels = _Levels(registry)
        self._rests = _Rests(registry, self._differences)
        self._witnesses = _Witnesses(registry, self._levels)

    def findings(
        self,
        old_owner: _Node,
        new_owner: _Node,
        direction: Direction,
    ) -> Iterator[_Finding]:
        """A finding with its own level for each nested schema that differs."""
        for pair in _schema_pairs(old_owner, new_owner):
            if self._differences.unchanged.includes(pair.old, pair.new):
                continue
            level = self._levels.level(pair, direction)
            if level is None:
                continue
            causes = self._witnesses.losing(
                pair,
                self._explaining(pair, direction),
                level,
                direction,
            )
            for cause in causes:
                cause_level = self._witnesses.level(
                    pair,
                    cause,
                    self._levels.cause_level(
                        cause,
                        level,
                        direction,
                        is_only=len(causes) == 1,
                    ),
                    direction,
                )
                yield _Finding(
                    location=cause.new.pointer,
                    message=self._levels.message(cause, cause_level, direction),
                    level=cause_level,
                )

    def structured_level(
        self,
        owner: _Node,
        unaffected: frozenset[str],
    ) -> Level | None:
        """Level of a change in how values of other types are serialized."""
        schema = owner.child('schema')
        try:
            containment = _of_types(unaffected).covers(
                self._levels.canonicalize(schema),
            )
        except jsonschema_rs.canonical.CanonicalizationError:
            if _declares_only(_target(schema), unaffected):
                return None
            return 'unknown'
        return _STRUCTURED_LEVELS[containment]

    def _explaining(
        self,
        pair: _SchemaPair,
        direction: Direction,
    ) -> list[_SchemaPair]:
        """Nested schemas that differ, or the schema itself without them."""
        located: dict[_PairKey, list[_SchemaPair]] = {}
        causes = self._located(pair, direction, located)
        if causes or self._declarations.explain(located):
            return causes
        return [self._differences.resolved(pair)]

    def _located(
        self,
        written: _SchemaPair,
        direction: Direction,
        located: dict[_PairKey, list[_SchemaPair]],
    ) -> list[_SchemaPair]:
        """The most nested schemas that explain the change.

        Nothing when the schema only leads back to one that is being located.
        """
        pair = self._declarations.shared(self._differences.resolved(written))
        if pair.key not in located:
            located[pair.key] = []
            located[pair.key] = self._causes(pair, direction, located)
        return located[pair.key]

    def _causes(
        self,
        pair: _SchemaPair,
        direction: Direction,
        located: dict[_PairKey, list[_SchemaPair]],
    ) -> list[_SchemaPair]:
        if len(located) > _MAX_COMPARED or not self._rests.is_kept(
            pair,
            direction,
        ):
            return [pair]
        causes = {
            cause.key: cause
            for nested in self._differences.nested(pair)
            if not self._is_covered(nested, direction)
            for cause in self._located(nested, direction, located)
        }
        if len(causes) > 1 and not any(
            self._levels.level(cause, direction) == 'breaking'
            for cause in causes.values()
        ):
            return [pair]
        return list(causes.values())

    def _is_covered(self, written: _SchemaPair, direction: Direction) -> bool:
        """Compatible where the schemas differ, or as they are written."""
        resolved = self._differences.resolved(written)
        return (
            self._levels.level(resolved, direction) is None
            or self._levels.level(written, direction) is None
        )


def _as_level(
    containment: jsonschema_rs.canonical.Containment,
) -> Level | None:
    if containment == _Containment.YES:
        return None
    return 'breaking' if containment == _Containment.NO else 'unknown'


def _containment(
    old_accepted: jsonschema_rs.CanonicalSchema,
    new_accepted: jsonschema_rs.CanonicalSchema,
    direction: Direction,
) -> jsonschema_rs.canonical.Containment:
    """Requests must stay accepted, responses must stay expected."""
    if direction == 'request':
        return new_accepted.covers(old_accepted)
    return old_accepted.covers(new_accepted)


def _with_absolute_references(spec: _JsonObject, base_uri: str) -> _JsonObject:
    """References with the document URI resolve in a schema taken alone."""
    absolute = {
        keyword: _absolute(keyword, found, base_uri)
        for keyword, found in spec.items()
    }
    reference = spec.get(_REFERENCE)
    if isinstance(reference, str):
        absolute[_REFERENCE] = f'{base_uri}{reference}'
    return absolute


def _absolute(keyword: str, found: Json, base_uri: str) -> Json:
    if keyword in _DATA_KEYWORDS:
        return found
    if keyword in _NAMED_SCHEMAS and isinstance(found, dict):
        return {
            name: _absolute_schema(schema, base_uri)
            for name, schema in found.items()
        }
    if isinstance(found, list):
        return [_absolute_schema(schema, base_uri) for schema in found]
    return _absolute_schema(found, base_uri)


def _absolute_schema(schema: Json, base_uri: str) -> Json:
    if isinstance(schema, dict):
        return _with_absolute_references(schema, base_uri)
    return schema


def _rest(
    schema: _Node,
    pair: _SchemaPair,
    alternatives: list[_Node],
) -> _Node:
    """Nested schemas that both sides have accept anything here.

    Alternatives that both sides have accept nothing.
    """
    rest = {
        **_without_alternatives(schema.spec, alternatives),
        **{keyword: {} for keyword in pair.shared_keywords},
    }
    if pair.shared_first_items:
        rest[_FIRST_ITEMS] = [{} for _ in pair.shared_first_items]
    properties = rest.get(_PROPERTIES)
    if _is_object(properties):
        rest[_PROPERTIES] = {
            **properties,
            **{name: {} for name in pair.shared_properties},
        }
    return dataclasses.replace(schema, spec=rest)


def _without_alternatives(
    schema: _JsonObject,
    alternatives: list[_Node],
) -> _JsonObject:
    rest = dict(schema)
    for alternative in alternatives:
        *_, keyword, index = alternative.pointer.split('/')
        offered = list(_as_list(rest[keyword]))
        offered[int(index)] = {'not': {}}
        rest[keyword] = offered
    return rest


def _canonicalize_rest(
    rest: _Node,
    registry: jsonschema_rs.Registry,
) -> jsonschema_rs.CanonicalSchema:
    return jsonschema_rs.canonicalize(
        _with_absolute_references(rest.spec, rest.resolver.base_uri),
        registry=registry,
        draft=_DRAFT,
        validate_formats=True,
    )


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
    old, new = _declared_alike(described.old, described.new, compared)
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
        if _is_list(found):
            nested = enumerate(found)
        elif _is_object(found):
            self._declare(found, pointer)
            nested = [
                (keyword, inner)
                for keyword, inner in found.items()
                if keyword not in _DATA_KEYWORDS
            ]
        for key, element in nested:
            self.collect(element, _join(pointer, key))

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
        if _is_list(found):
            return [
                self.rewritten(element, base, _join(pointer, index))
                for index, element in enumerate(found)
            ]
        if not _is_object(found):
            return found
        if isinstance(found.get(_IDENTIFIER), str):
            base = pointer
        return {
            keyword: self._keyword(keyword, inner, base, pointer)
            for keyword, inner in found.items()
        }

    def _declare(self, schema: _JsonObject, pointer: str) -> None:
        anchor = schema.get(_ANCHOR)
        if isinstance(anchor, str):
            self.anchors.setdefault(anchor, []).append(pointer)
        identifier = schema.get(_IDENTIFIER)
        if isinstance(identifier, str):
            self.identifiers[identifier] = pointer

    def _keyword(
        self,
        keyword: str,
        found: Json,
        base: str,
        pointer: str,
    ) -> Json:
        if keyword in _DATA_KEYWORDS:
            return found
        if keyword == _REFERENCE and isinstance(found, str):
            target = self.pointer(found, base)
            return found if target is None else f'#{quote(target, safe="/~")}'
        return self.rewritten(found, base, _join(pointer, keyword))


def _referring_by_pointer(document: DumpedSchema) -> DumpedSchema:
    """A document where references name no ``$anchor`` or ``$id``."""
    dumped = json.dumps(document)
    if _ANCHOR not in dumped and _IDENTIFIER not in dumped:
        return document
    named = _NamedSchemas()
    named.collect(document, '')
    return _as_object(named.rewritten(document, '', ''))


def _detected(old: DumpedSchema, new: DumpedSchema) -> list[Change]:
    registry = _registry(old, new)
    return _Detector(old, new, registry, _SchemaComparison(registry)).detect()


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


def _compared_schemas(old: DumpedSchema, new: DumpedSchema) -> _ComparedSchemas:
    compared = _ComparedSchemas()
    _Detector(old, new, _registry(old, new), compared).detect()
    return compared


def _described_alike(
    old: DumpedSchema,
    new: DumpedSchema,
    undescribed: list[_Node],
) -> _DescribedAlike:
    """Anything is allowed where no schema says otherwise."""
    if not undescribed:
        return _DescribedAlike(old=old, new=new, locations={})
    documents = {_OLD_URI: copy.deepcopy(old), _NEW_URI: copy.deepcopy(new)}
    locations: dict[str, str] = {}
    for owner in undescribed:
        base_uri = owner.resolver.base_uri
        _as_object(_found_at(documents[base_uri], owner.pointer))[_SCHEMA] = {}
        if base_uri == _NEW_URI:
            locations[f'#{_join(owner.pointer, _SCHEMA)}'] = f'#{owner.pointer}'
    return _DescribedAlike(
        old=documents[_OLD_URI],
        new=documents[_NEW_URI],
        locations=locations,
    )


def _registry(old: DumpedSchema, new: DumpedSchema) -> jsonschema_rs.Registry:
    return jsonschema_rs.Registry(
        [(_OLD_URI, old), (_NEW_URI, new)],
        draft=_DRAFT,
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


def _is_object(found: object) -> TypeIs[_JsonObject]:
    return isinstance(found, dict)


def _is_list(found: object) -> TypeIs[list[Json]]:
    return isinstance(found, list)


def _as_list(found: Json) -> list[Json]:
    return found if isinstance(found, list) else []


def _as_object(found: object) -> _JsonObject:
    return found if _is_object(found) else {}


def _root(document: DumpedSchema, resolver: jsonschema_rs.Resolver) -> _Node:
    return _Node(spec=document, pointer='', resolver=resolver)


def _path_items(written: _Node) -> tuple[_Node, ...]:
    """Fields can be written next to a reference to another path item."""
    target = written.resolved()
    return (written,) if target is written else (written, target)


def _operations(document: _Node) -> Iterator[_Operation]:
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
    path_item: _Node,
    path_items: tuple[_Node, ...],
    document: _Node,
) -> Iterator[_Operation]:
    for method, node in _by_method(path_item).items():
        yield _Operation(
            path=path,
            method=method,
            node=node,
            path_items=path_items,
            document=document,
        )


def _by_method(path_item: _Node) -> dict[str, _Node]:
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


def _credentials(name: str, scheme: _Node) -> list[_Credential]:
    """An OAuth client uses one of the flows."""
    if scheme.text('type') == 'oauth2':
        return _flow_credentials(scheme.child('flows'))
    return [_credential(name, scheme)]


def _credential(name: str, scheme: _Node) -> _Credential:
    """Schemes are the same when clients send the same things."""
    kind = scheme.text('type')
    if kind == 'apiKey':
        location = scheme.text('in')
        sent_name = scheme.text('name')
        return _Credential(
            kind=kind,
            name=(
                _lowercase(sent_name)
                if _is_case_insensitive(location)
                else sent_name
            ),
            location=location,
        )
    if kind == 'http':
        return _Credential(kind=kind, name=_lowercase(scheme.text('scheme')))
    if kind == 'openIdConnect':
        return _Credential(kind=kind, name=scheme.text('openIdConnectUrl'))
    return _Credential(kind=kind, name=None if kind == 'mutualTLS' else name)


def _flow_credentials(flows: _Node) -> list[_Credential]:
    return [
        _Credential(
            kind='oauth2',
            flow=_Flow(
                name=name,
                authorization_url=flows.child(name).text('authorizationUrl'),
                token_url=flows.child(name).text('tokenUrl'),
                device_authorization_url=flows.child(name).text(
                    'deviceAuthorizationUrl',
                ),
            ),
        )
        for name in flows.spec
        if not name.startswith(_EXTENSION_PREFIX)
    ] or [_Credential(kind='oauth2')]


def _is_case_insensitive(location: str | None) -> bool:
    """Header names are case-insensitive."""
    return location == 'header'


def _lowercase(text: str | None) -> str | None:
    return None if text is None else text.lower()


def _scopes(scopes: Json) -> frozenset[str]:
    listed = scopes if isinstance(scopes, list) else ()
    return frozenset(scope for scope in listed if isinstance(scope, str))


def _security_requirement(
    requirement: _Node,
    schemes: _Node,
) -> Iterator[_SecurityRequirement]:
    """One way to authenticate for every choice of credentials."""
    choices = [
        _credentials(name, schemes.referenced(name))
        for name in requirement.spec
    ]
    for chosen in itertools.product(*choices):
        yield _SecurityRequirement(
            schemes=dict(zip(requirement.spec, chosen, strict=True)),
            credentials=_required_scopes(chosen, requirement),
        )


def _required_scopes(
    chosen: tuple[_Credential, ...],
    requirement: _Node,
) -> dict[_Credential, frozenset[str]]:
    credentials: dict[_Credential, frozenset[str]] = {}
    for sent, scopes in zip(chosen, requirement.spec.values(), strict=True):
        # Several schemes can describe the same credential:
        known = credentials.get(sent, frozenset())
        credentials[sent] = known | _scopes(scopes)
    return credentials


def _security_owner(operation: _Operation) -> _Node:
    """Operations override the security of the whole document."""
    if operation.node.child(_SECURITY).exists:
        return operation.node
    return operation.document


def _security_requirements(operation: _Operation) -> list[_SecurityRequirement]:
    schemes = operation.document.child('components').child('securitySchemes')
    requirements = _security_owner(operation).elements(_SECURITY)
    return [
        found
        for requirement in requirements
        for found in _security_requirement(requirement, schemes)
    ] or [_SecurityRequirement(schemes={}, credentials={})]


def _security_changes(old: _Operation, new: _Operation) -> Iterator[_Finding]:
    new_requirements = _security_requirements(new)
    location = _security_owner(new).child(_SECURITY).pointer
    for client in _security_requirements(old):
        if not any(
            requirement.is_satisfied_by(client)
            for requirement in new_requirements
        ):
            yield _Finding(
                location=location,
                message=_unmet_message(client, new_requirements),
            )


def _unmet_message(
    client: _SecurityRequirement,
    requirements: list[_SecurityRequirement],
) -> str:
    """What the closest way to authenticate asks of old clients."""
    if not client.schemes:
        return 'authentication became required'
    closest = max(requirements, key=client.shared_with)
    dropped = client.names_missing_in(closest)
    if dropped:
        return _counted(dropped, 'security scheme').message('request')
    added = closest.names_missing_in(client)
    if added:
        return f'{_counted(added, "security scheme").name} became required'
    return ' and '.join(_scope_messages(client, closest))


def _scope_messages(
    client: _SecurityRequirement,
    closest: _SecurityRequirement,
) -> Iterator[str]:
    for sent, held in client.credentials.items():
        scopes = closest.credentials[sent] - held
        if scopes:
            required = _counted(
                [f'"{scope}"' for scope in sorted(scopes)],
                'scope',
            )
            schemes = _counted(client.names_sending(sent), 'security scheme')
            yield f'{required.name} became required for {schemes.name}'


def _is_parameter_location(location: Json) -> TypeIs[ParameterLocation]:
    return location in get_args(ParameterLocation)


def _described_parameters(
    owner: _Node,
    path_names: tuple[str, ...],
) -> Iterator[_Parameter]:
    for element in owner.elements('parameters'):
        node = element.resolved()
        location = node.spec.get('in')
        name = node.spec.get('name')
        # Narrows types, the specification requires both fields:
        if (  # pragma: no branch
            _is_parameter_location(location) and isinstance(name, str)
        ):
            yield _Parameter(
                node=node,
                location=location,
                name=name,
                path_names=path_names,
            )


def _statuses(responses: _JsonObject) -> Iterator[str]:
    for status in responses:
        if not status.startswith(_EXTENSION_PREFIX):
            yield status


def _documented_status(status: str, responses: _JsonObject) -> str | None:
    """A status is also covered by its range or by the default."""
    status_class = status[:1]
    status_range = f'{status_class}{_STATUS_RANGE_SUFFIX}'
    return next(
        (
            candidate
            for candidate in (status, status_range, _DEFAULT_STATUS)
            if candidate in responses
        ),
        None,
    )


def _status_pairs(
    old_responses: _JsonObject,
    new_responses: _JsonObject,
) -> Iterator[_StatusPair]:
    for new_status in _statuses(new_responses):
        yield _StatusPair(
            old=_documented_status(new_status, old_responses),
            new=new_status,
        )
    for old_status in _statuses(old_responses):
        if old_status in new_responses:
            continue
        covering_status = _documented_status(old_status, new_responses)
        if covering_status is not None:
            yield _StatusPair(old=old_status, new=covering_status)


def _is_required(node: _Node) -> bool:
    return node.spec.get('required') is True


def _requirement_change(
    old: _Parameter | None,
    new: _Parameter,
) -> str | None:
    if not _is_required(new.node):
        return None
    if old is None:
        return f'required {new.label} added'
    if _is_required(old.node):
        return None
    return f'{new.label} became required'


def _is_withdrawn(
    old: _Parameter,
    new: _Parameter,
    keyword: Literal['allowReserved', 'allowEmptyValue'],
) -> bool:
    return (
        old.node.spec.get(keyword) is True
        and new.node.spec.get(keyword) is not True
    )


def _style_message(old: _Parameter, new: _Parameter) -> str | None:
    if old.style != new.style:
        return f'{new.label} style changed from "{old.style}" to "{new.style}"'
    if old.is_exploded != new.is_exploded:
        return (
            f'{new.label} "explode" changed '
            f'from {_dumped(old.is_exploded)} to {_dumped(new.is_exploded)}'
        )
    return None


def _style_changes(
    old: _Parameter,
    new: _Parameter,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    """Most styles only affect arrays and objects."""
    message = _style_message(old, new)
    if message is None:
        return
    level: Level | None = 'breaking'
    if old.style == new.style or not _PREFIXED_STYLES.intersection((
        old.style,
        new.style,
    )):
        level = schemas.structured_level(old.node, _unaffected_types(old, new))
    if level is not None:
        yield _Finding(location=new.node.pointer, message=message, level=level)


def _unaffected_types(old: _Parameter, new: _Parameter) -> frozenset[str]:
    if old.style == new.style == 'simple':
        return _SCALAR_OR_ARRAY_TYPES
    return _SCALAR_TYPES


def _serialization_changes(
    old: _Parameter,
    new: _Parameter,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    yield from _style_changes(old, new, schemas)
    location = new.node.pointer
    if _is_withdrawn(old, new, 'allowReserved'):
        yield _Finding(
            location=location,
            message=f'{new.label} no longer allows reserved characters',
        )
    if _is_withdrawn(old, new, 'allowEmptyValue'):
        yield _Finding(
            location=location,
            message=f'{new.label} no longer allows empty values',
        )


def _kept_parameter_changes(
    old: _Parameter,
    new: _Parameter,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    yield from _serialization_changes(old, new, schemas)
    yield from schemas.findings(old.node, new.node, 'request')
    yield from _encoded_changes(old.node, new.node, 'request', schemas)


def _parameter_changes(
    old: dict[_ParameterKey, _Parameter],
    new: dict[_ParameterKey, _Parameter],
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    for key, new_parameter in new.items():
        old_parameter = old.get(key)
        message = _requirement_change(old_parameter, new_parameter)
        if message is not None:
            yield _Finding(
                location=new_parameter.node.pointer,
                message=message,
            )
        if old_parameter is not None:
            yield from _kept_parameter_changes(
                old_parameter,
                new_parameter,
                schemas,
            )
    for key, removed in old.items():
        if key not in new:
            yield _Finding(
                location=removed.node.pointer,
                message=f'{removed.label} removed',
            )


def _added_status_message(status: str) -> str:
    if status == _DEFAULT_STATUS:
        return 'undocumented status codes may now be returned'
    if status.endswith(_STATUS_RANGE_SUFFIX):
        return f'status codes in the {status} range may now be returned'
    return f'status code {status} may now be returned'


def _media_type_parts(media_type: str) -> tuple[str, str]:
    parsed = MediaType(media_type)
    return parsed.main_type, parsed.sub_type


def _covers(media_range: str, media_type: str) -> bool:
    return all(
        range_part in {_WILDCARD, type_part}
        for range_part, type_part in zip(
            _media_type_parts(media_range),
            _media_type_parts(media_type),
            strict=True,
        )
    )


def _is_kept_as(media_type: str, candidate: str, direction: Direction) -> bool:
    """Requests can be accepted more widely, responses sent more narrowly."""
    if direction == 'request':
        return _covers(candidate, media_type)
    return _covers(media_type, candidate)


def _most_specific(described: _Node, media_type: str) -> str | None:
    """The key that describes a media type when several keys cover it."""
    return min(
        (key for key in described.spec if _covers(key, media_type)),
        key=_wildcard_count,
        default=None,
    )


def _wildcard_count(media_range: str) -> int:
    return _media_type_parts(media_range).count(_WILDCARD)


def _media_type_pairs(
    old_content: _Node,
    new_content: _Node,
) -> Iterator[_MediaTypePair]:
    """Old and new keys that describe the same media type."""
    pairs: dict[_MediaTypePair, None] = {}
    for media_type in (*old_content.spec, *new_content.spec):
        old_key = _most_specific(old_content, media_type)
        new_key = _most_specific(new_content, media_type)
        if old_key is not None and new_key is not None:
            pairs[_MediaTypePair(old=old_key, new=new_key)] = None
    yield from pairs


def _unkept_media_type(
    media_type: str,
    old_media: _Node,
    new_content: _Node,
    direction: Direction,
) -> _Finding:
    """A range and the media types in it are kept in part."""
    partly_kept = [
        candidate
        for candidate in new_content.spec
        if _is_kept_as(candidate, media_type, direction)
    ]
    if not partly_kept:
        return _Finding(
            location=old_media.pointer,
            message=_REMOVED_MEDIA_TYPE[direction].format(media_type),
        )
    still_same = partly_kept if direction == 'request' else [media_type]
    listed = _listed([f'"{kept}"' for kept in still_same], is_plural=True)
    return _Finding(
        location=new_content.referenced(partly_kept[0]).pointer,
        message=_Subject(
            name=f'media types other than {listed.name}',
        ).message(direction),
    )


def _media_type_changes(
    old_content: _Node,
    new_content: _Node,
    direction: Direction,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    for media_type in old_content.spec:
        if not any(
            _is_kept_as(media_type, candidate, direction)
            for candidate in new_content.spec
        ):
            yield _unkept_media_type(
                media_type,
                old_content.referenced(media_type),
                new_content,
                direction,
            )
    for pair in _media_type_pairs(old_content, new_content):
        yield from schemas.findings(
            old_content.referenced(pair.old),
            new_content.referenced(pair.new),
            direction,
        )


def _encoded_changes(
    old: _Node,
    new: _Node,
    direction: Direction,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    """Changes of a parameter or a header that both sides describe as media."""
    old_content = old.child(_MEDIA_TYPES)
    new_content = new.child(_MEDIA_TYPES)
    if old_content.exists and new_content.exists:
        yield from _media_type_changes(
            old_content,
            new_content,
            direction,
            schemas,
        )


def _header_key(name: str) -> str:
    """Header names are case-insensitive, names of cookies are not."""
    header, separator, cookie = name.partition(':')
    return f'{header.lower()}{separator}{cookie}'


def _compared_headers(headers: _Node) -> Iterator[str]:
    """Media types of the response describe its content type."""
    for name in headers.spec:
        if _header_key(name) != _CONTENT_TYPE:
            yield name


def _same_header(headers: _Node, name: str) -> _Node:
    return next(
        (
            headers.referenced(candidate)
            for candidate in headers.spec
            if _header_key(candidate) == _header_key(name)
        ),
        headers.child(name),
    )


def _header_changes(
    old: _Node,
    new: _Node,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    """Clients can only rely on required headers."""
    old_headers = old.child('headers')
    new_headers = new.child('headers')
    for name in _compared_headers(old_headers):
        old_header = old_headers.referenced(name)
        new_header = _same_header(new_headers, name)
        if not new_header.exists:
            if _is_required(old_header):
                yield _Finding(
                    location=old_header.pointer,
                    message=f'required response header "{name}" removed',
                )
            continue
        if _is_required(old_header) and not _is_required(new_header):
            yield _Finding(
                location=new_header.pointer,
                message=f'response header "{name}" may now be missing',
            )
        yield from schemas.findings(old_header, new_header, 'response')
        yield from _encoded_changes(old_header, new_header, 'response', schemas)


def _response_changes(
    old: _Node,
    new: _Node,
    schemas: '_Schemas',
) -> Iterator[_Finding]:
    yield from _media_type_changes(
        old.child(_MEDIA_TYPES),
        new.child(_MEDIA_TYPES),
        'response',
        schemas,
    )
    yield from _header_changes(old, new, schemas)


_DIRECTION_MESSAGES: Final[Mapping[Direction, str]] = frozen({
    'request': 'some values are no longer accepted',
    'response': 'new values may now be returned',
})
_REMOVED_MEDIA_TYPE: Final[Mapping[Direction, str]] = frozen({
    'request': 'media type "{0}" is no longer accepted',
    'response': 'media type "{0}" is no longer returned',
})


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Subject:
    """What a change concerns, as messages name it."""

    name: str
    is_plural: bool = True

    def message(self, direction: Direction) -> str:
        if direction == 'response':
            return f'{self.name} may now be returned'
        verb = 'are' if self.is_plural else 'is'
        return f'{self.name} {verb} no longer accepted'


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Measure:
    """Names schemas of one type by the bounds of their size."""

    lower: str
    upper: str
    named: str
    above: str
    below: str
    between: str
    unit: str = ''

    def subject(
        self,
        differing: _JsonObject,
        whole: _JsonObject,
    ) -> _Subject | None:
        """Bounds that the whole schema has do not tell the difference."""
        bounds = (self.lower, self.upper)
        if _without(differing, bounds) != _without(whole, bounds):
            return None
        limits = self._limits(
            _own_bound(differing, whole, self.lower),
            _own_bound(differing, whole, self.upper),
        )
        return _Subject(name=' '.join((self.named, *limits)))

    def _limits(self, lower: int | None, upper: int | None) -> tuple[str, ...]:
        if lower is not None and upper is not None:
            return (self.between, f'{lower} to', self._counted(upper))
        if lower is not None:
            return (self.above, self._counted(lower - 1))
        if upper is not None:
            return (self.below, self._counted(upper + 1))
        return ()

    def _counted(self, count: int) -> str:
        if not self.unit:
            return str(count)
        suffix = '' if count == 1 else 's'
        return f'{count} {self.unit}{suffix}'


_MEASURES: Final = frozen({
    'string': _Measure(
        lower='minLength',
        upper='maxLength',
        named='strings',
        above='longer than',
        below='shorter than',
        between='with',
        unit='character',
    ),
    'integer': _Measure(
        lower='minimum',
        upper='maximum',
        named='integers',
        above='above',
        below='below',
        between='from',
    ),
    'array': _Measure(
        lower='minItems',
        upper='maxItems',
        named='arrays',
        above='with more than',
        below='with fewer than',
        between='with',
        unit='item',
    ),
})
_TYPE_NAMES: Final = frozen({
    'string': 'strings',
    'integer': 'integers',
    'number': 'numbers',
    'boolean': 'booleans',
    'array': 'arrays',
    'object': 'objects',
    'null': 'null',
})
_MAX_NAME_LENGTH: Final = 60


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Limit:
    """A restriction that might be the whole change of an object schema."""

    schema: _JsonObject
    messages: Mapping[Direction, str]


def _object_limits(wider: _Node, narrower: _Node) -> Iterator[_Limit]:
    yield from _required_limits(wider.spec, narrower.spec)
    yield from _replaced_limits(wider, narrower)
    yield from _undeclared_limits(wider.spec, narrower.spec)
    yield from _dropped_limits(
        wider.child(_PROPERTIES).spec,
        narrower.child(_PROPERTIES).spec,
    )


def _dropped_limits(
    wider: _JsonObject,
    narrower: _JsonObject,
) -> Iterator[_Limit]:
    """Properties that a schema without undeclared ones stops having."""
    dropped = _properties([name for name in wider if name not in narrower])
    if dropped is not None:
        yield _Limit(
            schema={'propertyNames': {'not': {'enum': list(dropped.names)}}},
            messages={
                'request': dropped.subject.message('request'),
                'response': dropped.subject.message('response'),
            },
        )


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class _Properties:
    names: list[str]
    subject: _Subject


def _properties(names: list[str]) -> _Properties | None:
    if not names:
        return None
    quoted = [f'"{name}"' for name in names]
    return _Properties(
        names=names,
        subject=_counted(quoted, 'property', plural='properties'),
    )


def _required_limits(
    wider: _JsonObject,
    narrower: _JsonObject,
) -> Iterator[_Limit]:
    optional = _as_list(wider.get(_REQUIRED))
    required = [
        name
        for name in _as_list(narrower.get(_REQUIRED))
        if isinstance(name, str) and name not in optional
    ]
    if required:
        declared = _as_object(wider.get(_PROPERTIES))
        yield _Limit(
            schema={_REQUIRED: _as_list(narrower.get(_REQUIRED))},
            messages=_requirement_messages(
                _properties([name for name in required if name in declared]),
                _properties([
                    name for name in required if name not in declared
                ]),
            ),
        )


def _requirement_messages(
    declared: _Properties | None,
    undeclared: _Properties | None,
) -> dict[Direction, str]:
    """Properties the wider schema declares or not, required by the other."""
    request: list[str] = []
    response: list[str] = []
    if declared is not None:
        named = declared.subject.name
        request.append(f'{named} became required')
        response.append(f'{named} may now be missing')
    if undeclared is not None:
        named = undeclared.subject.name
        request.append(f'required {named} added')
        response.append(f'required {named} removed')
    return {'request': ', '.join(request), 'response': ', '.join(response)}


def _replaced_limits(wider: _Node, narrower: _Node) -> Iterator[_Limit]:
    """Properties that only the narrower schema declares, some required."""
    declared = narrower.child(_PROPERTIES)
    own = [
        name
        for name in declared.spec
        if name not in wider.child(_PROPERTIES).spec
    ]
    replaced = _properties([
        name
        for name in own
        if name in _as_list(narrower.spec.get(_REQUIRED))
        and name not in _as_list(wider.spec.get(_REQUIRED))
    ])
    if replaced is not None:
        named = replaced.subject.name
        yield _Limit(
            schema={
                _REQUIRED: list(replaced.names),
                _PROPERTIES: {
                    name: {_REFERENCE: _uri(declared.child(name))}
                    for name in own
                },
            },
            messages={
                'request': f'required {named} added',
                'response': f'required {named} removed',
            },
        )


def _undeclared_limits(
    wider: _JsonObject,
    narrower: _JsonObject,
) -> Iterator[_Limit]:
    if (
        narrower.get(_UNDECLARED) is False
        and wider.get(_UNDECLARED) is not False
    ):
        yield _Limit(
            schema={
                _UNDECLARED: False,
                **{
                    keyword: dict.fromkeys(
                        _as_object(narrower.get(keyword)),
                        True,
                    )
                    for keyword in (_PROPERTIES, _PATTERNS)
                },
            },
            messages={
                'request': 'additional properties are no longer accepted',
                'response': 'additional properties may now be returned',
            },
        )


def _replaced(pair: _SchemaPair) -> str | None:
    """Names the schemas when a reference leads to another one."""
    old = pair.old.text(_REFERENCE)
    new = pair.new.text(_REFERENCE)
    if old is None or new is None or old == new:
        return None
    old_name = _referenced_name(old)
    new_name = _referenced_name(new)
    return f'schema "{old_name}" replaced with "{new_name}"'


def _referenced_name(reference: str) -> str:
    return _unescape(unquote(reference.rpartition('/')[2]))


def _named(differing: _JsonObject, whole: _JsonObject) -> _Subject | None:
    """Names what a simple schema accepts."""
    keywords = differing.keys()
    if keywords == {'type'}:
        return _types(differing['type'])
    if keywords == {'const'}:
        return _constants([differing['const']])
    if keywords == {'enum'}:
        return _constants(differing['enum'])
    type_name = differing.get('type')
    measure = _MEASURES.get(type_name) if isinstance(type_name, str) else None
    return None if measure is None else measure.subject(differing, whole)


def _types(found: Json) -> _Subject:
    types = found if isinstance(found, list) else [found]
    names = [named for name, named in _TYPE_NAMES.items() if name in types]
    return _listed(names, is_plural=types != ['null'])


def _constants(found: Json) -> _Subject | None:
    """Names the first values when all of them make the message too long."""
    names = [_dumped(element) for element in _as_list(found)]
    shown = _fitting(names)
    if len(shown) == len(names):
        return _counted(names, 'value')
    if not shown:
        return None
    listed = ', '.join(shown)
    more = len(names) - len(shown)
    return _Subject(name=f'values {listed} and {more} more', is_plural=True)


def _fitting(names: list[str]) -> list[str]:
    lengths = itertools.accumulate(len(name) for name in names)
    return [
        name
        for name, length in zip(names, lengths, strict=True)
        if length <= _MAX_NAME_LENGTH
    ]


def _counted(
    names: Sequence[str],
    noun: str,
    *,
    plural: str | None = None,
) -> _Subject:
    is_plural = len(names) > 1
    listed = _listed(list(names), is_plural=is_plural)
    if is_plural:
        noun = plural or f'{noun}s'
    return _Subject(name=f'{noun} {listed.name}', is_plural=is_plural)


def _listed(names: list[str], *, is_plural: bool) -> _Subject:
    *first, last = names
    name = ' and '.join((', '.join(first), last)) if first else last
    return _Subject(name=name, is_plural=is_plural)


def _own_bound(
    differing: _JsonObject,
    whole: _JsonObject,
    keyword: str,
) -> int | None:
    bound = differing.get(keyword)
    if isinstance(bound, int) and bound != whole.get(keyword):
        return bound
    return None


def _defined(
    schema: jsonschema_rs.CanonicalSchema,
) -> _JsonObject:
    """The schema itself when it is written as a reference."""
    followed: set[str] = set()
    view = schema.view()
    while (
        isinstance(view, jsonschema_rs.canonical.ReferenceView)
        and view.uri not in followed
    ):
        followed.add(view.uri)
        schema = schema.definition(view.uri) or schema
        view = schema.view()
    dumped: object = schema.to_json_schema()
    return _without(dumped, ('$schema',)) if _is_object(dumped) else {}


def _dumped(found: Json) -> str:
    return json.dumps(found, ensure_ascii=False)


def _without(schema: _JsonObject, keywords: Iterable[str]) -> _JsonObject:
    return {
        keyword: found
        for keyword, found in schema.items()
        if keyword not in keywords
    }


def _uri(node: _Node) -> str:
    base_uri = node.resolver.base_uri
    fragment = quote(node.pointer, safe='/~')
    return f'{base_uri}#{fragment}'


def _escape(key: str | int) -> str:
    return str(key).replace('~', '~0').replace('/', '~1')


def _join(pointer: str, *keys: str | int) -> str:
    return '/'.join((pointer, *map(_escape, keys)))


@final
class _Report:
    """Changes with the operations they affect."""

    __slots__ = ('_operations',)

    def __init__(self) -> None:
        self._operations: dict[Change, list[str]] = {}

    def add(
        self,
        finding: _Finding,
        *,
        direction: Direction,
        operation: str,
    ) -> None:
        change = Change(
            level=finding.level,
            direction=direction,
            location=f'#{finding.location}',
            message=finding.message,
            operations=(),
        )
        self._operations.setdefault(change, []).append(operation)

    def changes(self) -> list[Change]:
        return [
            dataclasses.replace(
                change,
                operations=tuple(dict.fromkeys(operations)),
            )
            for change, operations in self._operations.items()
        ]


_Schemas: TypeAlias = '_SchemaComparison | _ComparedSchemas'


@final
class _Detector:
    __slots__ = ('_new', '_old', '_report', '_schemas')

    def __init__(
        self,
        old: DumpedSchema,
        new: DumpedSchema,
        registry: jsonschema_rs.Registry,
        schemas: _Schemas,
    ) -> None:
        self._old = _root(old, registry.resolver(_OLD_URI))
        self._new = _root(new, registry.resolver(_NEW_URI))
        self._report = _Report()
        self._schemas = schemas

    def detect(self) -> list[Change]:
        new_operations = {
            operation.key: operation for operation in _operations(self._new)
        }
        for old_operation in _operations(self._old):
            self._operation(
                old_operation,
                new_operations.get(old_operation.key),
            )
        return self._report.changes()

    def _operation(
        self,
        old_operation: _Operation,
        new_operation: _Operation | None,
    ) -> None:
        if new_operation is None:
            self._report.add(
                _Finding(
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

    def _request(self, old: _Operation, new: _Operation) -> None:
        for finding in itertools.chain(
            _security_changes(old, new),
            _parameter_changes(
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

    def _request_body(self, old: _Operation, new: _Operation) -> None:
        old_body = old.node.referenced('requestBody')
        new_body = new.node.referenced('requestBody')
        if not new_body.exists:
            if old_body.exists:
                self._report.add(
                    _Finding(
                        location=old_body.pointer,
                        message='request body removed',
                    ),
                    direction='request',
                    operation=new.label,
                )
            return
        if _is_required(new_body) and not _is_required(old_body):
            message = (
                'request body became required'
                if old_body.exists
                else 'required request body added'
            )
            self._report.add(
                _Finding(location=new_body.pointer, message=message),
                direction='request',
                operation=new.label,
            )
        for finding in _media_type_changes(
            old_body.child(_MEDIA_TYPES),
            new_body.child(_MEDIA_TYPES),
            'request',
            self._schemas,
        ):
            self._report.add(
                finding,
                direction='request',
                operation=new.label,
            )

    def _responses(self, old: _Operation, new: _Operation) -> None:
        old_responses = old.node.child('responses')
        new_responses = new.node.child('responses')
        for pair in _status_pairs(old_responses.spec, new_responses.spec):
            new_response = new_responses.referenced(pair.new)
            if pair.old is None:
                self._report.add(
                    _Finding(
                        location=new_response.pointer,
                        message=_added_status_message(pair.new),
                    ),
                    direction='response',
                    operation=new.label,
                )
                continue
            for finding in _response_changes(
                old_responses.referenced(pair.old),
                new_response,
                self._schemas,
            ):
                self._report.add(
                    finding,
                    direction='response',
                    operation=new.label,
                )
