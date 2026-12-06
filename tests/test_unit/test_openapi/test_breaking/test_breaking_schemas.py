import dataclasses
import itertools
from collections.abc import Callable
from typing import Final, final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (  # noqa: WPS235
    ARRAY,
    BODY_LOCATION,
    INTEGER,
    JSON,
    NOTHING,
    RESPONSE_LOCATION,
    SHORT_STRING,
    STRING,
    UNCOMPARABLE,
    Described,
    api,
    described,
    media,
    narrowed,
    object_schema,
    operation,
    receiving,
    ref,
    responding,
    returning,
    spec,
    unproven,
    widened,
)

_VERY_DEEP: Final = 100


_USER_LOCATION: Final = '#/components/schemas/User'


def _node() -> DumpedSchema:
    return object_schema(next=ref('schemas', 'Node'))


def _dynamic_ref(name: str) -> DumpedSchema:
    return {'$dynamicRef': f'#/components/schemas/{name}'}


def _beside_node(properties: DumpedSchema, **keywords: object) -> DumpedSchema:
    return {
        'type': 'object',
        'properties': {**properties, 'node': ref('schemas', 'Node')},
        **keywords,
    }


def _annotations() -> dict[str, object]:
    return {
        'title': 'User',
        'description': 'A user',
        'deprecated': True,
        'default': {},
        'examples': [{}],
    }


def _matching(pattern: str) -> DumpedSchema:
    return {'type': 'string', 'pattern': pattern}


def _listing(name: str) -> DumpedSchema:
    return {'type': 'array', 'items': ref('schemas', name)}


def _nested(schema: DumpedSchema, depth: int = 10) -> dict[str, DumpedSchema]:
    names = [f'Level{level}' for level in range(depth)]
    levels = {
        name: {'type': 'array', 'items': ref('schemas', target)}
        for target, name in itertools.pairwise(names)
    }
    return {'Level0': schema, **levels}


def _top(depth: int) -> str:
    last = depth - 1
    return f'Level{last}'


def _receiving_nested(schema: DumpedSchema, *, depth: int) -> DumpedSchema:
    return receiving(
        ref('schemas', _top(depth)),
        **_nested(schema, depth=depth),
    )


def _user(tags: DumpedSchema) -> DumpedSchema:
    return object_schema(
        friend=ref('schemas', 'User'),
        parent={
            'anyOf': [ref('schemas', 'User'), ref('schemas', 'Nothing')],
        },
        parents={
            'type': 'array',
            'prefixItems': [
                ref('schemas', 'User'),
                ref('schemas', 'Nothing'),
            ],
        },
        tags=tags,
    )


@final
@dataclasses.dataclass(frozen=True, slots=True)
class _Side:
    document: Callable[..., DumpedSchema]
    location: str
    change: Callable[[str], Change]


_REQUEST: Final = _Side(receiving, BODY_LOCATION, narrowed)
_RESPONSE: Final = _Side(returning, RESPONSE_LOCATION, widened)
_SIDES: Final = (
    pytest.param(_REQUEST, id='request'),
    pytest.param(_RESPONSE, id='response'),
)


def _assert_narrowed(
    wide: Described,
    narrow: Described,
    location: str,
    side: _Side,
) -> None:
    accepted = (wide, narrow) if side is _REQUEST else (narrow, wide)
    old, new = (
        side.document(described.schema, **described.components)
        for described in accepted
    )
    absolute = (
        location if location.startswith('#') else side.location + location
    )
    assert find_breaking_changes(old, new) == [side.change(absolute)]
    assert not find_breaking_changes(new, old)


