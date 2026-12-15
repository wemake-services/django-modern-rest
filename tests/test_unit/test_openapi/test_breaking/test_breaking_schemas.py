import dataclasses
from collections.abc import Callable
from typing import Final, final

import pytest

from dmr.negotiation import ContentType
from dmr.openapi.breaking import (
    Change,
    Direction,
    Level,
    find_breaking_changes,
)
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (  # noqa: WPS235
    api,
    change,
    media,
    object_schema,
    operation,
    receiving,
    ref,
    responding,
    returning,
    spec,
)

_STRING: Final[DumpedSchema] = {'type': 'string'}
_INTEGER: Final[DumpedSchema] = {'type': 'integer'}
_UNCOMPARABLE: Final[DumpedSchema] = {'type': 'string', 'pattern': r'a\Z'}
_USER: Final = ref('schemas', 'User')
_DYNAMIC_USER: Final = {'$dynamicRef': '#/components/schemas/User'}
_BODY: Final = (
    '#/paths/~1users/post/requestBody/content/application~1json/schema'
)
_RESPONSE: Final = (
    '#/paths/~1users/post/responses/200/content/application~1json/schema'
)
_FEWER_VALUES: Final = 'some values are no longer accepted'
_MORE_VALUES: Final = 'new values may now be returned'
_UNKNOWN: Final = 'schema changed, compatibility unknown'


def _possible(
    location: str,
    message: str,
    *,
    direction: Direction = 'request',
    operations: tuple[str, ...] = ('POST /users',),
) -> Change:
    return change(
        location,
        message,
        direction=direction,
        level=Level.unknown,
        operations=operations,
    )


def _named(pattern: str) -> DumpedSchema:
    return {'type': 'object', 'patternProperties': {pattern: _STRING}}


def _with_shared_response(schema: DumpedSchema) -> DumpedSchema:
    shared = ref('responses', 'User')
    return api(
        {'responses': {'200': shared, '201': shared}},
        responses={'User': {'description': 'ok', **media(schema)}},
    )


@final
@dataclasses.dataclass(frozen=True, slots=True)
class _Described:
    schema: DumpedSchema
    components: dict[str, DumpedSchema]


def _described(schema: DumpedSchema, **components: DumpedSchema) -> _Described:
    return _Described(schema, components)


@final
@dataclasses.dataclass(frozen=True, slots=True)
class _Side:
    document: Callable[..., DumpedSchema]
    expected: Change


_REQUEST: Final = _Side(receiving, _possible(_BODY, _FEWER_VALUES))
_SIDES: Final = (
    pytest.param(_REQUEST, id='request'),
    pytest.param(
        _Side(
            returning,
            _possible(_RESPONSE, _MORE_VALUES, direction='response'),
        ),
        id='response',
    ),
)


@pytest.mark.parametrize('side', _SIDES)
@pytest.mark.parametrize(
    ('wide', 'narrow'),
    [
        pytest.param(
            _described({'type': 'number'}),
            _described(_INTEGER),
            id='number-became-integer',
        ),
        pytest.param(
            _described({'enum': ['a', 'b']}),
            _described({'enum': ['a']}),
            id='enum-value-removed',
        ),
        pytest.param(
            _described({'enum': [1, True]}),
            _described({'enum': [True, True]}),
            id='number-replaced-with-boolean-equal-to-it',
        ),
        pytest.param(
            _described(object_schema(name=_STRING)),
            _described({**object_schema(name=_STRING), 'required': ['name']}),
            id='property-became-required',
        ),
        pytest.param(
            _described(object_schema(tags={'type': 'array'})),
            _described(
                object_schema(tags={'type': 'array', 'items': _STRING}),
            ),
            id='item-schema-added-to-property',
        ),
        pytest.param(
            _described(_USER, User={}),
            _described(_USER, User=_STRING),
            id='reference-target-narrowed',
        ),
        pytest.param(
            _described(_DYNAMIC_USER, User={}),
            _described(_DYNAMIC_USER, User=_STRING),
            id='dynamic-reference-target-narrowed',
        ),
        pytest.param(
            _described(
                _USER,
                User=object_schema(name=ref('schemas', 'Name')),
                Name={},
            ),
            _described(
                _USER,
                User=object_schema(name=ref('schemas', 'Name')),
                Name=_STRING,
            ),
            id='schema-behind-two-references-narrowed',
        ),
    ],
)
def test_narrowed_schema(
    *,
    wide: _Described,
    narrow: _Described,
    side: _Side,
) -> None:
    """Ensures that requests must not narrow and responses must not widen."""
    sides = (wide, narrow) if side is _REQUEST else (narrow, wide)
    old, new = (
        side.document(described.schema, **described.components)
        for described in sides
    )

    assert find_breaking_changes(old, new) == [side.expected]
    assert find_breaking_changes(new, old) == []


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            receiving(_STRING),
            receiving({'anyOf': [_STRING]}),
            id='schema-written-differently',
        ),
        pytest.param(
            receiving({'anyOf': [_STRING, _INTEGER]}),
            receiving({'anyOf': [_INTEGER, _STRING]}),
            id='alternatives-reordered',
        ),
        pytest.param(
            receiving(_USER, User=_STRING),
            receiving(ref('schemas', 'Person'), Person=_STRING),
            id='component-renamed',
        ),
        pytest.param(
            receiving(_UNCOMPARABLE),
            receiving(_UNCOMPARABLE),
            id='uncomparable-schema-unchanged',
        ),
        pytest.param(
            receiving(_USER, User=_UNCOMPARABLE),
            receiving(_USER, User=_UNCOMPARABLE),
            id='uncomparable-reference-target-unchanged',
        ),
        pytest.param(
            receiving(
                _USER,
                User=object_schema(name=_UNCOMPARABLE, friend=_USER),
            ),
            receiving(
                _USER,
                User=object_schema(name=_UNCOMPARABLE, friend=_USER),
            ),
            id='uncomparable-recursive-schema-unchanged',
        ),
        pytest.param(
            receiving({**_UNCOMPARABLE, 'examples': [{'$ref': '#/missing'}]}),
            receiving({**_UNCOMPARABLE, 'examples': [{'$ref': '#/missing'}]}),
            id='reference-like-example-unchanged',
        ),
        pytest.param(
            api(responding(_STRING)),
            api(responding(_STRING, key='itemSchema')),
            id='response-schema-became-item-schema',
        ),
        pytest.param(
            receiving(_STRING, Unused=_STRING),
            receiving(_STRING, Unused=_INTEGER),
            id='unused-component-narrowed',
        ),
    ],
)
def test_compatible(*, old: DumpedSchema, new: DumpedSchema) -> None:
    """Ensures that compatible changes are not reported."""
    assert find_breaking_changes(old, new) == []


