"""Messages that say what has changed."""

import dataclasses
import itertools
import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Final, final
from urllib.parse import unquote

import jsonschema_rs

from dmr.internal.compat import frozen
from dmr.openapi.breaking.changes import Change, Direction, JsonObject
from dmr.openapi.breaking.documents import Finding, Node, uri
from dmr.openapi.breaking.keywords import (
    ADDITIONAL_PROPERTIES,
    PATTERN_PROPERTIES,
    PROPERTIES,
    REFERENCE,
    REQUIRED,
)
from dmr.openapi.breaking.pointers import (
    as_list,
    as_object,
    is_object,
    unescape,
)
from dmr.types import Json

DIRECTION_MESSAGES: Final[Mapping[Direction, str]] = frozen({
    'request': 'some values are no longer accepted',
    'response': 'new values may now be returned',
})
REMOVED_MEDIA_TYPE: Final[Mapping[Direction, str]] = frozen({
    'request': 'media type "{0}" is no longer accepted',
    'response': 'media type "{0}" is no longer returned',
})


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Subject:
    """What a change concerns, as messages name it."""

    name: str
    is_plural: bool = True

    def message(self, direction: Direction) -> str:
        """The message for a change in the direction."""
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
        differing: JsonObject,
        accepted: JsonObject,
    ) -> Subject | None:
        """Bounds that the whole schema has do not tell the difference."""
        bounds = (self.lower, self.upper)
        if without(differing, bounds) != without(accepted, bounds):
            return None
        limits = self._limits(
            _own_bound(differing, accepted, self.lower),
            _own_bound(differing, accepted, self.upper),
        )
        return Subject(name=' '.join((self.named, *limits)))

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

    schema: JsonObject
    messages: Mapping[Direction, str]


def object_limits(wider: Node, narrower: Node) -> Iterator[_Limit]:
    """Restrictions that the narrower object schema adds."""
    yield from _required_limits(wider.spec, narrower.spec)
    yield from _replaced_limits(wider, narrower)
    yield from _undeclared_limits(wider.spec, narrower.spec)
    yield from _dropped_limits(
        wider.child(PROPERTIES).spec,
        narrower.child(PROPERTIES).spec,
    )