@pytest.mark.parametrize('side', _SIDES)
@pytest.mark.parametrize(
    ('wide', 'narrow', 'location'),
    [
        pytest.param(
            object_schema(name=STRING),
            object_schema(name=SHORT_STRING),
            '/properties/name',
            id='property-schema-narrowed',
        ),
        pytest.param(
            ARRAY,
            {'type': 'array', 'items': SHORT_STRING},
            '/items',
            id='array-items-schema-narrowed',
        ),
        pytest.param(
            {'type': 'object', 'additionalProperties': STRING},
            {
                'type': 'object',
                'additionalProperties': SHORT_STRING,
            },
            '/additionalProperties',
            id='additional-properties-schema-narrowed',
        ),
        pytest.param(
            {'anyOf': [STRING, INTEGER, NOTHING]},
            {
                'anyOf': [STRING, {**INTEGER, 'minimum': 0}, NOTHING],
            },
            '/anyOf/1',
            id='one-of-several-alternatives-narrowed',
        ),
        pytest.param(
            {
                'type': 'array',
                'prefixItems': [STRING],
                'items': {},
            },
            ARRAY,
            '',
            id='first-item-schema-moved-to-items',
        ),
        pytest.param(
            {
                **object_schema(name=STRING),
                'additionalProperties': {},
            },
            {'type': 'object', 'additionalProperties': STRING},
            '',
            id='property-schema-moved-to-additional-properties',
        ),
        pytest.param(
            {'type': 'object', 'additionalProperties': True},
            {'type': 'object', 'additionalProperties': STRING},
            '',
            id='additional-properties-flag-replaced-with-schema',
        ),
        pytest.param(
            object_schema(
                name={'anyOf': [SHORT_STRING, STRING]},
                age=INTEGER,
            ),
            object_schema(
                name={'anyOf': [{**STRING, 'maxLength': 3}, STRING]},
                age={**INTEGER, 'minimum': 0},
            ),
            '/properties/age',
            id='property-narrowed-next-to-alternative-narrowed-within-wider',
        ),
        pytest.param(
            object_schema(name=STRING, age=INTEGER),
            object_schema(
                name=SHORT_STRING,
                age={**INTEGER, 'minimum': 0},
            ),
            '',
            id='several-properties-narrowed',
        ),
    ],
)
def test_narrowed_schema(
    *,
    wide: DumpedSchema,
    narrow: DumpedSchema,
    location: str,
    side: _Side,
) -> None:
    """Ensures that requests must not narrow and responses must not widen."""
    _assert_narrowed(described(wide), described(narrow), location, side)