@pytest.mark.parametrize(
    ('old', 'new', 'expected'),
    [
        pytest.param(
            receiving(_STRING),
            receiving(_UNCOMPARABLE),
            [_possible(_BODY, _UNKNOWN)],
            id='pattern-not-supported',
        ),
        pytest.param(
            receiving(_named('^a')),
            receiving(_named('a$')),
            [_possible(_BODY, _UNKNOWN)],
            id='property-name-patterns-not-compared',
        ),
        pytest.param(
            receiving(_STRING),
            receiving(ref('schemas', 'Missing')),
            [_possible(_BODY, _UNKNOWN)],
            id='reference-leads-nowhere',
        ),
        pytest.param(
            receiving(_USER, User=_UNCOMPARABLE),
            receiving(_USER, User={**_UNCOMPARABLE, 'maxLength': 1}),
            [_possible(_BODY, _UNKNOWN)],
            id='uncomparable-reference-target-changed',
        ),
        pytest.param(
            api(responding(_STRING, key='itemSchema')),
            api(responding(_INTEGER, key='itemSchema')),
            [
                _possible(
                    '#/paths/~1users/post/responses/200/content'
                    '/application~1json/itemSchema',
                    _MORE_VALUES,
                    direction='response',
                ),
            ],
            id='item-schema-replaced',
        ),
        pytest.param(
            api(
                {**operation(body=_USER), **responding(_USER)},
                schemas={
                    'User': object_schema(name=_STRING),
                },
            ),
            api(
                {**operation(body=_USER), **responding(_USER)},
                schemas={
                    'User': object_schema(name=_INTEGER),
                },
            ),
            [
                _possible(_BODY, _FEWER_VALUES),
                _possible(_RESPONSE, _MORE_VALUES, direction='response'),
            ],
            id='property-of-request-and-response-schema-replaced',
        ),
        pytest.param(
            spec(
                {
                    '/users': {
                        'post': {'requestBody': ref('requestBodies', 'User')},
                    },
                    '/admins': {
                        'put': {'requestBody': ref('requestBodies', 'User')},
                    },
                },
                requestBodies={'User': media({})},
            ),
            spec(
                {
                    '/users': {
                        'post': {'requestBody': ref('requestBodies', 'User')},
                    },
                    '/admins': {
                        'put': {'requestBody': ref('requestBodies', 'User')},
                    },
                },
                requestBodies={'User': media(_STRING)},
            ),
            [
                _possible(
                    '#/components/requestBodies/User/content'
                    '/application~1json/schema',
                    _FEWER_VALUES,
                    operations=('POST /users', 'PUT /admins'),
                ),
            ],
            id='shared-request-body-narrowed',
        ),
        pytest.param(
            spec({'/users/{id}': {'post': operation(body={})}}),
            spec({'/users/{id}': {'post': operation(body=_STRING)}}),
            [
                _possible(
                    '#/paths/~1users~1{id}/post/requestBody/content'
                    '/application~1json/schema',
                    _FEWER_VALUES,
                    operations=('POST /users/{id}',),
                ),
            ],
            id='schema-under-path-with-parameter-narrowed',
        ),
        pytest.param(
            _with_shared_response(_STRING),
            _with_shared_response({}),
            [
                _possible(
                    '#/components/responses/User/content'
                    '/application~1json/schema',
                    _MORE_VALUES,
                    direction='response',
                ),
            ],
            id='response-shared-by-two-statuses-widened',
        ),
        pytest.param(
            api({
                'requestBody': {
                    'content': {
                        ContentType.json: {'schema': {}},
                        'text/plain': {'schema': {}},
                    },
                },
            }),
            api({
                'requestBody': {
                    'content': {
                        ContentType.json: {'schema': {}},
                        'text/plain': {'schema': _STRING},
                    },
                },
            }),
            [
                _possible(
                    '#/paths/~1users/post/requestBody/content/text~1plain/schema',
                    _FEWER_VALUES,
                ),
            ],
            id='one-of-two-media-types-narrowed',
        ),
    ],
)
def test_possibly_breaking(
    *,
    old: DumpedSchema,
    new: DumpedSchema,
    expected: list[Change],
) -> None:
    """Ensures that changes that may break clients are reported."""
    assert find_breaking_changes(old, new) == expected
