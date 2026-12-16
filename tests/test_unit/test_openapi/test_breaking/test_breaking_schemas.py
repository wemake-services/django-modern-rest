import copy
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
_NAMED: Final = object_schema(name=_STRING)
_NAMED_WITH_AGE: Final = object_schema(name=_STRING, age=_INTEGER)
_BOX: Final = ref('schemas', 'Box')
_BOX_OF_USERS: Final = {
    'type': 'object',
    'additionalProperties': _NAMED_WITH_AGE,
}
_DYNAMIC_USER: Final = {'$dynamicRef': '#/components/schemas/User'}
_BODY: Final = (
    '#/paths/~1users/post/requestBody/content/application~1json/schema'
)
_ADMINS_BODY: Final = (
    '#/paths/~1admins/post/requestBody/content/application~1json/schema'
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


def _with_two_operations(user: DumpedSchema) -> DumpedSchema:
    accepting_user = {'post': operation(body=_USER)}
    return spec(
        {'/users': accepting_user, '/admins': accepting_user},
        schemas={'User': user},
    )


def _with_two_bodies(
    users: DumpedSchema,
    admins: DumpedSchema,
    **schemas: DumpedSchema,
) -> DumpedSchema:
    return spec(
        {
            '/users': {'post': operation(body=users)},
            '/admins': {'post': operation(body=admins)},
        },
        schemas=schemas,
    )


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


_REQUEST: Final = _Side(receiving, change(_BODY, _FEWER_VALUES))
_SIDES: Final = (
    pytest.param(_REQUEST, id='request'),
    pytest.param(
        _Side(
            returning,
            change(_RESPONSE, _MORE_VALUES, direction='response'),
        ),
        id='response',
    ),
)


@pytest.mark.parametrize('side', _SIDES)
@pytest.mark.parametrize(
    ('wide', 'narrow', 'level'),
    [
        pytest.param(
            _described({'type': 'number'}),
            _described(_INTEGER),
            Level.breaking,
            id='number-became-integer',
        ),
        pytest.param(
            _described({'enum': ['a', 'b']}),
            _described({'enum': ['a']}),
            Level.breaking,
            id='enum-value-removed',
        ),
        pytest.param(
            _described({'enum': [1, True]}),
            _described({'enum': [True, True]}),
            Level.breaking,
            id='number-replaced-with-boolean-equal-to-it',
        ),
        pytest.param(
            _described(object_schema(name=_STRING)),
            _described({**object_schema(name=_STRING), 'required': ['name']}),
            Level.breaking,
            id='property-became-required',
        ),
        pytest.param(
            _described(object_schema(tags={'type': 'array'})),
            _described(
                object_schema(tags={'type': 'array', 'items': _STRING}),
            ),
            Level.unknown,
            id='item-schema-added-to-property',
        ),
        pytest.param(
            _described(_USER, User={}),
            _described(_USER, User=_STRING),
            Level.breaking,
            id='reference-target-narrowed',
        ),
        pytest.param(
            _described(_DYNAMIC_USER, User={}),
            _described(_DYNAMIC_USER, User=_STRING),
            Level.unknown,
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
            Level.breaking,
            id='schema-behind-two-references-narrowed',
        ),
        pytest.param(
            _described(object_schema(name={})),
            _described(object_schema(name=_STRING, age=_INTEGER)),
            Level.breaking,
            id='property-narrowed-next-to-optional-one',
        ),
        pytest.param(
            _described(object_schema(name=_STRING)),
            _described({
                **object_schema(name=_STRING, age=_INTEGER),
                'required': ['age'],
            }),
            Level.breaking,
            id='required-property-added',
        ),
        pytest.param(
            _described(_USER, User=object_schema(tags={'items': {}})),
            _described(
                _USER,
                User=object_schema(tags={'items': _STRING}, age=_INTEGER),
            ),
            Level.breaking,
            id='items-narrowed-next-to-optional-property',
        ),
    ],
)
def test_narrowed_schema(
    *,
    wide: _Described,
    narrow: _Described,
    level: Level,
    side: _Side,
) -> None:
    """Ensures that requests must not narrow and responses must not widen."""
    sides = (wide, narrow) if side is _REQUEST else (narrow, wide)
    old, new = (
        side.document(described.schema, **described.components)
        for described in sides
    )

    expected = dataclasses.replace(side.expected, level=level)

    assert find_breaking_changes(old, new) == [expected]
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
            receiving(_NAMED),
            receiving(_NAMED_WITH_AGE),
            id='optional-request-property-added',
        ),
        pytest.param(
            receiving({**_NAMED, 'example': {'name': 'a'}}),
            receiving({**_NAMED_WITH_AGE, 'example': {'name': 'a'}}),
            id='optional-property-added-next-to-example',
        ),
        pytest.param(
            returning(_NAMED_WITH_AGE),
            returning(_NAMED),
            id='optional-response-property-removed',
        ),
        pytest.param(
            api({
                **operation(body=_NAMED),
                **responding(object_schema(title=_STRING, pages=_INTEGER)),
            }),
            api({
                **operation(body=_NAMED_WITH_AGE),
                **responding(object_schema(title=_STRING)),
            }),
            id='request-property-added-and-response-property-removed',
        ),
        pytest.param(
            _with_two_operations(_NAMED),
            _with_two_operations(_NAMED_WITH_AGE),
            id='optional-property-added-to-schema-of-two-operations',
        ),
        pytest.param(
            receiving(object_schema(users={'type': 'array', 'items': _NAMED})),
            receiving(
                object_schema(
                    users={'type': 'array', 'items': _NAMED_WITH_AGE},
                ),
            ),
            id='optional-property-added-behind-property-and-items',
        ),
        pytest.param(
            receiving(_USER, User=object_schema(friend=_USER)),
            receiving(_USER, User=object_schema(friend=_USER, age=_INTEGER)),
            id='optional-property-added-to-recursive-schema',
        ),
        pytest.param(
            receiving(object_schema(author=_NAMED, editor=_NAMED)),
            receiving(
                object_schema(author=_NAMED_WITH_AGE, editor=_NAMED_WITH_AGE),
            ),
            id='optional-property-added-to-object-used-twice',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Users/prefixItems/0'),
                Users={'prefixItems': [_NAMED]},
            ),
            receiving(
                ref('schemas', 'Users/prefixItems/0'),
                Users={'prefixItems': [_NAMED_WITH_AGE]},
            ),
            id='optional-property-added-to-schema-referenced-inside-a-list',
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
            receiving(_NAMED),
            receiving(object_schema(title=_STRING)),
            [change(_BODY, _FEWER_VALUES)],
            id='all-properties-replaced',
        ),
        pytest.param(
            receiving({**_NAMED, 'required': ['age']}),
            receiving({**_NAMED_WITH_AGE, 'required': ['age']}),
            [change(_BODY, _FEWER_VALUES)],
            id='required-undeclared-property-declared',
        ),
        pytest.param(
            receiving({**_NAMED, 'patternProperties': {'^a': _STRING}}),
            receiving({
                **_NAMED_WITH_AGE,
                'patternProperties': {'^a': _STRING},
            }),
            [_possible(_BODY, _FEWER_VALUES)],
            id='property-added-against-pattern-properties-schema',
        ),
        pytest.param(
            receiving({**_NAMED, 'allOf': [_USER]}, User=_NAMED),
            receiving({**_NAMED_WITH_AGE, 'allOf': [_USER]}, User=_NAMED),
            [_possible(_BODY, _FEWER_VALUES)],
            id='optional-property-added-next-to-schemas-applied-together',
        ),
        pytest.param(
            receiving(_NAMED),
            receiving({**_NAMED_WITH_AGE, 'required': 'age'}),
            [_possible(_BODY, _UNKNOWN)],
            id='optional-property-added-next-to-invalid-keyword',
        ),
        pytest.param(
            receiving({'anyOf': [_USER, {'type': 'null'}]}, User=_NAMED),
            receiving(
                {'anyOf': [_USER, {'type': 'null'}]},
                User=_NAMED_WITH_AGE,
            ),
            [_possible(_BODY, _FEWER_VALUES)],
            id='optional-property-added-to-alternative',
        ),
        pytest.param(
            returning(
                object_schema(author=_USER, editor=_USER),
                User=_NAMED_WITH_AGE,
            ),
            returning(
                object_schema(
                    author=ref('schemas', 'Author'),
                    editor=_USER,
                ),
                User=_NAMED_WITH_AGE,
                Author=_NAMED,
            ),
            [_possible(_RESPONSE, _MORE_VALUES, direction='response')],
            id='property-removed-in-one-of-two-uses',
        ),
        pytest.param(
            receiving(
                {**object_schema(user=_USER), 'additionalProperties': False},
                User=object_schema(friend=_USER),
            ),
            receiving(
                {
                    **object_schema(user=_USER, owner=_USER),
                    'additionalProperties': False,
                },
                User=object_schema(friend=_USER, age=_INTEGER),
            ),
            [_possible(_BODY, _UNKNOWN)],
            id='optional-property-added-to-schema-of-new-property',
        ),
        pytest.param(
            _with_two_bodies(
                _USER,
                object_schema(user=ref('schemas', 'Admin')),
                User=_NAMED,
                Admin=object_schema(name=_STRING, age={}),
            ),
            _with_two_bodies(
                _USER,
                object_schema(user=_USER, note=_STRING),
                User=_NAMED_WITH_AGE,
            ),
            [
                _possible(_BODY, _FEWER_VALUES),
                _possible(
                    _ADMINS_BODY,
                    _FEWER_VALUES,
                    operations=('POST /admins',),
                ),
            ],
            id='property-added-for-one-operation-and-narrowed-for-another',
        ),
        pytest.param(
            api(
                {
                    **operation(body=_NAMED),
                    **responding(object_schema(box=_BOX, note=_STRING)),
                },
                schemas={'Box': _BOX_OF_USERS},
            ),
            api(
                {
                    **operation(
                        body=ref('schemas', 'Box/additionalProperties'),
                    ),
                    **responding(object_schema(box=_BOX)),
                },
                schemas={'Box': _BOX_OF_USERS},
            ),
            [_possible(_RESPONSE, _MORE_VALUES, direction='response')],
            id='property-added-in-schema-another-comparison-reads-as-written',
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
                change(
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
                change(_BODY, _FEWER_VALUES),
                change(_RESPONSE, _MORE_VALUES, direction='response'),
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
                change(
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
                change(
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
                change(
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
                change(
                    '#/paths/~1users/post/requestBody/content/text~1plain/schema',
                    _FEWER_VALUES,
                ),
            ],
            id='one-of-two-media-types-narrowed',
        ),
    ],
)
def test_reported(
    *,
    old: DumpedSchema,
    new: DumpedSchema,
    expected: list[Change],
) -> None:
    """Ensures that changes are reported with the level they are proven to."""
    assert find_breaking_changes(old, new) == expected


def test_documents_are_not_changed() -> None:
    """Ensures that the compared documents stay as they were given."""
    old = receiving(object_schema(name=_STRING))
    new = receiving(object_schema(name=_STRING, age=_INTEGER))
    expected = copy.deepcopy(new)

    assert find_breaking_changes(old, new) == []
    assert new == expected