@pytest.mark.parametrize('side', _SIDES)
@pytest.mark.parametrize(
    ('wide', 'narrow', 'location'),
    [
        pytest.param(
            described(ref('schemas', 'Tags'), Tags=ARRAY),
            described({**ref('schemas', 'Tags'), 'minItems': 1}, Tags=ARRAY),
            '',
            id='keyword-added-next-to-reference',
        ),
        pytest.param(
            described(
                object_schema(tags=ref('schemas', 'Tags')),
                Tags=ARRAY,
                Tag={**ARRAY, 'maxItems': 1},
            ),
            described(
                object_schema(tags=ref('schemas', 'Tag')),
                Tags=ARRAY,
                Tag={**ARRAY, 'maxItems': 1},
            ),
            '/properties/tags',
            id='property-reference-replaced',
        ),
        pytest.param(
            described(
                object_schema(
                    tags={'anyOf': [ref('schemas', 'Tags'), NOTHING]},
                ),
                Tags=ARRAY,
            ),
            described(
                object_schema(
                    tags={'anyOf': [NOTHING, ref('schemas', 'Tags')]},
                ),
                Tags={**ARRAY, 'minItems': 1},
            ),
            '#/components/schemas/Tags',
            id='optional-reference-target-narrowed',
        ),
        pytest.param(
            described(
                object_schema(
                    owner=ref('schemas', 'User'),
                    members=_listing('User'),
                ),
                User=object_schema(age=INTEGER),
            ),
            described(
                object_schema(
                    owner=ref('schemas', 'User'),
                    members=_listing('User'),
                ),
                User=object_schema(age={**INTEGER, 'minimum': 0}),
            ),
            f'{_USER_LOCATION}/properties/age',
            id='component-changed-behind-property-and-array',
        ),
        *[
            pytest.param(
                described(
                    {**ref('schemas', 'User'), keyword: annotation},
                    User=object_schema(name=STRING),
                ),
                described(
                    {**ref('schemas', 'User'), keyword: annotation},
                    User=object_schema(name=SHORT_STRING),
                ),
                f'{_USER_LOCATION}/properties/name',
                id=f'reference-target-narrowed-next-to-{keyword}',
            )
            for keyword, annotation in _annotations().items()
        ],
    ],
)
def test_narrowed_schema_with_components(
    *,
    wide: Described,
    narrow: Described,
    location: str,
    side: _Side,
) -> None:
    """Ensures that narrowing is found behind references."""
    _assert_narrowed(wide, narrow, location, side)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            receiving(STRING),
            receiving({'type': ['string', 'integer']}),
            id='request-schema-widened',
        ),
        pytest.param(
            api(responding({'type': ['string', 'null']})),
            api(responding(STRING)),
            id='response-schema-narrowed',
        ),
        pytest.param(
            receiving(STRING),
            receiving({'anyOf': [STRING]}),
            id='schema-written-differently',
        ),
        pytest.param(
            api(responding(STRING)),
            api(responding(STRING, key='itemSchema')),
            id='response-schema-became-item-schema',
        ),
        pytest.param(
            receiving(UNCOMPARABLE),
            receiving(UNCOMPARABLE),
            id='uncomparable-schema-unchanged',
        ),
        pytest.param(
            receiving(ref('schemas', 'Tag'), Tag=UNCOMPARABLE),
            receiving(ref('schemas', 'Tag'), Tag=UNCOMPARABLE),
            id='uncomparable-reference-target-unchanged',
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
            receiving(STRING),
            receiving(INTEGER),
            [
                narrowed(BODY_LOCATION),
            ],
            id='request-schema-narrowed',
        ),
        pytest.param(
            returning(STRING),
            returning({'type': ['string', 'null']}),
            [
                widened(RESPONSE_LOCATION),
            ],
            id='response-schema-widened',
        ),
        pytest.param(
            spec(
                {
                    '/users/{user_id}': {
                        'post': operation(
                            body={'$ref': '#/components/schemas/User'},
                        ),
                    },
                },
                schemas={'User': {'type': 'object'}},
            ),
            spec(
                {
                    '/users/{user_id}': {
                        'post': operation(
                            body={'$ref': '#/components/schemas/User'},
                        ),
                    },
                },
                schemas={'User': {'type': 'object', 'required': ['name']}},
            ),
            [
                Change(
                    level='breaking',
                    direction='request',
                    location=_USER_LOCATION,
                    message='schema accepts fewer values',
                    operations=('POST /users/{user_id}',),
                ),
            ],
            id='referenced-schema-narrowed',
        ),
        pytest.param(
            receiving({'type': 'string', 'pattern': '^a+$'}),
            receiving({'type': 'string', 'pattern': '^(a|b)+$'}),
            [
                unproven(BODY_LOCATION),
            ],
            id='schema-change-not-proven',
        ),
        pytest.param(
            receiving(UNCOMPARABLE),
            receiving({'type': 'string', 'pattern': r'ab\Z'}),
            [
                unproven(BODY_LOCATION),
            ],
            id='pattern-not-supported',
        ),
        pytest.param(
            api(responding(STRING, key='itemSchema')),
            api(
                responding(
                    {'type': ['string', 'null']},
                    key='itemSchema',
                ),
            ),
            [
                widened(
                    '#/paths/~1users/post/responses/200/content/application~1json/itemSchema',
                ),
            ],
            id='response-item-schema-widened',
        ),
        pytest.param(
            receiving(STRING),
            api({
                **operation(),
                'requestBody': {
                    'required': True,
                    **media(INTEGER, '*/*'),
                },
            }),
            [
                narrowed(
                    '#/paths/~1users/post/requestBody/content/*~1*/schema',
                ),
            ],
            id='request-schema-narrowed-under-range',
        ),
        pytest.param(
            api(
                {
                    **operation(),
                    'requestBody': ref('requestBodies', 'User'),
                },
                requestBodies={'User': media(STRING)},
            ),
            api(
                {
                    **operation(),
                    'requestBody': ref('requestBodies', 'User'),
                },
                requestBodies={'User': media(INTEGER)},
            ),
            [
                narrowed(
                    '#/components/requestBodies/User/content/application~1json/schema',
                ),
            ],
            id='referenced-request-body-schema-narrowed',
        ),
        pytest.param(
            api(
                {'responses': {'200': ref('responses', 'Ok')}},
                responses={'Ok': {'description': 'ok', **media(STRING)}},
            ),
            api(
                {'responses': {'200': ref('responses', 'Ok')}},
                responses={
                    'Ok': {
                        'description': 'ok',
                        'content': {JSON: ref('mediaTypes', 'Text')},
                    },
                },
                mediaTypes={'Text': {'schema': INTEGER}},
            ),
            [
                widened('#/components/mediaTypes/Text/schema'),
            ],
            id='referenced-response-schema-widened',
        ),
        pytest.param(
            spec(
                {
                    '/users': {
                        'post': operation(body=ref('schemas', 'User')),
                        'put': operation(body=ref('schemas', 'User')),
                    },
                },
                schemas={'User': object_schema()},
            ),
            spec(
                {
                    '/users': {
                        'post': operation(body=ref('schemas', 'User')),
                        'put': operation(body=ref('schemas', 'User')),
                    },
                },
                schemas={'User': {'type': 'object', 'required': ['name']}},
            ),
            [
                Change(
                    level='breaking',
                    direction='request',
                    location=_USER_LOCATION,
                    message='schema accepts fewer values',
                    operations=('POST /users', 'PUT /users'),
                ),
            ],
            id='shared-schema-narrowed',
        ),
        pytest.param(
            api(
                {
                    **operation(body=ref('schemas', 'User')),
                    **responding(ref('schemas', 'User')),
                },
                schemas={
                    'User': {
                        'type': 'object',
                        'properties': {
                            'name': STRING,
                            'tags': {**ARRAY, 'minItems': 1},
                        },
                        'required': ['name'],
                    },
                },
            ),
            api(
                {
                    **operation(body=ref('schemas', 'User')),
                    **responding(ref('schemas', 'User')),
                },
                schemas={
                    'User': {
                        'type': 'object',
                        'properties': {
                            'name': SHORT_STRING,
                            'tags': ARRAY,
                        },
                        'required': ['name', 'tags'],
                    },
                },
            ),
            [
                narrowed(_USER_LOCATION),
                widened(f'{_USER_LOCATION}/properties/tags'),
            ],
            id='schema-narrowed-for-requests-and-widened-for-responses',
        ),
        pytest.param(
            api(
                {
                    **operation(body=ref('schemas', 'User')),
                    **responding(ref('schemas', 'User')),
                },
                schemas={
                    'User': object_schema(
                        name=STRING,
                        tags={**ARRAY, 'minItems': 1},
                    ),
                },
            ),
            api(
                {
                    **operation(body=ref('schemas', 'User')),
                    **responding(ref('schemas', 'User')),
                },
                schemas={
                    'User': object_schema(name=SHORT_STRING, tags=ARRAY),
                },
            ),
            [
                narrowed(f'{_USER_LOCATION}/properties/name'),
                widened(f'{_USER_LOCATION}/properties/tags'),
            ],
            id='properties-narrowed-for-requests-and-widened-for-responses',
        ),
        *[
            pytest.param(
                receiving({
                    **object_schema(name=STRING),
                    'patternProperties': {'^x': reference_like},
                    'minProperties': 1,
                }),
                receiving({
                    **object_schema(name=SHORT_STRING),
                    'patternProperties': {'^x': reference_like},
                }),
                [
                    narrowed(f'{BODY_LOCATION}/properties/name'),
                ],
                id=f'property-narrowed-next-to-reference-like-{keyword}',
            )
            for keyword, reference_like in (
                ('const', {'const': ref('schemas', 'Missing')}),
                ('enum', {'enum': [ref('schemas', 'Missing')]}),
            )
        ],
        pytest.param(
            receiving(
                _beside_node({'name': INTEGER}, allOf=[_dynamic_ref('Limit')]),
                Node=_node(),
                Limit={'maxProperties': 5},
            ),
            receiving(
                _beside_node({'name': STRING}, allOf=[_dynamic_ref('Limit')]),
                Node=_node(),
                Limit={'maxProperties': 1},
            ),
            [unproven(BODY_LOCATION)],
            id='property-and-dynamic-reference-target-changed',
        ),
        pytest.param(
            _receiving_nested(STRING, depth=_VERY_DEEP),
            _receiving_nested(SHORT_STRING, depth=_VERY_DEEP),
            [
                unproven('#/components/schemas/Level35'),
            ],
            id='very-deeply-nested-reference-target-narrowed',
        ),
        pytest.param(
            receiving(
                {
                    'type': 'object',
                    'properties': {
                        'name': STRING,
                        'tags': {
                            'type': 'array',
                            'prefixItems': [
                                ref('schemas', 'Tag'),
                                ref('schemas', 'Tag'),
                            ],
                        },
                    },
                    'patternProperties': {
                        '^tag': ref('schemas', 'Tag'),
                        '^label': ref('schemas', 'Tag'),
                        '^node': ref('schemas', 'Node'),
                    },
                },
                Tag=STRING,
                Node={'type': 'array', 'items': ref('schemas', 'Node')},
            ),
            receiving(
                {
                    'type': 'object',
                    'properties': {
                        'name': SHORT_STRING,
                        'tags': {
                            'type': 'array',
                            'prefixItems': [
                                ref('schemas', 'Tag'),
                                ref('schemas', 'Tag'),
                            ],
                        },
                    },
                    'patternProperties': {
                        '^tag': ref('schemas', 'Tag'),
                        '^label': ref('schemas', 'Tag'),
                        '^node': ref('schemas', 'Node'),
                    },
                },
                Tag=STRING,
                Node={'type': 'array', 'items': ref('schemas', 'Node')},
            ),
            [
                unproven(f'{BODY_LOCATION}/properties/name'),
            ],
            id='property-narrowed-next-to-references',
        ),
        pytest.param(
            receiving(
                {
                    'type': 'object',
                    'properties': {'name': STRING},
                    'allOf': [ref('schemas', 'Tag')],
                    'required': ['name'],
                },
                Tag={'type': 'object'},
            ),
            receiving(
                {
                    'type': 'object',
                    'properties': {'name': SHORT_STRING},
                    'allOf': [ref('schemas', 'Tag')],
                },
                Tag={'type': 'object'},
            ),
            [
                narrowed(f'{BODY_LOCATION}/properties/name'),
            ],
            id='property-narrowed-and-became-optional-next-to-reference',
        ),
        pytest.param(
            receiving(
                {
                    **object_schema(name=STRING),
                    'dependentSchemas': {'const': ref('schemas', 'Tag')},
                    'required': ['name'],
                },
                Tag=STRING,
            ),
            receiving(
                {
                    **object_schema(name=SHORT_STRING),
                    'dependentSchemas': {'const': ref('schemas', 'Tag')},
                },
                Tag=STRING,
            ),
            [
                narrowed(f'{BODY_LOCATION}/properties/name'),
            ],
            id='property-narrowed-next-to-dependency-named-as-keyword',
        ),
        pytest.param(
            receiving(
                object_schema(name=STRING, const=ref('schemas', 'Tag')),
                Tag=STRING,
            ),
            receiving(
                object_schema(name=SHORT_STRING),
                Tag=STRING,
            ),
            [
                narrowed(f'{BODY_LOCATION}/properties/name'),
            ],
            id='property-narrowed-and-property-named-as-keyword-removed',
        ),
        pytest.param(
            receiving({
                'anyOf': [{**STRING, 'minLength': 1}, NOTHING],
                'maxLength': 5,
            }),
            receiving({'anyOf': [STRING, NOTHING], 'maxLength': 3}),
            [narrowed(BODY_LOCATION)],
            id='keyword-next-to-optional-schema-narrowed',
        ),
        pytest.param(
            returning(
                ref('schemas', 'User'),
                User=_user(ARRAY),
                Nothing=NOTHING,
            ),
            returning(
                ref('schemas', 'User'),
                User=_user({**ARRAY, 'minItems': 1}),
                Nothing=NOTHING,
            ),
            [
                unproven('#/components/schemas/User', direction='response'),
            ],
            id='recursive-response-schema-narrowed',
        ),
        pytest.param(
            receiving(
                {'anyOf': [ref('schemas', 'User'), INTEGER]},
                User=object_schema(name=ref('schemas', 'Name')),
                Name=_matching('^[a-z]+$'),
            ),
            receiving(
                {'anyOf': [ref('schemas', 'User'), {'type': 'number'}]},
                User=object_schema(name=ref('schemas', 'Name')),
                Name=_matching('^[a-c]+$'),
            ),
            [unproven(BODY_LOCATION)],
            id='alternative-widened-and-nested-reference-target-narrowed',
        ),
        pytest.param(
            returning({
                'anyOf': [_matching('^[a-c]+$'), NOTHING],
            }),
            returning({
                'anyOf': [
                    {**_matching('^[a-c]+$'), 'minLength': 1},
                    NOTHING,
                    _matching('^[a-z]+$'),
                ],
            }),
            [
                unproven(RESPONSE_LOCATION, direction='response'),
            ],
            id='alternative-narrowed-and-another-added',
        ),
        pytest.param(
            receiving({
                'anyOf': [
                    _matching('^[a-c]+$'),
                    _matching('^[a-z]+$'),
                    NOTHING,
                ],
            }),
            receiving({
                'anyOf': [{**_matching('^[a-c]+$'), 'title': 'Name'}, NOTHING],
            }),
            [unproven(BODY_LOCATION)],
            id='alternative-annotated-and-another-removed',
        ),
        pytest.param(
            receiving(object_schema(flag={'const': 1}, name=STRING)),
            receiving(object_schema(flag={'const': True}, name=STRING)),
            [
                narrowed(f'{BODY_LOCATION}/properties/flag'),
            ],
            id='property-number-replaced-with-equal-boolean',
        ),
        pytest.param(
            receiving({
                'type': 'object',
                'patternProperties': {'^name': STRING},
                'additionalProperties': {},
            }),
            receiving({'type': 'object', 'additionalProperties': STRING}),
            [narrowed(BODY_LOCATION)],
            id='pattern-property-schema-moved-to-additional-properties',
        ),
        pytest.param(
            returning(object_schema(name=STRING, age=INTEGER)),
            returning(object_schema(age=INTEGER)),
            [
                widened(RESPONSE_LOCATION),
            ],
            id='response-property-removed-next-to-unchanged',
        ),
        pytest.param(
            receiving(
                object_schema(
                    node={'anyOf': [ref('schemas', 'Node'), NOTHING]},
                ),
                Node=_node(),
            ),
            receiving(
                object_schema(
                    node={'anyOf': [ref('schemas', 'Node'), NOTHING]},
                ),
                Node={'anyOf': [_node()]},
            ),
            [unproven(BODY_LOCATION)],
            id='optional-recursive-reference-target-became-only-alternative',
        ),
    ],
)
def test_breaking(
    *,
    old: DumpedSchema,
    new: DumpedSchema,
    expected: list[Change],
) -> None:
    """Ensures that breaking changes are reported where they happen."""
    assert find_breaking_changes(old, new) == expected
