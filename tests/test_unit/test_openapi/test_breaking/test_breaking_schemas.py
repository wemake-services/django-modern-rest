import copy
import dataclasses
import itertools
import re
from collections.abc import Callable
from typing import Final, final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (  # noqa: WPS235
    ARRAY,
    BODY_LOCATION,
    FEWER_VALUES,
    INTEGER,
    JSON,
    MORE_VALUES,
    NOTHING,
    RESPONSE_LOCATION,
    SHORT_STRING,
    STRING,
    UNCOMPARABLE,
    Described,
    api,
    change,
    described,
    media,
    media_types,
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
_LONG_REJECTED: Final = (
    'strings longer than 5 characters are no longer accepted'
)
_LONG_RETURNED: Final = 'strings longer than 5 characters may now be returned'
_LEGAL_ENTITY_TYPES: Final = (
    'soleProprietorship',
    'trust',
    'ultimateParentCompany',
    'unincorporatedPartnership',
)
_PHONE_KINDS: Final = ['Landline', 'Mobile']
_RENAMED_PHONE_KINDS: Final = ['landline', 'mobile']
_PHONE_KIND_LOCATION: Final = '#/components/schemas/Phone/properties/kind'
_PHONE_KINDS_REJECTED: Final = (
    'values "Landline" and "Mobile" are no longer accepted'
)


def _listed_or_named(name: str, *others: DumpedSchema) -> DumpedSchema:
    return {
        'anyOf': [
            {'type': 'array', 'items': ref('schemas', name)},
            {'type': 'object', 'additionalProperties': ref('schemas', name)},
            *others,
        ],
    }


_PET: Final = {**object_schema(id=INTEGER), 'required': ['id']}
_TAGGED_PET: Final = {
    **object_schema(id=INTEGER, tag=INTEGER),
    'required': ['id'],
}
_NAMED_PET: Final = {
    **object_schema(id=INTEGER, tag=STRING),
    'required': ['id'],
}
_PETS: Final = _listed_or_named('Pet')
_LIMITED_PET: Final = {**ref('schemas', 'Pet'), 'minProperties': 1}
_PET_LIST: Final = {'type': 'array', 'items': ref('schemas', 'Pet')}
_PETS_BY_PATTERN: Final = {
    'type': 'object',
    'patternProperties': {'^pet': ref('schemas', 'Pet')},
}
_PET_CODES: Final = object_schema(
    pets={
        'anyOf': [
            {'type': 'array', 'items': ref('schemas', 'Pet')},
            NOTHING,
        ],
    },
    code=ref('schemas', 'Code'),
)
_CODE_LOCATION: Final = '#/components/schemas/Code'
_PETS_BODY_LOCATION: Final = (
    '#/paths/~1pets/post/requestBody/content/application~1json/schema'
)
_CONTACT: Final = ref('schemas', 'Contact')
_LIMIT: Final = ref('schemas', 'Limit')
_RENAMED_ONLY: Final = object_schema(
    phone=object_schema(kind={'enum': _RENAMED_PHONE_KINDS}),
)
_FAX_ONLY: Final = object_schema(
    phone=object_schema(kind={'const': 'fax'}),
)
_TYPELESS_CONTACT: Final = {
    'properties': {'phone': ref('schemas', 'Phone')},
    'required': ['phone'],
}
_EVENTS: Final = {
    'Old/Event': object_schema(event=ref('schemas', 'Event')),
    'Event': object_schema(reason=STRING),
}

_OTHER_UNCOMPARABLE: Final = {'type': 'string', 'pattern': r'b\Z'}


def _phone_of_kinds(kinds: list[str]) -> DumpedSchema:
    return {**object_schema(kind={'enum': kinds}), 'required': ['kind']}


def _with_phone(code: DumpedSchema) -> DumpedSchema:
    return {
        **object_schema(code=code, phone=ref('schemas', 'Phone')),
        'required': ['phone'],
    }


def _node_of_kinds(kinds: list[str], code: DumpedSchema) -> DumpedSchema:
    return object_schema(
        next=ref('schemas', 'Node'),
        kind={'enum': kinds},
        code=code,
    )


def _node() -> DumpedSchema:
    return object_schema(next=ref('schemas', 'Node'))


def _accepting_pet_and_node(
    *,
    pet: DumpedSchema,
    node: DumpedSchema,
) -> DumpedSchema:
    optional_node = {'anyOf': [ref('schemas', 'Node'), NOTHING]}
    return spec(
        {
            '/pets': {'post': operation(body=ref('schemas', 'Pet'))},
            '/users': {
                'post': operation(body=object_schema(node=optional_node)),
            },
        },
        schemas={'Pet': pet, 'Node': node},
    )


_LIMITED_SIZE: Final = {'maximum': 100}
_LINK: Final = {'$ref': '#/definitions/Missing'}
_LOOP_PARAMETER: Final = ref('parameters', 'Loop')
_USER_WITH_AGE: Final = {
    **object_schema(name=STRING, age=INTEGER),
    'required': ['name'],
}
_LONG_STRINGS_LOST: Final = (
    'strings longer than 5 characters are no longer accepted'
)
_ANCHORED_CHOICE: Final = {
    '$anchor': 'user',
    'allOf': [{'enum': [{'$ref': '#user'}, 1]}],
}
_BY_ANCHOR: Final = {'$ref': '#user'}


def _with_alias(name: DumpedSchema) -> DumpedSchema:
    return {
        '$id': _USER_ID,
        **object_schema(name=name, alias={'$ref': '#/properties/name'}),
    }


_USER_ID: Final = 'https://example.com/schemas/user'
_BY_ID: Final = {'$ref': _USER_ID}
_NAMED_USER: Final = {
    **object_schema(name=STRING, kind={'anyOf': [{'const': True}, NOTHING]}),
    'required': ['kind', 'name'],
}
_LEGAL_USER: Final = object_schema(kind=object_schema(code=INTEGER))


def _with_base(schema: DumpedSchema) -> DumpedSchema:
    return {'allOf': [ref('schemas', 'Base'), schema]}


def _either(keyword: str, *names: str) -> DumpedSchema:
    return {keyword: [ref('schemas', name) for name in names]}


def _tagged(tag: str, **properties: DumpedSchema) -> DumpedSchema:
    return {
        **object_schema(type={'enum': [tag]}, **properties),
        'required': ['type'],
        'additionalProperties': False,
    }


def _limited(**properties: DumpedSchema) -> DumpedSchema:
    return object_schema(
        limits={
            'type': 'object',
            'additionalProperties': ref('schemas', 'Limit'),
        },
        **properties,
    )


def _with_pets(
    pets: DumpedSchema,
    users: DumpedSchema,
    **schemas: DumpedSchema,
) -> DumpedSchema:
    return spec(
        {'/pets': {'post': pets}, '/users': {'post': users}},
        schemas=schemas,
    )


def _contact_parts(
    kinds: list[str],
    settings: str = 'Old',
) -> dict[str, DumpedSchema]:
    """Phone kinds next to a change of limits that cannot be decided."""
    return {
        'Limit': object_schema(settings=ref('schemas', settings)),
        'Old': {'type': 'object'},
        'New': object_schema(interval={'enum': ['daily']}),
        'Contact': {
            **object_schema(phone=ref('schemas', 'Phone')),
            'required': ['phone'],
        },
        'Phone': {
            **object_schema(kind={'enum': kinds}),
            'required': ['kind'],
        },
    }


def _annotations() -> dict[str, object]:
    return {
        'title': 'User',
        'description': 'A user',
        'deprecated': True,
        'default': {},
        'examples': [{}],
        'x-added-in': '2',
        'readOnly': True,
        'writeOnly': True,
    }


def _matching(pattern: str) -> DumpedSchema:
    return {'type': 'string', 'pattern': pattern}


def _receiving_nested(schema: DumpedSchema) -> DumpedSchema:
    names = [f'Level{level}' for level in range(_VERY_DEEP)]
    levels = {
        name: {'type': 'array', 'items': ref('schemas', target)}
        for target, name in itertools.pairwise(names)
    }
    return receiving(ref('schemas', names[-1]), Level0=schema, **levels)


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
    change: Callable[[str, str], Change]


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
    message: str,
    side: _Side,
) -> None:
    sides = (wide, narrow) if side is _REQUEST else (narrow, wide)
    old, new = (
        side.document(described.schema, **described.components)
        for described in sides
    )
    absolute = (
        location if location.startswith('#') else side.location + location
    )
    assert find_breaking_changes(old, new) == [side.change(absolute, message)]
    assert not find_breaking_changes(new, old)