def _dropped_limits(
    wider: JsonObject,
    narrower: JsonObject,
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
    subject: Subject


def _properties(names: list[str]) -> _Properties | None:
    if not names:
        return None
    quoted = [f'"{name}"' for name in names]
    return _Properties(
        names=names,
        subject=counted(quoted, 'property', plural='properties'),
    )


def _required_limits(
    wider: JsonObject,
    narrower: JsonObject,
) -> Iterator[_Limit]:
    optional = as_list(wider.get(REQUIRED))
    required = [
        name
        for name in as_list(narrower.get(REQUIRED))
        if isinstance(name, str) and name not in optional
    ]
    if required:
        declared = as_object(wider.get(PROPERTIES))
        yield _Limit(
            schema={REQUIRED: as_list(narrower.get(REQUIRED))},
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


def _replaced_limits(wider: Node, narrower: Node) -> Iterator[_Limit]:
    """Properties that only the narrower schema declares, some required."""
    declared = narrower.child(PROPERTIES)
    own = [
        name
        for name in declared.spec
        if name not in wider.child(PROPERTIES).spec
    ]
    replaced = _properties([
        name
        for name in own
        if name in as_list(narrower.spec.get(REQUIRED))
        and name not in as_list(wider.spec.get(REQUIRED))
    ])
    if replaced is not None:
        named = replaced.subject.name
        yield _Limit(
            schema={
                REQUIRED: list(replaced.names),
                PROPERTIES: {
                    name: {REFERENCE: uri(declared.child(name))} for name in own
                },
            },
            messages={
                'request': f'required {named} added',
                'response': f'required {named} removed',
            },
        )


def _undeclared_limits(
    wider: JsonObject,
    narrower: JsonObject,
) -> Iterator[_Limit]:
    if (
        narrower.get(ADDITIONAL_PROPERTIES) is False
        and wider.get(ADDITIONAL_PROPERTIES) is not False
    ):
        yield _Limit(
            schema={
                ADDITIONAL_PROPERTIES: False,
                **{
                    keyword: dict.fromkeys(
                        as_object(narrower.get(keyword)),
                        True,
                    )
                    for keyword in (PROPERTIES, PATTERN_PROPERTIES)
                },
            },
            messages={
                'request': 'additional properties are no longer accepted',
                'response': 'additional properties may now be returned',
            },
        )


def referenced_name(reference: str) -> str:
    """The name of the schema that the reference leads to."""
    return unescape(unquote(reference.rpartition('/')[2]))


def schema_subject(
    differing: JsonObject,
    accepted: JsonObject,
) -> Subject | None:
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
    return None if measure is None else measure.subject(differing, accepted)


def _types(found: Json) -> Subject:
    types = found if isinstance(found, list) else [found]
    names = [named for name, named in _TYPE_NAMES.items() if name in types]
    return listed_subject(names, is_plural=types != ['null'])


def _constants(found: Json) -> Subject | None:
    """Names the first values when all of them make the message too long."""
    names = [dumped_json(element) for element in as_list(found)]
    shown = _fitting(names)
    if len(shown) == len(names):
        return counted(names, 'value')
    if not shown:
        return None
    listed = ', '.join(shown)
    more = len(names) - len(shown)
    return Subject(name=f'values {listed} and {more} more', is_plural=True)


def _fitting(names: list[str]) -> list[str]:
    lengths = itertools.accumulate(len(name) for name in names)
    return [
        name
        for name, length in zip(names, lengths, strict=True)
        if length <= _MAX_NAME_LENGTH
    ]


def counted(
    names: Sequence[str],
    noun: str,
    *,
    plural: str | None = None,
) -> Subject:
    """The names with the noun in the matching number."""
    is_plural = len(names) > 1
    listed = listed_subject(list(names), is_plural=is_plural)
    if is_plural:
        noun = plural or f'{noun}s'
    return Subject(name=f'{noun} {listed.name}', is_plural=is_plural)


def listed_subject(names: list[str], *, is_plural: bool) -> Subject:
    """The names joined the way a sentence lists them."""
    *first, last = names
    name = ' and '.join((', '.join(first), last)) if first else last
    return Subject(name=name, is_plural=is_plural)


def _own_bound(
    differing: JsonObject,
    accepted: JsonObject,
    keyword: str,
) -> int | None:
    bound = differing.get(keyword)
    if isinstance(bound, int) and bound != accepted.get(keyword):
        return bound
    return None


def defined(
    schema: jsonschema_rs.CanonicalSchema,
) -> JsonObject:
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
    return without(dumped, ('$schema',)) if is_object(dumped) else {}


def dumped_json(found: Json) -> str:
    """The value as JSON text."""
    return json.dumps(found, ensure_ascii=False)


def without(schema: JsonObject, keywords: Iterable[str]) -> JsonObject:
    """The schema without the keywords."""
    return {
        keyword: found
        for keyword, found in schema.items()
        if keyword not in keywords
    }


@final
class Report:
    """Changes with the operations they affect."""

    __slots__ = ('_operations',)

    def __init__(self) -> None:
        """Start with no changes."""
        self._operations: dict[Change, list[str]] = {}

    def add(
        self,
        finding: Finding,
        *,
        direction: Direction,
        operation: str,
    ) -> None:
        """Record the finding for the operation."""
        change = Change(
            level=finding.level,
            direction=direction,
            location=f'#{finding.location}',
            message=finding.message,
            operations=(),
        )
        self._operations.setdefault(change, []).append(operation)

    def changes(self) -> list[Change]:
        """Recorded changes, each with all operations it affects."""
        return [
            dataclasses.replace(
                change,
                operations=tuple(dict.fromkeys(operations)),
            )
            for change, operations in self._operations.items()
        ]