@pytest.mark.parametrize('side', _SIDES)
@pytest.mark.parametrize(
    ('wide', 'narrow', 'location', 'accepted', 'returned'),
    [
        pytest.param(
            described(object_schema(name=STRING)),
            described(object_schema(name=SHORT_STRING)),
            '/properties/name',
            _LONG_REJECTED,
            _LONG_RETURNED,
            id='property-schema-narrowed',
        ),
        pytest.param(
            described(ARRAY),
            described({'type': 'array', 'items': SHORT_STRING}),
            '/items',
            _LONG_REJECTED,
            _LONG_RETURNED,
            id='array-items-schema-narrowed',
        ),
        pytest.param(
            described({'type': 'object', 'additionalProperties': STRING}),
            described({
                'type': 'object',
                'additionalProperties': SHORT_STRING,
            }),
            '/additionalProperties',
            _LONG_REJECTED,
            _LONG_RETURNED,
            id='additional-properties-schema-narrowed',
        ),
        pytest.param(
            described({'anyOf': [STRING, INTEGER, NOTHING]}),
            described({
                'anyOf': [STRING, {**INTEGER, 'minimum': 0}, NOTHING],
            }),
            '/anyOf/1',
            'integers below 0 are no longer accepted',
            'integers below 0 may now be returned',
            id='one-of-several-alternatives-narrowed',
        ),
        pytest.param(
            described({'oneOf': [STRING, INTEGER]}),
            described({'oneOf': [STRING, {**INTEGER, 'minimum': 0}]}),
            '/oneOf/1',
            'integers below 0 are no longer accepted',
            'integers below 0 may now be returned',
            id='exclusive-alternative-narrowed',
        ),
        pytest.param(
            described(
                {'oneOf': [ref('schemas', 'Name'), ref('schemas', 'Age')]},
                Name=STRING,
                Age=INTEGER,
            ),
            described(
                {'oneOf': [ref('schemas', 'Name'), ref('schemas', 'Age')]},
                Name=STRING,
                Age={**INTEGER, 'minimum': 0},
            ),
            '#/components/schemas/Age',
            'integers below 0 are no longer accepted',
            'integers below 0 may now be returned',
            id='referenced-exclusive-alternative-narrowed',
        ),
        pytest.param(
            described({
                'type': 'array',
                'prefixItems': [STRING],
                'items': {},
            }),
            described(ARRAY),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='first-item-schema-moved-to-items',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING),
                'additionalProperties': {},
            }),
            described({'type': 'object', 'additionalProperties': STRING}),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-schema-moved-to-additional-properties',
        ),
        pytest.param(
            described({'type': 'object', 'additionalProperties': True}),
            described({'type': 'object', 'additionalProperties': STRING}),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='additional-properties-flag-replaced-with-schema',
        ),
        pytest.param(
            described(
                object_schema(
                    name={'anyOf': [SHORT_STRING, STRING]},
                    age=INTEGER,
                ),
            ),
            described(
                object_schema(
                    name={'anyOf': [{**STRING, 'maxLength': 3}, STRING]},
                    age={**INTEGER, 'minimum': 0},
                ),
            ),
            '/properties/age',
            'integers below 0 are no longer accepted',
            'integers below 0 may now be returned',
            id='property-narrowed-next-to-alternative-narrowed-within-wider',
        ),
        pytest.param(
            described({'type': ['string', 'null']}),
            described(STRING),
            '',
            'null is no longer accepted',
            'null may now be returned',
            id='type-removed',
        ),
        pytest.param(
            described(ref('schemas', 'Tags'), Tags=ARRAY),
            described({**ref('schemas', 'Tags'), 'minItems': 1}, Tags=ARRAY),
            '',
            'value [] is no longer accepted',
            'value [] may now be returned',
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
            'arrays with more than 1 item are no longer accepted',
            'arrays with more than 1 item may now be returned',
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
            'value [] is no longer accepted',
            'value [] may now be returned',
            id='optional-reference-target-narrowed',
        ),
        pytest.param(
            described(
                object_schema(
                    owner=ref('schemas', 'User'),
                    members={'type': 'array', 'items': ref('schemas', 'User')},
                ),
                User=object_schema(age=INTEGER),
            ),
            described(
                object_schema(
                    owner=ref('schemas', 'User'),
                    members={'type': 'array', 'items': ref('schemas', 'User')},
                ),
                User=object_schema(age={**INTEGER, 'minimum': 0}),
            ),
            f'{_USER_LOCATION}/properties/age',
            'integers below 0 are no longer accepted',
            'integers below 0 may now be returned',
            id='component-changed-behind-property-and-array',
        ),
        pytest.param(
            described({'type': ['string', 'integer', 'boolean', 'null']}),
            described(STRING),
            '',
            'integers, booleans and null are no longer accepted',
            'integers, booleans and null may now be returned',
            id='several-types-removed',
        ),
        pytest.param(
            described({'enum': ['a', 'b', 'c']}),
            described({'enum': ['a', 'b']}),
            '',
            'value "c" is no longer accepted',
            'value "c" may now be returned',
            id='enum-value-removed',
        ),
        pytest.param(
            described({'enum': ['a', 'b', 'c']}),
            described({'enum': ['a']}),
            '',
            'values "b" and "c" are no longer accepted',
            'values "b" and "c" may now be returned',
            id='several-enum-values-removed',
        ),
        pytest.param(
            described(STRING),
            described({**STRING, 'minLength': 2}),
            '',
            'strings shorter than 2 characters are no longer accepted',
            'strings shorter than 2 characters may now be returned',
            id='min-length-added',
        ),
        pytest.param(
            described(STRING),
            described({**STRING, 'maxLength': 1}),
            '',
            'strings longer than 1 character are no longer accepted',
            'strings longer than 1 character may now be returned',
            id='max-length-of-one-added',
        ),
        pytest.param(
            described(STRING),
            described({
                'anyOf': [
                    {**STRING, 'maxLength': 1},
                    {**STRING, 'minLength': 6},
                ],
            }),
            '',
            'strings with 2 to 5 characters are no longer accepted',
            'strings with 2 to 5 characters may now be returned',
            id='length-range-excluded',
        ),
        pytest.param(
            described(INTEGER),
            described({**INTEGER, 'maximum': 9}),
            '',
            'integers above 9 are no longer accepted',
            'integers above 9 may now be returned',
            id='maximum-added',
        ),
        pytest.param(
            described({**INTEGER, 'minimum': 0}),
            described({**INTEGER, 'minimum': 3}),
            '',
            'integers below 3 are no longer accepted',
            'integers below 3 may now be returned',
            id='minimum-raised',
        ),
        pytest.param(
            described(INTEGER),
            described({
                'anyOf': [
                    {**INTEGER, 'maximum': -1},
                    {**INTEGER, 'minimum': 3},
                ],
            }),
            '',
            'integers from 0 to 2 are no longer accepted',
            'integers from 0 to 2 may now be returned',
            id='integer-range-excluded',
        ),
        pytest.param(
            described(ARRAY),
            described({**ARRAY, 'maxItems': 1}),
            '',
            'arrays with more than 1 item are no longer accepted',
            'arrays with more than 1 item may now be returned',
            id='max-items-added',
        ),
        pytest.param(
            described(ARRAY),
            described({**ARRAY, 'minItems': 2}),
            '',
            'arrays with fewer than 2 items are no longer accepted',
            'arrays with fewer than 2 items may now be returned',
            id='min-items-raised',
        ),
        pytest.param(
            described({'anyOf': [{**STRING, 'maxLength': 10}, INTEGER]}),
            described(INTEGER),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='bounded-type-removed',
        ),
        pytest.param(
            described(INTEGER),
            described({**INTEGER, 'multipleOf': 2}),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='multiple-of-added',
        ),
        pytest.param(
            described({'type': 'number'}),
            described(INTEGER),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='number-became-integer',
        ),
        pytest.param(
            described({
                'enum': [
                    'a',
                    'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
                ],
            }),
            described({'enum': ['a']}),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='long-enum-value-removed',
        ),
        pytest.param(
            described({'enum': ['a', *_LEGAL_ENTITY_TYPES]}),
            described({'enum': ['a']}),
            '',
            'values "soleProprietorship", "trust", "ultimateParentCompany" '
            'and 1 more are no longer accepted',
            'values "soleProprietorship", "trust", "ultimateParentCompany" '
            'and 1 more may now be returned',
            id='many-enum-values-removed',
        ),
        pytest.param(
            described(object_schema(name=STRING, age=INTEGER)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name'],
            }),
            '',
            'property "name" became required',
            'property "name" may now be missing',
            id='property-became-required',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name'],
            }),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name', 'age'],
            }),
            '',
            'property "age" became required',
            'property "age" may now be missing',
            id='another-property-became-required',
        ),
        pytest.param(
            described(object_schema(name=STRING, age=INTEGER)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name', 'age'],
            }),
            '',
            'properties "name" and "age" became required',
            'properties "name" and "age" may now be missing',
            id='several-properties-became-required',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING, age=INTEGER),
                'patternProperties': {'^x-': STRING},
            }),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'patternProperties': {'^x-': STRING},
                'additionalProperties': False,
            }),
            '',
            'additional properties are no longer accepted',
            'additional properties may now be returned',
            id='undeclared-properties-forbidden',
        ),
        pytest.param(
            described(object_schema(name=STRING, age=INTEGER)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name'],
                'additionalProperties': False,
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-became-required-and-undeclared-forbidden',
        ),
        pytest.param(
            described(object_schema(name=STRING, age=INTEGER)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'maxProperties': 1,
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='max-properties-added',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING, age=INTEGER),
                'additionalProperties': False,
            }),
            described({
                **object_schema(name=STRING),
                'additionalProperties': False,
            }),
            '',
            'property "age" is no longer accepted',
            'property "age" may now be returned',
            id='property-removed-where-undeclared-forbidden',
        ),
        pytest.param(
            described(object_schema(name=STRING)),
            described({
                **object_schema(name=SHORT_STRING),
                'additionalProperties': False,
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-narrowed-and-undeclared-forbidden',
        ),
        pytest.param(
            described({'type': 'object', 'patternProperties': {'^x-': STRING}}),
            described({
                'type': 'object',
                'patternProperties': {'^x-': SHORT_STRING},
                'additionalProperties': False,
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='pattern-property-narrowed-and-undeclared-forbidden',
        ),
        pytest.param(
            described(object_schema(name=STRING)),
            described(object_schema(name=SHORT_STRING, age=INTEGER)),
            '/properties/name',
            _LONG_REJECTED,
            _LONG_RETURNED,
            id='property-narrowed-next-to-added-property',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING, age=INTEGER, tag=STRING),
                'additionalProperties': False,
            }),
            described({
                **object_schema(name=STRING),
                'additionalProperties': False,
            }),
            '',
            'properties "age" and "tag" are no longer accepted',
            'properties "age" and "tag" may now be returned',
            id='several-properties-removed-where-undeclared-forbidden',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING, age=INTEGER),
                'additionalProperties': False,
            }),
            described({
                **object_schema(name=SHORT_STRING),
                'additionalProperties': False,
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-removed-and-another-narrowed',
        ),
        pytest.param(
            described(object_schema(name=STRING)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'dependentRequired': {'age': ['name']},
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-added-and-made-dependent',
        ),
        pytest.param(
            described(object_schema(name=STRING)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['age'],
            }),
            '',
            'required property "age" added',
            'required property "age" removed',
            id='required-property-added',
        ),
        pytest.param(
            described(object_schema(name=STRING)),
            described({
                **object_schema(name=STRING, age=INTEGER, tag=STRING),
                'required': ['age', 'tag'],
            }),
            '',
            'required properties "age" and "tag" added',
            'required properties "age" and "tag" removed',
            id='several-required-properties-added',
        ),
        pytest.param(
            described(object_schema(name=STRING)),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name', 'age'],
            }),
            '',
            'property "name" became required, required property "age" added',
            'property "name" may now be missing, '
            'required property "age" removed',
            id='property-became-required-and-required-one-added',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING),
                'additionalProperties': STRING,
            }),
            described({
                **object_schema(name=STRING, age=SHORT_STRING),
                'additionalProperties': STRING,
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-added-against-additional-properties-schema',
        ),
        pytest.param(
            described({
                **object_schema(name=STRING),
                'patternProperties': {'^a': STRING},
            }),
            described({
                **object_schema(name=STRING, age=INTEGER),
                'patternProperties': {'^a': STRING},
            }),
            '',
            FEWER_VALUES,
            MORE_VALUES,
            id='property-added-against-pattern-properties-schema',
        ),
        pytest.param(
            described(
                {
                    **object_schema(name=STRING, tag=ref('schemas', 'Tag')),
                    'additionalProperties': False,
                },
                Tag=SHORT_STRING,
            ),
            described(
                {**object_schema(name=STRING), 'additionalProperties': False},
                Tag=SHORT_STRING,
            ),
            '',
            'property "tag" is no longer accepted',
            'property "tag" may now be returned',
            id='referencing-property-removed-where-undeclared-forbidden',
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
                _LONG_REJECTED,
                _LONG_RETURNED,
                id=f'reference-target-narrowed-next-to-{keyword}',
            )
            for keyword, annotation in _annotations().items()
        ],
    ],
)
def test_narrowed_schema(
    *,
    wide: Described,
    narrow: Described,
    location: str,
    accepted: str,
    returned: str,
    side: _Side,
) -> None:
    """Ensures that requests must not narrow and responses must not widen."""
    message = accepted if side is _REQUEST else returned
    _assert_narrowed(wide, narrow, location, message, side)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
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
        pytest.param(
            returning({'anyOf': [STRING, NOTHING]}),
            returning({
                'anyOf': [
                    STRING,
                    {
                        'type': 'object',
                        'properties': {'flag': False},
                        'required': ['flag'],
                    },
                ],
            }),
            id='response-alternative-replaced-with-impossible-object',
        ),
        pytest.param(
            receiving(object_schema(name=STRING)),
            receiving(object_schema(name=STRING, age=INTEGER)),
            id='optional-request-property-added',
        ),
        pytest.param(
            receiving({**object_schema(name=STRING), 'x-added-in': '1'}),
            receiving({
                **object_schema(name=STRING, age=INTEGER),
                'x-added-in': '1',
            }),
            id='optional-request-property-added-next-to-extension',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'User'),
                User=object_schema(name=STRING, score=INTEGER),
            ),
            receiving(
                ref('schemas', 'User'),
                User=object_schema(
                    name=STRING,
                    score={'$ref': f'{_USER_LOCATION}/properties/age'},
                    age=INTEGER,
                ),
            ),
            id='added-property-is-a-reference-target',
        ),
        pytest.param(
            returning(
                ref('schemas', 'User'),
                User=object_schema(name=STRING, score=INTEGER),
            ),
            returning(
                ref('schemas', 'User'),
                User=object_schema(
                    name=STRING,
                    score={'$ref': f'{_USER_LOCATION}/properties/age'},
                    age=INTEGER,
                ),
            ),
            id='added-response-property-is-a-reference-target',
        ),
        pytest.param(
            receiving(object_schema(name=STRING, age=INTEGER)),
            receiving(object_schema(name=STRING, tag=STRING)),
            id='optional-request-property-replaced-next-to-kept',
        ),
        pytest.param(
            returning(object_schema(name=STRING, age=INTEGER)),
            returning(object_schema(name=STRING, tag=STRING)),
            id='optional-response-property-replaced-next-to-kept',
        ),
        pytest.param(
            receiving({'type': 'object'}),
            receiving(object_schema(name=STRING)),
            id='optional-request-property-added-to-object-without-any',
        ),
        pytest.param(
            returning(object_schema(name=STRING, age=INTEGER)),
            returning(object_schema(name=STRING)),
            id='optional-response-property-removed',
        ),
        pytest.param(
            receiving(object_schema(name=STRING)),
            receiving(object_schema(name=STRING, age=INTEGER, tag=STRING)),
            id='several-optional-request-properties-added',
        ),
        pytest.param(
            receiving(object_schema(name=STRING), Tag=SHORT_STRING),
            receiving(
                object_schema(name=STRING, tag=ref('schemas', 'Tag')),
                Tag=SHORT_STRING,
            ),
            id='optional-request-property-added-with-reference',
        ),
        pytest.param(
            receiving(ref('schemas', 'User'), User=object_schema(name=STRING)),
            receiving(
                ref('schemas', 'User'),
                User=object_schema(name=STRING, age=INTEGER),
            ),
            id='optional-request-property-added-to-component',
        ),
        pytest.param(
            receiving(ref('schemas', 'User'), User=object_schema(name=STRING)),
            receiving(
                ref('schemas', 'Person'),
                Person=object_schema(name=STRING, age=INTEGER),
            ),
            id='optional-request-property-added-to-renamed-component',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PETS),
                Pet=_TAGGED_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Stray')),
                operation(body=_PETS),
                Pet=_TAGGED_PET,
                Stray=_PET,
            ),
            id='request-untouched-next-to-property-dropped-elsewhere',
        ),
        pytest.param(
            _with_pets(
                responding(ref('schemas', 'Stray')),
                responding(_PETS),
                Pet=_TAGGED_PET,
                Stray=_PET,
            ),
            _with_pets(
                responding(ref('schemas', 'Pet')),
                responding(_PETS),
                Pet=_TAGGED_PET,
                Stray=_PET,
            ),
            id='response-untouched-next-to-property-added-elsewhere',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PET_LIST),
                Pet=_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body={'anyOf': [_PET_LIST, NOTHING]}),
                Pet=_TAGGED_PET,
            ),
            id='optional-property-added-and-list-of-them-became-nullable',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PETS_BY_PATTERN),
                Pet=_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PETS_BY_PATTERN),
                Pet=_TAGGED_PET,
            ),
            id='optional-property-added-to-schema-used-under-pattern',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Pet'),
                Pet={'oneOf': [_PET, ref('schemas', 'Pet')]},
                Unused=object_schema(pet=ref('schemas', 'Pet')),
            ),
            receiving(
                ref('schemas', 'Pet'),
                Pet={'oneOf': [_TAGGED_PET, ref('schemas', 'Pet')]},
                Unused=object_schema(pet=ref('schemas', 'Pet')),
            ),
            id='optional-property-added-to-schema-an-unused-schema-holds',
        ),
        pytest.param(
            receiving(
                _with_base(object_schema(extra=STRING)),
                Base=object_schema(status=STRING),
            ),
            receiving(
                _with_base(object_schema(extra=STRING, more=INTEGER)),
                Base=object_schema(status=STRING, other=INTEGER),
            ),
            id='optional-properties-added-to-schemas-applied-together',
        ),
        pytest.param(
            returning({'anyOf': [_NAMED_USER, _LEGAL_USER, INTEGER]}),
            returning({'anyOf': [INTEGER, _NAMED_USER, _LEGAL_USER]}),
            id='alternatives-reordered',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PETS),
                Pet=_TAGGED_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Stray')),
                operation(body=_listed_or_named('Cat', NOTHING)),
                Cat=_TAGGED_PET,
                Stray=_PET,
            ),
            id='renamed-union-next-to-property-dropped-elsewhere',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Owner')),
                operation(body=_listed_or_named('Owner')),
                Owner=object_schema(pet=ref('schemas', 'Pet')),
                Pet=_TAGGED_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Walker')),
                operation(body=_listed_or_named('Keeper', NOTHING)),
                Walker=object_schema(pet=ref('schemas', 'Stray')),
                Keeper=object_schema(pet=ref('schemas', 'Pet')),
                Pet=_TAGGED_PET,
                Stray=_PET,
            ),
            id='renamed-union-of-holders-next-to-property-dropped-elsewhere',
        ),
        pytest.param(
            receiving(
                {
                    **_limited(contacts={'items': _CONTACT}),
                    'allOf': [object_schema(contacts=STRING)],
                },
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                {
                    **_limited(contacts={'items': _CONTACT}),
                    'allOf': [object_schema(contacts=STRING)],
                },
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            id='item-property-narrowed-where-arrays-are-rejected',
        ),
        pytest.param(
            receiving(
                {
                    **_limited(contact=_TYPELESS_CONTACT),
                    'allOf': [object_schema(contact=STRING)],
                },
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                {
                    **_limited(contact=_TYPELESS_CONTACT),
                    'allOf': [object_schema(contact=STRING)],
                },
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            id='property-narrowed-where-objects-are-rejected',
        ),
        pytest.param(
            _accepting_pet_and_node(
                pet=object_schema(name=STRING, score=INTEGER),
                node=_node(),
            ),
            _accepting_pet_and_node(
                pet=object_schema(
                    name=STRING,
                    score={'$ref': '#/components/schemas/Pet/properties/age'},
                    age=INTEGER,
                ),
                node={'anyOf': [_node()]},
            ),
            id='recursive-schema-wrapped-after-added-property-in-another-operation',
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
            id='optional-recursive-reference-target-became-only-alternative',
        ),
        pytest.param(
            receiving(
                {
                    **_limited(contact=_CONTACT),
                    'allOf': [object_schema(contact=_FAX_ONLY)],
                },
                **_contact_parts(['fax', 'Landline']),
            ),
            receiving(
                {
                    **_limited(contact=_CONTACT),
                    'allOf': [object_schema(contact=_FAX_ONLY)],
                },
                **_contact_parts(['fax'], 'New'),
            ),
            id='property-narrowed-within-rejected-values',
        ),
        pytest.param(
            receiving(
                {
                    **_limited(contacts={**ARRAY, 'items': _CONTACT}),
                    'allOf': [object_schema(contacts={'maxItems': 0})],
                },
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                {
                    **_limited(contacts={**ARRAY, 'items': _CONTACT}),
                    'allOf': [object_schema(contacts={'maxItems': 0})],
                },
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            id='item-property-narrowed-in-empty-array',
        ),
        pytest.param(
            receiving(_BY_ANCHOR, User=_ANCHORED_CHOICE),
            receiving(_BY_ANCHOR, User=_ANCHORED_CHOICE),
            id='schema-referenced-by-anchor-untouched',
        ),
        pytest.param(
            receiving(_BY_ANCHOR, User={**SHORT_STRING, '$anchor': 'user'}),
            receiving(_BY_ANCHOR, User={**STRING, '$anchor': 'user'}),
            id='schema-referenced-by-anchor-widened',
        ),
        pytest.param(
            receiving(_BY_ID, User={**SHORT_STRING, '$id': _USER_ID}),
            receiving(_BY_ID, User={**STRING, '$id': _USER_ID}),
            id='schema-referenced-by-id-widened',
        ),
        pytest.param(
            receiving({**object_schema(name=STRING), 'examples': [_LINK]}),
            receiving({**object_schema(name=STRING), 'examples': [_LINK]}),
            id='reference-like-example-untouched',
        ),
        pytest.param(
            receiving({**object_schema(name=STRING), 'default': _LINK}),
            receiving({**object_schema(name=STRING), 'default': _LINK}),
            id='reference-like-default-untouched',
        ),
        pytest.param(
            receiving({'enum': [_LINK, 1]}),
            receiving({'enum': [_LINK, 1]}),
            id='reference-like-enum-value-untouched',
        ),
        pytest.param(
            receiving(ref('schemas', 'Loop'), Loop=ref('schemas', 'Loop')),
            receiving(ref('schemas', 'Loop'), Loop=ref('schemas', 'Loop')),
            id='reference-to-itself-untouched',
        ),
        pytest.param(
            spec(
                {'/users': {'post': operation(parameters=[_LOOP_PARAMETER])}},
                parameters={'Loop': _LOOP_PARAMETER},
            ),
            spec(
                {'/users': {'post': operation(parameters=[_LOOP_PARAMETER])}},
                parameters={'Loop': _LOOP_PARAMETER},
            ),
            id='parameter-reference-to-itself-untouched',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Limits'),
                Limits={
                    'oneOf': [
                        NOTHING,
                        object_schema(size=_LIMITED_SIZE, tag={}),
                    ],
                },
            ),
            receiving(
                ref('schemas', 'Tagged'),
                Limits={'oneOf': [{'properties': {'size': _LIMITED_SIZE}}]},
                Tagged={
                    'anyOf': [
                        {**object_schema(tag={}), 'required': ['id']},
                        {'oneOf': [ref('schemas', 'Limits')]},
                    ],
                },
            ),
            id='property-limit-kept-under-nested-alternatives',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_LIMITED_PET),
                Pet=_TAGGED_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Stray')),
                operation(body=_LIMITED_PET),
                Pet=_TAGGED_PET,
                Stray=_PET,
            ),
            id='limited-reference-untouched-next-to-property-dropped-elsewhere',
        ),
        pytest.param(
            receiving(
                object_schema(
                    owner=ref('schemas', 'User'),
                    members={'type': 'array', 'items': ref('schemas', 'User')},
                ),
                User=object_schema(name=STRING),
            ),
            receiving(
                object_schema(
                    owner=ref('schemas', 'User'),
                    members={'type': 'array', 'items': ref('schemas', 'User')},
                ),
                User=object_schema(name=STRING, age=INTEGER),
            ),
            id='optional-request-property-added-behind-property-and-array',
        ),
        pytest.param(
            receiving({'anyOf': [object_schema(name=STRING), NOTHING]}),
            receiving({
                'anyOf': [object_schema(name=STRING, age=INTEGER), NOTHING],
            }),
            id='optional-request-property-added-to-alternative',
        ),
        pytest.param(
            receiving({'oneOf': [object_schema(name=STRING), INTEGER]}),
            receiving({
                'oneOf': [object_schema(name=STRING, age=INTEGER), INTEGER],
            }),
            id='optional-request-property-added-to-exclusive-alternative',
        ),
        pytest.param(
            receiving(
                _either('anyOf', 'User', 'Pet'),
                User=object_schema(name=STRING),
                Pet=object_schema(tag=INTEGER),
            ),
            receiving(
                _either('anyOf', 'User', 'Pet'),
                User=object_schema(name=STRING, age=INTEGER),
                Pet=object_schema(tag=INTEGER, age=INTEGER),
            ),
            id='optional-request-property-added-to-several-alternatives',
        ),
        pytest.param(
            api(
                {
                    'requestBody': media(ref('schemas', 'User')),
                    'responses': {'200': media(ref('schemas', 'User'))},
                },
                schemas={'User': object_schema(name=STRING)},
            ),
            api(
                {
                    'requestBody': media(ref('schemas', 'User')),
                    'responses': {'200': media(ref('schemas', 'User'))},
                },
                schemas={'User': object_schema(name=STRING, age=INTEGER)},
            ),
            id='optional-property-added-to-request-and-response',
        ),
        pytest.param(
            receiving({'type': 'object', 'additionalProperties': {}}),
            receiving({
                **object_schema(name=STRING),
                'additionalProperties': {},
            }),
            id='optional-property-added-where-any-schema-allows-undeclared',
        ),
        pytest.param(
            receiving(ref('schemas', 'Node'), Node=_node()),
            receiving(
                ref('schemas', 'Node'),
                Node=object_schema(next=ref('schemas', 'Node'), age=INTEGER),
            ),
            id='optional-request-property-added-to-recursive-schema',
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
            id='recursive-response-schema-narrowed',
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
            [narrowed(BODY_LOCATION, 'strings are no longer accepted')],
            id='request-schema-narrowed',
        ),
        pytest.param(
            receiving({**STRING, 'maxLength': 10}),
            receiving(INTEGER),
            [narrowed(BODY_LOCATION, 'strings are no longer accepted')],
            id='bounded-request-schema-replaced',
        ),
        pytest.param(
            receiving(object_schema(name=STRING, age=INTEGER)),
            receiving(
                object_schema(name=SHORT_STRING, age={**INTEGER, 'minimum': 0}),
            ),
            [
                narrowed(f'{BODY_LOCATION}/properties/name', _LONG_REJECTED),
                narrowed(
                    f'{BODY_LOCATION}/properties/age',
                    'integers below 0 are no longer accepted',
                ),
            ],
            id='several-properties-narrowed',
        ),
        pytest.param(
            returning(
                object_schema(name=SHORT_STRING, age={**INTEGER, 'minimum': 0}),
            ),
            returning(object_schema(name=STRING, age=INTEGER)),
            [
                widened(f'{RESPONSE_LOCATION}/properties/name', _LONG_RETURNED),
                widened(
                    f'{RESPONSE_LOCATION}/properties/age',
                    'integers below 0 may now be returned',
                ),
            ],
            id='several-response-properties-widened',
        ),
        pytest.param(
            receiving(
                object_schema(
                    user=object_schema(name=STRING),
                    tags={'type': 'array', 'items': INTEGER},
                ),
            ),
            receiving(
                object_schema(
                    user=object_schema(name=SHORT_STRING),
                    tags={'type': 'array', 'items': {**INTEGER, 'minimum': 0}},
                ),
            ),
            [
                narrowed(
                    f'{BODY_LOCATION}/properties/user/properties/name',
                    _LONG_REJECTED,
                ),
                narrowed(
                    f'{BODY_LOCATION}/properties/tags/items',
                    'integers below 0 are no longer accepted',
                ),
            ],
            id='schemas-narrowed-in-several-nested-schemas',
        ),
        pytest.param(
            receiving(
                object_schema(
                    owner=ref('schemas', 'User'),
                    author=ref('schemas', 'User'),
                    title=STRING,
                ),
                User=object_schema(name=STRING),
            ),
            receiving(
                object_schema(
                    owner=ref('schemas', 'User'),
                    author=ref('schemas', 'User'),
                    title=SHORT_STRING,
                ),
                User=object_schema(name=SHORT_STRING),
            ),
            [
                narrowed(f'{_USER_LOCATION}/properties/name', _LONG_REJECTED),
                narrowed(f'{BODY_LOCATION}/properties/title', _LONG_REJECTED),
            ],
            id='property-narrowed-next-to-component-used-twice',
        ),
        pytest.param(
            receiving(object_schema(name=STRING, code=_matching('^[a-z]+$'))),
            receiving(
                object_schema(name=SHORT_STRING, code=_matching('^[a-c]+$')),
            ),
            [
                narrowed(f'{BODY_LOCATION}/properties/name', _LONG_REJECTED),
                unproven(f'{BODY_LOCATION}/properties/code'),
            ],
            id='property-narrowed-next-to-unproven-change',
        ),
        pytest.param(
            receiving(
                object_schema(
                    name=_matching('^[a-z]+$'),
                    code=_matching('^[a-z]+$'),
                ),
            ),
            receiving(
                object_schema(
                    name=_matching('^[a-c]+$'),
                    code=_matching('^[a-c]+$'),
                ),
            ),
            [unproven(BODY_LOCATION)],
            id='several-unproven-changes',
        ),
        pytest.param(
            returning(
                {'anyOf': [STRING, NOTHING]},
                Node=_node(),
                Tree=_node(),
            ),
            returning(
                {
                    'anyOf': [
                        {'anyOf': [ref('schemas', 'Tree'), NOTHING]},
                        NOTHING,
                    ],
                },
                Node=_node(),
                Tree=_node(),
            ),
            [widened(f'{RESPONSE_LOCATION}/anyOf/0')],
            id='alternative-replaced-with-optional-recursive-schema',
        ),
        pytest.param(
            receiving(object_schema(name=STRING, age=INTEGER)),
            receiving({
                **object_schema(name=STRING, age={'type': ['integer', 'null']}),
                'required': ['name'],
            }),
            [narrowed(BODY_LOCATION, 'property "name" became required')],
            id='property-became-required-and-another-widened',
        ),
        pytest.param(
            receiving(ref('schemas', 'User'), User=_USER_WITH_AGE),
            receiving(
                {**_USER_WITH_AGE, 'required': ['name', 'age']},
                User=_USER_WITH_AGE,
            ),
            [narrowed(BODY_LOCATION, 'property "age" became required')],
            id='referenced-schema-replaced-with-stricter-inline-one',
        ),
        pytest.param(
            receiving(_BY_ANCHOR, User={**STRING, '$anchor': 'user'}),
            receiving(_BY_ANCHOR, User={**SHORT_STRING, '$anchor': 'user'}),
            [narrowed('#/components/schemas/User', _LONG_STRINGS_LOST)],
            id='schema-referenced-by-anchor-narrowed',
        ),
        pytest.param(
            receiving(_BY_ID, User={**STRING, '$id': _USER_ID}),
            receiving(_BY_ID, User={**SHORT_STRING, '$id': _USER_ID}),
            [narrowed('#/components/schemas/User', _LONG_STRINGS_LOST)],
            id='schema-referenced-by-id-narrowed',
        ),
        pytest.param(
            receiving(
                {'$ref': f'{_USER_ID}#/properties/name'},
                User={**object_schema(name=STRING), '$id': _USER_ID},
            ),
            receiving(
                {'$ref': f'{_USER_ID}#/properties/name'},
                User={**object_schema(name=SHORT_STRING), '$id': _USER_ID},
            ),
            [
                narrowed(
                    '#/components/schemas/User/properties/name',
                    _LONG_STRINGS_LOST,
                ),
            ],
            id='schema-referenced-by-id-and-pointer-narrowed',
        ),
        pytest.param(
            receiving(_BY_ID, User=_with_alias(STRING)),
            receiving(_BY_ID, User=_with_alias(SHORT_STRING)),
            [
                narrowed(
                    '#/components/schemas/User/properties/name',
                    _LONG_STRINGS_LOST,
                ),
            ],
            id='schema-referenced-from-inside-its-id-narrowed',
        ),
        pytest.param(
            receiving(
                _BY_ANCHOR,
                User={'$anchor': 'user', 'enum': [_BY_ANCHOR]},
            ),
            receiving(
                _BY_ANCHOR,
                User={'$anchor': 'user', 'enum': [ref('schemas', 'User')]},
            ),
            [
                narrowed(
                    '#/components/schemas/User',
                    'value {"$ref": "#user"} is no longer accepted',
                ),
            ],
            id='reference-like-enum-value-changed-next-to-anchor',
        ),
        pytest.param(
            returning(
                ref('schemas', 'User'),
                User={**_USER_WITH_AGE, 'required': ['name', 'age']},
            ),
            returning(
                _USER_WITH_AGE,
                User={**_USER_WITH_AGE, 'required': ['name', 'age']},
            ),
            [widened(RESPONSE_LOCATION, 'property "age" may now be missing')],
            id='referenced-response-schema-replaced-with-looser-inline-one',
        ),
        pytest.param(
            spec(
                {
                    '/users/{user_id}': {
                        'post': operation(
                            body=ref('schemas', 'User'),
                        ),
                    },
                },
                schemas={'User': {'type': 'object'}},
            ),
            spec(
                {
                    '/users/{user_id}': {
                        'post': operation(
                            body=ref('schemas', 'User'),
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
                    message='required property "name" added',
                    operations=('POST /users/{user_id}',),
                ),
            ],
            id='referenced-schema-narrowed',
        ),
        pytest.param(
            receiving({'type': 'string', 'pattern': '^a+$'}),
            receiving({'type': 'string', 'pattern': '^(a|b)+$'}),
            [unproven(BODY_LOCATION)],
            id='schema-change-not-proven',
        ),
        pytest.param(
            receiving(UNCOMPARABLE),
            receiving({'type': 'string', 'pattern': r'ab\Z'}),
            [unproven(BODY_LOCATION)],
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
                    'null may now be returned',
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
                    **media_types({'*/*': INTEGER}),
                },
            }),
            [
                narrowed(
                    '#/paths/~1users/post/requestBody/content/*~1*/schema',
                    'strings are no longer accepted',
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
                    'strings are no longer accepted',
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
                widened(
                    '#/components/mediaTypes/Text/schema',
                    'integers may now be returned',
                ),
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
                    message='required property "name" added',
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
                widened(
                    f'{_USER_LOCATION}/properties/tags',
                    'value [] may now be returned',
                ),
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
                narrowed(
                    f'{_USER_LOCATION}/properties/name',
                    _LONG_REJECTED,
                ),
                widened(
                    f'{_USER_LOCATION}/properties/tags',
                    'value [] may now be returned',
                ),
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
                    narrowed(
                        f'{BODY_LOCATION}/properties/name',
                        _LONG_REJECTED,
                    ),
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
                {
                    **object_schema(name=INTEGER, node=ref('schemas', 'Node')),
                    'allOf': [{'$dynamicRef': '#/components/schemas/Limit'}],
                },
                Node=_node(),
                Limit={'maxProperties': 5},
            ),
            receiving(
                {
                    **object_schema(name=STRING, node=ref('schemas', 'Node')),
                    'allOf': [{'$dynamicRef': '#/components/schemas/Limit'}],
                },
                Node=_node(),
                Limit={'maxProperties': 1},
            ),
            [narrowed(BODY_LOCATION)],
            id='property-and-dynamic-reference-target-changed',
        ),
        pytest.param(
            _receiving_nested(STRING),
            _receiving_nested(SHORT_STRING),
            [unproven('#/components/schemas/Level35')],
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
                narrowed(
                    f'{BODY_LOCATION}/properties/name',
                    _LONG_REJECTED,
                ),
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
                narrowed(
                    f'{BODY_LOCATION}/properties/name',
                    _LONG_REJECTED,
                ),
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
                narrowed(
                    f'{BODY_LOCATION}/properties/name',
                    _LONG_REJECTED,
                ),
            ],
            id='property-narrowed-next-to-dependency-named-as-keyword',
        ),
        pytest.param(
            receiving(
                {
                    **object_schema(name=STRING, const=ref('schemas', 'Tag')),
                    'not': False,
                },
                Tag=STRING,
            ),
            receiving(
                {**object_schema(name=SHORT_STRING), 'not': False},
                Tag=STRING,
            ),
            [
                narrowed(
                    f'{BODY_LOCATION}/properties/name',
                    _LONG_REJECTED,
                ),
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
            [unproven('#/components/schemas/Name')],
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
            [unproven(RESPONSE_LOCATION, direction='response')],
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
                narrowed(
                    f'{BODY_LOCATION}/properties/flag',
                    'value 1 is no longer accepted',
                ),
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
            receiving({'anyOf': [STRING, NOTHING], 'x-added-in': '1'}),
            receiving({'anyOf': [SHORT_STRING, NOTHING], 'x-added-in': '1'}),
            [narrowed(f'{BODY_LOCATION}/anyOf/0', _LONG_REJECTED)],
            id='alternative-narrowed-next-to-extension',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Wrapper'),
                Wrapper=object_schema(event=ref('schemas', 'Event')),
                Event=object_schema(reason=STRING),
            ),
            receiving(
                ref('schemas', 'Event'),
                Wrapper=object_schema(event=ref('schemas', 'Event')),
                Event=object_schema(reason=STRING),
            ),
            [narrowed(BODY_LOCATION, 'schema "Wrapper" replaced with "Event"')],
            id='request-reference-replaced',
        ),
        pytest.param(
            returning(
                ref('schemas', 'Wrapper'),
                Wrapper=object_schema(event=ref('schemas', 'Event')),
                Event=object_schema(reason=STRING),
            ),
            returning(
                ref('schemas', 'Event'),
                Wrapper=object_schema(event=ref('schemas', 'Event')),
                Event=object_schema(reason=STRING),
            ),
            [
                widened(
                    RESPONSE_LOCATION,
                    'schema "Wrapper" replaced with "Event"',
                ),
            ],
            id='response-reference-replaced',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Code'),
                Code=_matching('^[a-z]+$'),
                Short=_matching('^[a-c]+$'),
            ),
            receiving(
                ref('schemas', 'Short'),
                Code=_matching('^[a-z]+$'),
                Short=_matching('^[a-c]+$'),
            ),
            [
                change(
                    BODY_LOCATION,
                    'schema "Code" replaced with "Short", '
                    'compatibility unknown',
                    level='unknown',
                ),
            ],
            id='reference-replaced-with-unproven-change',
        ),
        pytest.param(
            receiving(ref('schemas', 'Name'), Name=STRING, Age=INTEGER),
            receiving(ref('schemas', 'Age'), Name=STRING, Age=INTEGER),
            [narrowed(BODY_LOCATION, 'strings are no longer accepted')],
            id='reference-replaced-with-another-type',
        ),
        pytest.param(
            receiving(ref('schemas', 'User'), User=object_schema(name=STRING)),
            receiving(
                {**ref('schemas', 'User'), 'maxProperties': 1},
                User=object_schema(name=STRING),
            ),
            [narrowed(BODY_LOCATION)],
            id='properties-limited-next-to-reference',
        ),
        pytest.param(
            receiving(
                object_schema(name=STRING),
                Event=object_schema(reason=STRING),
            ),
            receiving(
                ref('schemas', 'Event'),
                Event=object_schema(reason=STRING),
            ),
            [narrowed(BODY_LOCATION)],
            id='schema-replaced-with-reference',
        ),
        pytest.param(
            receiving(
                {'$ref': '#/components/schemas/Old~1Event'},
                **_EVENTS,
            ),
            receiving(
                ref('schemas', 'Event'),
                **_EVENTS,
            ),
            [
                narrowed(
                    BODY_LOCATION,
                    'schema "Old/Event" replaced with "Event"',
                ),
            ],
            id='reference-with-escaped-name-replaced',
        ),
        pytest.param(
            returning({'oneOf': [INTEGER, {'type': 'number'}]}),
            returning({
                'oneOf': [{**INTEGER, 'minimum': 0}, {'type': 'number'}],
            }),
            [widened(RESPONSE_LOCATION)],
            id='alternative-narrowed-within-overlapping-one',
        ),
        pytest.param(
            receiving({'oneOf': [STRING, INTEGER], 'maxLength': 5}),
            receiving({
                'oneOf': [STRING, {**INTEGER, 'minimum': 0}],
                'maxLength': 5,
            }),
            [narrowed(BODY_LOCATION)],
            id='exclusive-alternative-narrowed-next-to-keyword',
        ),
        pytest.param(
            receiving({'oneOf': [UNCOMPARABLE, INTEGER]}),
            receiving({'oneOf': [UNCOMPARABLE, {**INTEGER, 'minimum': 0}]}),
            [unproven(BODY_LOCATION)],
            id='alternative-narrowed-next-to-uncomparable-one',
        ),
        pytest.param(
            receiving({
                'oneOf': [
                    _matching('^[a-c]+$'),
                    _matching('^[x-z]+$'),
                    INTEGER,
                ],
            }),
            receiving({
                'oneOf': [
                    _matching('^[a-c]+$'),
                    _matching('^[x-z]+$'),
                    {**INTEGER, 'minimum': 0},
                ],
            }),
            [narrowed(BODY_LOCATION)],
            id='alternative-narrowed-next-to-possibly-overlapping-ones',
        ),
        pytest.param(
            receiving({'oneOf': [STRING, INTEGER]}),
            receiving({'oneOf': [STRING, {'type': ['integer', 'string']}]}),
            [narrowed(BODY_LOCATION, 'strings are no longer accepted')],
            id='exclusive-alternative-became-overlapping',
        ),
        pytest.param(
            returning({'oneOf': [STRING, {'type': ['integer', 'string']}]}),
            returning({'oneOf': [STRING, INTEGER]}),
            [widened(RESPONSE_LOCATION, 'strings may now be returned')],
            id='overlapping-alternative-became-exclusive',
        ),
        pytest.param(
            receiving(
                _either('anyOf', 'Name', 'Age'),
                Name=STRING,
                Age=INTEGER,
            ),
            receiving(
                _either('anyOf', 'Name', 'Age'),
                Name=SHORT_STRING,
                Age={**INTEGER, 'minimum': 0},
            ),
            [
                narrowed('#/components/schemas/Name', _LONG_REJECTED),
                narrowed(
                    '#/components/schemas/Age',
                    'integers below 0 are no longer accepted',
                ),
            ],
            id='several-referenced-alternatives-narrowed-under-anyOf',
        ),
        pytest.param(
            receiving(
                _either('oneOf', 'Name', 'Age'),
                Name=STRING,
                Age=INTEGER,
            ),
            receiving(
                _either('oneOf', 'Name', 'Age'),
                Name=SHORT_STRING,
                Age={**INTEGER, 'minimum': 0},
            ),
            [
                narrowed('#/components/schemas/Name', _LONG_REJECTED),
                narrowed(
                    '#/components/schemas/Age',
                    'integers below 0 are no longer accepted',
                ),
            ],
            id='several-referenced-alternatives-narrowed-under-oneOf',
        ),
        pytest.param(
            returning(
                _either('oneOf', 'Iban', 'Local'),
                Iban=_tagged('iban'),
                Local=_tagged('local'),
            ),
            returning(
                _either('oneOf', 'Iban', 'Local'),
                Iban=_tagged('iban', form=STRING),
                Local=_tagged('local', form=STRING),
            ),
            [
                widened(
                    '#/components/schemas/Iban',
                    'property "form" may now be returned',
                ),
                widened(
                    '#/components/schemas/Local',
                    'property "form" may now be returned',
                ),
            ],
            id='property-added-to-several-closed-exclusive-alternatives',
        ),
        pytest.param(
            receiving(
                {'oneOf': [ref('schemas', 'Whole'), ref('schemas', 'Any')]},
                Whole=INTEGER,
                Any={'type': 'number'},
            ),
            receiving(
                {'oneOf': [ref('schemas', 'Whole'), ref('schemas', 'Any')]},
                Whole={**INTEGER, 'maximum': 9},
                Any={'type': 'number', 'maximum': 5},
            ),
            [unproven(BODY_LOCATION)],
            id='several-overlapping-alternatives-narrowed',
        ),
        pytest.param(
            receiving({**object_schema(name=STRING), 'required': ['name']}),
            receiving(object_schema(tag=STRING)),
            [narrowed(BODY_LOCATION)],
            id='required-request-property-replaced-with-optional-one',
        ),
        pytest.param(
            returning(object_schema(tag=STRING)),
            returning({**object_schema(name=STRING), 'required': ['name']}),
            [widened(RESPONSE_LOCATION)],
            id='optional-response-property-replaced-with-required-one',
        ),
        pytest.param(
            returning(
                {
                    **object_schema(code=ref('schemas', 'Code')),
                    'required': ['code'],
                },
                Code=INTEGER,
            ),
            returning(
                object_schema(check_code=ref('schemas', 'Code')),
                Code=INTEGER,
            ),
            [
                widened(
                    RESPONSE_LOCATION,
                    'required property "code" removed',
                ),
            ],
            id='required-referencing-property-replaced-with-another',
        ),
        pytest.param(
            receiving(object_schema(tag=STRING)),
            receiving({
                **object_schema(name=STRING),
                'required': ['name'],
                'maxProperties': 3,
            }),
            [narrowed(BODY_LOCATION)],
            id='required-property-replaced-and-properties-limited',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PET_CODES),
                Pet=_TAGGED_PET,
                Code=_matching('^a+$'),
            ),
            _with_pets(
                operation(body=ref('schemas', 'Stray')),
                operation(body=_PET_CODES),
                Pet=_TAGGED_PET,
                Stray=_PET,
                Code=_matching('^(a|b)+$'),
            ),
            [unproven(_CODE_LOCATION)],
            id='unproven-change-next-to-property-dropped-elsewhere',
        ),
        pytest.param(
            _with_pets(
                operation(body=ref('schemas', 'Stray')),
                operation(body=_PETS),
                Pet=_NAMED_PET,
                Stray=_PET,
            ),
            _with_pets(
                operation(body=ref('schemas', 'Pet')),
                operation(body=_PETS),
                Pet=_TAGGED_PET,
                Stray=_PET,
            ),
            [
                Change(
                    level='breaking',
                    direction='request',
                    location=_PETS_BODY_LOCATION,
                    message='schema "Stray" replaced with "Pet"',
                    operations=('POST /pets',),
                ),
                narrowed(BODY_LOCATION),
            ],
            id='property-replaced-next-to-property-added-elsewhere',
        ),
        pytest.param(
            receiving(
                _limited(contact=_CONTACT),
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                _limited(contact=_CONTACT),
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [narrowed(_PHONE_KIND_LOCATION, _PHONE_KINDS_REJECTED)],
            id='required-property-narrowed-next-to-unproven-change',
        ),
        pytest.param(
            returning(
                _limited(contact=_CONTACT),
                **_contact_parts(['Landline']),
            ),
            returning(
                _limited(contact=_CONTACT),
                **_contact_parts(_PHONE_KINDS, 'New'),
            ),
            [
                widened(
                    _PHONE_KIND_LOCATION,
                    'value "Mobile" may now be returned',
                ),
            ],
            id='required-property-widened-next-to-unproven-change',
        ),
        pytest.param(
            returning(
                {
                    **_limited(contact=_CONTACT),
                    'allOf': [object_schema(contact=_RENAMED_ONLY)],
                },
                **_contact_parts(_PHONE_KINDS),
            ),
            returning(
                {
                    **_limited(contact=_CONTACT),
                    'allOf': [object_schema(contact=_RENAMED_ONLY)],
                },
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [
                widened(
                    _PHONE_KIND_LOCATION,
                    'values "landline" and "mobile" may now be returned',
                ),
            ],
            id='property-widened-to-values-only-new-responses-return',
        ),
        pytest.param(
            receiving(
                _limited(contacts={**ARRAY, 'items': _CONTACT}),
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                _limited(contacts={**ARRAY, 'items': _CONTACT}),
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [narrowed(_PHONE_KIND_LOCATION, _PHONE_KINDS_REJECTED)],
            id='required-item-property-narrowed-next-to-unproven-change',
        ),
        pytest.param(
            returning(
                _with_phone(UNCOMPARABLE),
                Phone=_phone_of_kinds(['Landline']),
            ),
            returning(
                _with_phone(_OTHER_UNCOMPARABLE),
                Phone=_phone_of_kinds(_PHONE_KINDS),
            ),
            [
                unproven(
                    f'{RESPONSE_LOCATION}/properties/code',
                    direction='response',
                ),
                unproven(_PHONE_KIND_LOCATION, direction='response'),
            ],
            id='required-property-widened-next-to-uncomparable-change',
        ),
        pytest.param(
            receiving(
                _limited(
                    contact={'anyOf': [_CONTACT, STRING]},
                    main=_LIMIT,
                    spare=_LIMIT,
                ),
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                _limited(
                    contact={'anyOf': [_CONTACT, STRING]},
                    main=_LIMIT,
                    spare=_LIMIT,
                ),
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [narrowed(_PHONE_KIND_LOCATION, _PHONE_KINDS_REJECTED)],
            id='alternative-property-narrowed-next-to-unproven-change',
        ),
        pytest.param(
            receiving(
                object_schema(
                    code=UNCOMPARABLE,
                    contact={'anyOf': [ref('schemas', 'Phone'), INTEGER]},
                ),
                Phone=_phone_of_kinds(_PHONE_KINDS),
            ),
            receiving(
                object_schema(
                    code=_OTHER_UNCOMPARABLE,
                    contact={'anyOf': [ref('schemas', 'Phone'), INTEGER]},
                ),
                Phone=_phone_of_kinds(_RENAMED_PHONE_KINDS),
            ),
            [
                unproven(f'{BODY_LOCATION}/properties/code'),
                unproven(_PHONE_KIND_LOCATION),
            ],
            id='alternative-property-narrowed-next-to-uncomparable-change',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Node'),
                Node=_node_of_kinds(_PHONE_KINDS, UNCOMPARABLE),
            ),
            receiving(
                ref('schemas', 'Node'),
                Node=_node_of_kinds(_RENAMED_PHONE_KINDS, _OTHER_UNCOMPARABLE),
            ),
            [
                unproven('#/components/schemas/Node/properties/code'),
                unproven('#/components/schemas/Node/properties/kind'),
            ],
            id='recursive-schema-property-narrowed-next-to-uncomparable-change',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Node'),
                Node=object_schema(
                    name=STRING,
                    age=INTEGER,
                    next=ref('schemas', 'Node'),
                ),
            ),
            receiving(
                ref('schemas', 'Node'),
                Node=object_schema(
                    name=SHORT_STRING,
                    age={**INTEGER, 'minimum': 0},
                    next=ref('schemas', 'Node'),
                ),
            ),
            [
                narrowed(
                    '#/components/schemas/Node/properties/age',
                    'integers below 0 are no longer accepted',
                ),
                narrowed(
                    '#/components/schemas/Node/properties/name',
                    _LONG_REJECTED,
                ),
            ],
            id='two-properties-narrowed-in-recursive-schema',
        ),
        pytest.param(
            receiving(
                ref('schemas', 'Node'),
                Node={
                    **object_schema(
                        name=STRING,
                        age=INTEGER,
                        next=ref('schemas', 'Node'),
                    ),
                    'allOf': [object_schema(name={'maxLength': 3})],
                },
            ),
            receiving(
                ref('schemas', 'Node'),
                Node={
                    **object_schema(
                        name=SHORT_STRING,
                        age={**INTEGER, 'minimum': 0},
                        next=ref('schemas', 'Node'),
                    ),
                    'allOf': [object_schema(name={'maxLength': 3})],
                },
            ),
            [
                narrowed(
                    '#/components/schemas/Node/properties/age',
                    'integers below 0 are no longer accepted',
                ),
                unproven('#/components/schemas/Node/properties/name'),
            ],
            id='property-narrowed-to-values-recursive-schema-rejects',
        ),
        pytest.param(
            receiving(
                _limited(
                    contacts={**ARRAY, 'prefixItems': [{}], 'items': _CONTACT},
                ),
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                _limited(
                    contacts={**ARRAY, 'prefixItems': [{}], 'items': _CONTACT},
                ),
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [narrowed(_PHONE_KIND_LOCATION, _PHONE_KINDS_REJECTED)],
            id='later-item-property-narrowed-next-to-unproven-change',
        ),
        pytest.param(
            receiving(
                _limited(
                    contacts={
                        'type': 'object',
                        'additionalProperties': _CONTACT,
                    },
                ),
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                _limited(
                    contacts={
                        'type': 'object',
                        'additionalProperties': _CONTACT,
                    },
                ),
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [narrowed(_PHONE_KIND_LOCATION, _PHONE_KINDS_REJECTED)],
            id='undeclared-property-narrowed-next-to-unproven-change',
        ),
        pytest.param(
            receiving(
                _limited(contact=_CONTACT, tag=UNCOMPARABLE),
                **_contact_parts(_PHONE_KINDS),
            ),
            receiving(
                _limited(contact=_CONTACT, tag=UNCOMPARABLE),
                **_contact_parts(_RENAMED_PHONE_KINDS, 'New'),
            ),
            [unproven(_PHONE_KIND_LOCATION)],
            id='property-narrowed-next-to-uncomparable-one',
        ),
        pytest.param(
            receiving(object_schema(tag=STRING)),
            receiving({**object_schema(name=STRING), 'required': ['name']}),
            [
                narrowed(
                    BODY_LOCATION,
                    'required property "name" added',
                ),
            ],
            id='optional-request-property-replaced-with-required-one',
        ),
        pytest.param(
            returning({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name', 'age'],
            }),
            returning(object_schema(tag=STRING)),
            [
                widened(
                    RESPONSE_LOCATION,
                    'required properties "name" and "age" removed',
                ),
            ],
            id='several-required-response-properties-replaced',
        ),
        pytest.param(
            returning({
                **object_schema(code=INTEGER, note=STRING),
                'required': ['code'],
            }),
            returning(object_schema(check_code=INTEGER, check_note=STRING)),
            [
                widened(
                    RESPONSE_LOCATION,
                    'required property "code" removed',
                ),
            ],
            id='required-and-optional-response-properties-replaced',
        ),
        pytest.param(
            returning({**object_schema(name=STRING), 'required': ['name']}),
            returning({
                **object_schema(tag=STRING),
                'additionalProperties': False,
            }),
            [widened(RESPONSE_LOCATION)],
            id='required-response-property-replaced-in-closed-object',
        ),
        pytest.param(
            receiving(
                _either('anyOf', 'Name', 'Age', 'Nothing'),
                Name=STRING,
                Age=INTEGER,
                Nothing=NOTHING,
            ),
            receiving(
                _either('anyOf', 'Name', 'Age'),
                Name=SHORT_STRING,
                Age={**INTEGER, 'minimum': 0},
                Nothing=NOTHING,
            ),
            [narrowed(BODY_LOCATION)],
            id='several-alternatives-narrowed-and-another-removed',
        ),
        pytest.param(
            receiving(
                _either('anyOf', 'User', 'Code'),
                User=object_schema(name=STRING),
                Code=_matching('^[a-z]+$'),
            ),
            receiving(
                _either('anyOf', 'User', 'Code'),
                User=object_schema(name=STRING, age=INTEGER),
                Code=_matching('^[a-c]+$'),
            ),
            [unproven('#/components/schemas/Code')],
            id='unproven-alternative-next-to-one-with-added-property',
        ),
        pytest.param(
            receiving(
                {
                    'anyOf': [
                        {**ref('schemas', 'Name'), 'maxLength': 9},
                        ref('schemas', 'Age'),
                    ],
                },
                Name=STRING,
                Age=INTEGER,
            ),
            receiving(
                {
                    'anyOf': [
                        {**ref('schemas', 'Name'), 'maxLength': 5},
                        ref('schemas', 'Age'),
                    ],
                },
                Name=STRING,
                Age={**INTEGER, 'minimum': 0},
            ),
            [
                narrowed(f'{BODY_LOCATION}/anyOf/0', _LONG_REJECTED),
                narrowed(
                    '#/components/schemas/Age',
                    'integers below 0 are no longer accepted',
                ),
            ],
            id='several-alternatives-narrowed-next-to-their-references',
        ),
        pytest.param(
            receiving(
                {'anyOf': [ref('schemas', 'Name'), ref('schemas', 'Name')]},
                Name=STRING,
                Age=INTEGER,
            ),
            receiving(
                {'anyOf': [ref('schemas', 'Name'), ref('schemas', 'Age')]},
                Name=SHORT_STRING,
                Age=INTEGER,
            ),
            [narrowed(BODY_LOCATION, _LONG_REJECTED)],
            id='alternative-narrowed-and-its-repetition-replaced',
        ),
        pytest.param(
            returning(
                object_schema(
                    kept=ref('schemas', 'User'),
                    replaced=ref('schemas', 'User'),
                ),
                User=object_schema(name=STRING),
                Pet=object_schema(age=INTEGER),
            ),
            returning(
                object_schema(
                    kept=ref('schemas', 'User'),
                    replaced=ref('schemas', 'Pet'),
                ),
                User=object_schema(),
                Pet=object_schema(age=INTEGER),
            ),
            [
                widened(
                    f'{RESPONSE_LOCATION}/properties/replaced',
                    'schema "User" replaced with "Pet"',
                ),
            ],
            id='optional-property-removed-from-schema-replaced-elsewhere',
        ),
        pytest.param(
            receiving(
                object_schema(
                    kept=ref('schemas', 'User'),
                    replaced=ref('schemas', 'Pet'),
                ),
                User=object_schema(),
                Pet=object_schema(age=INTEGER),
            ),
            receiving(
                object_schema(
                    kept=ref('schemas', 'User'),
                    replaced=ref('schemas', 'User'),
                ),
                User=object_schema(name=STRING),
                Pet=object_schema(age=INTEGER),
            ),
            [
                narrowed(
                    f'{BODY_LOCATION}/properties/replaced',
                    'schema "Pet" replaced with "User"',
                ),
            ],
            id='optional-property-added-to-schema-replacing-another',
        ),
        pytest.param(
            receiving(
                object_schema(
                    kept=ref('schemas', 'User'),
                    replaced=ref('schemas', 'Pet'),
                ),
                User=object_schema(code=_matching('^[a-z]+$')),
                Pet=object_schema(age=INTEGER),
            ),
            receiving(
                object_schema(
                    kept=ref('schemas', 'User'),
                    replaced=ref('schemas', 'User'),
                ),
                User=object_schema(code=_matching('^[a-c]+$'), name=STRING),
                Pet=object_schema(age=INTEGER),
            ),
            [
                unproven(f'{_USER_LOCATION}/properties/code'),
                narrowed(
                    f'{BODY_LOCATION}/properties/replaced',
                    'schema "Pet" replaced with "User"',
                ),
            ],
            id='unproven-change-next-to-property-added-to-replacing-schema',
        ),
        pytest.param(
            receiving(
                object_schema(
                    user=object_schema(name=STRING),
                    code=_matching('^[a-z]+$'),
                ),
            ),
            receiving(
                object_schema(
                    user=object_schema(name=STRING, age=INTEGER),
                    code=_matching('^[a-c]+$'),
                ),
            ),
            [unproven(f'{BODY_LOCATION}/properties/code')],
            id='unproven-change-next-to-object-with-added-property',
        ),
        pytest.param(
            receiving(object_schema(name=STRING)),
            receiving(object_schema(title=STRING)),
            [narrowed(BODY_LOCATION)],
            id='all-request-properties-replaced',
        ),
        pytest.param(
            returning(object_schema(name=STRING)),
            returning(object_schema(title=STRING)),
            [widened(RESPONSE_LOCATION)],
            id='all-response-properties-replaced',
        ),
        pytest.param(
            receiving({
                **object_schema(name=STRING, age=INTEGER),
                'additionalProperties': False,
            }),
            receiving({**object_schema(name=STRING), 'maxProperties': 1}),
            [
                narrowed(
                    BODY_LOCATION,
                    'property "age" is no longer accepted',
                ),
            ],
            id='property-removed-and-properties-limited',
        ),
        pytest.param(
            receiving(
                object_schema(
                    owner=ref('schemas', 'User'),
                    pet=ref('schemas', 'Pet'),
                ),
                User=object_schema(name=STRING),
                Pet=object_schema(),
            ),
            receiving(
                object_schema(
                    owner=ref('schemas', 'User'),
                    pet=ref('schemas', 'User'),
                ),
                User=object_schema(name=SHORT_STRING),
                Pet=object_schema(),
            ),
            [
                narrowed(f'{_USER_LOCATION}/properties/name', _LONG_REJECTED),
                narrowed(
                    f'{BODY_LOCATION}/properties/pet',
                    'schema "Pet" replaced with "User"',
                ),
            ],
            id='component-narrowed-and-used-instead-of-another',
        ),
        pytest.param(
            receiving(
                _either('anyOf', 'Warm', 'Cold'),
                Warm={'enum': ['red', 'grey']},
                Cold={'enum': ['blue', 'grey']},
            ),
            receiving(
                _either('anyOf', 'Warm', 'Cold'),
                Warm={'enum': ['red']},
                Cold={'enum': ['grey']},
            ),
            [
                narrowed(
                    '#/components/schemas/Cold',
                    'value "blue" is no longer accepted',
                ),
            ],
            id='value-dropped-from-alternative-and-kept-by-another',
        ),
        pytest.param(
            returning(
                _either('anyOf', 'Warm', 'Cold'),
                Warm={'enum': ['red']},
                Cold={'enum': ['blue', 'grey']},
            ),
            returning(
                _either('anyOf', 'Warm', 'Cold'),
                Warm={'enum': ['red', 'grey']},
                Cold={'enum': ['blue', 'grey', 'green']},
            ),
            [
                widened(
                    '#/components/schemas/Cold',
                    'value "green" may now be returned',
                ),
            ],
            id='value-added-to-alternative-and-returned-by-another',
        ),
        pytest.param(
            receiving(
                _either('anyOf', 'Warm', 'Cold'),
                Warm=object_schema(color={'enum': ['red', 'grey']}),
                Cold=object_schema(color={'enum': ['blue', 'grey']}),
            ),
            receiving(
                _either('anyOf', 'Warm', 'Cold'),
                Warm=object_schema(color={'enum': ['red']}),
                Cold=object_schema(color={'enum': ['grey']}),
            ),
            [
                narrowed(
                    '#/components/schemas/Cold/properties/color',
                    'value "blue" is no longer accepted',
                ),
            ],
            id='property-value-dropped-from-alternative-and-kept-by-another',
        ),
        pytest.param(
            receiving(
                _with_base(object_schema(extra=STRING)),
                Base=object_schema(status=STRING),
            ),
            receiving(
                _with_base(object_schema(extra=STRING, status=INTEGER)),
                Base=object_schema(status=STRING),
            ),
            [narrowed(BODY_LOCATION)],
            id='inherited-property-retyped-in-another-schema',
        ),
        pytest.param(
            returning(
                _with_base(object_schema(extra=STRING, status=INTEGER)),
                Base=object_schema(status=STRING),
            ),
            returning(
                _with_base(object_schema(extra=STRING)),
                Base=object_schema(status=STRING),
            ),
            [widened(RESPONSE_LOCATION)],
            id='inherited-property-no-longer-retyped-in-another-schema',
        ),
        pytest.param(
            receiving(
                _with_base(object_schema(status=STRING)),
                Base=object_schema(id=INTEGER),
            ),
            receiving(
                _with_base(object_schema(status=STRING)),
                Base=object_schema(id=INTEGER, status=INTEGER),
            ),
            [narrowed(BODY_LOCATION)],
            id='property-retyped-in-inherited-schema',
        ),
        pytest.param(
            receiving(
                _with_base(object_schema(extra=STRING, code=INTEGER)),
                Base=object_schema(id=INTEGER),
            ),
            receiving(
                _with_base(object_schema(extra=STRING)),
                Base=object_schema(id=INTEGER, code=STRING),
            ),
            [narrowed(BODY_LOCATION)],
            id='property-moved-to-inherited-schema-and-retyped',
        ),
        pytest.param(
            receiving({
                **object_schema(name=STRING),
                'required': ['name', 'age'],
            }),
            receiving({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name', 'age'],
            }),
            [narrowed(BODY_LOCATION)],
            id='required-undeclared-property-declared',
        ),
        pytest.param(
            returning({
                **object_schema(name=STRING, age=INTEGER),
                'required': ['name', 'age'],
            }),
            returning({
                **object_schema(name=STRING),
                'required': ['name', 'age'],
            }),
            [widened(RESPONSE_LOCATION)],
            id='required-property-no-longer-declared',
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


def test_documents_are_not_changed() -> None:
    """Ensures that the compared documents stay as they were given."""
    old = receiving(object_schema(name=STRING))
    new = receiving(object_schema(name=STRING, age=INTEGER))
    expected = copy.deepcopy(new)

    assert find_breaking_changes(old, new) == []
    assert new == expected


@pytest.mark.parametrize(
    ('document', 'reason'),
    [
        pytest.param(
            receiving(
                _BY_ANCHOR,
                User={**STRING, '$anchor': 'user'},
                Admin={**STRING, '$anchor': 'user'},
            ),
            "Anchor 'user' does not exist",
            id='anchor-declared-twice',
        ),
        pytest.param(
            receiving(
                {'$ref': 'https://example.com/schemas/missing'},
                User={**STRING, '$id': _USER_ID},
            ),
            "Resource 'https://example.com/schemas/missing' is not present",
            id='unknown-id-next-to-a-known-one',
        ),
        pytest.param(
            receiving(ref('schemas', 'Missing')),
            "Pointer '/components/schemas/Missing' does not exist",
            id='missing-component',
        ),
    ],
)
def test_unresolvable_reference(
    *,
    document: DumpedSchema,
    reason: str,
) -> None:
    """Ensures that a reference that leads nowhere is an error."""
    message = f'Cannot resolve a schema reference: {reason}'
    with pytest.raises(ValueError, match=re.escape(message)):
        find_breaking_changes(document, document)
