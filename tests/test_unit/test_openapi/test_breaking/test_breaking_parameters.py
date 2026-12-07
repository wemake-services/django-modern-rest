from typing import Final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (  # noqa: WPS235
    ARRAY,
    INTEGER,
    JSON,
    PARAMETER_LOCATION,
    STRING,
    UNCOMPARABLE,
    api,
    change,
    narrowed,
    operation,
    parameter,
    ref,
    spec,
)

_UNTYPED_UNCOMPARABLE: Final = {'pattern': UNCOMPARABLE['pattern']}
_UNCOMPARABLE_ARRAY: Final = {**UNCOMPARABLE, 'type': 'array'}
_UNCOMPARABLE_OR_ARRAY: Final = {**UNCOMPARABLE, 'type': ['string', 'array']}


def _serialized(
    *,
    location: str = 'query',
    schema: DumpedSchema = ARRAY,
    **fields: str | bool,
) -> DumpedSchema:
    described = {**parameter('q', location=location, schema=schema), **fields}
    return api(operation(parameters=[described]))


def _encoded(media_type: str, schema: DumpedSchema) -> DumpedSchema:
    described = {
        'name': 'q',
        'in': 'query',
        'content': {media_type: {'schema': schema}},
    }
    return api(operation(parameters=[described]))


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            spec({
                '/users/{id}': {
                    'get': operation(
                        parameters=[
                            parameter(
                                'id',
                                location='path',
                                required=True,
                                schema=INTEGER,
                            ),
                        ],
                    ),
                },
            }),
            spec({
                '/users/{user_id}': {
                    'get': operation(
                        parameters=[
                            parameter(
                                'user_id',
                                location='path',
                                required=True,
                                schema=INTEGER,
                            ),
                        ],
                    ),
                },
            }),
            id='path-parameter-renamed',
        ),
        pytest.param(
            api(operation()),
            api(operation(parameters=[parameter('q')])),
            id='optional-parameter-added',
        ),
        pytest.param(
            api(operation(parameters=[parameter('q')])),
            api(
                operation(parameters=[ref('parameters', 'Q')]),
                parameters={
                    'Q': ref('parameters', 'Shared'),
                    'Shared': parameter('q'),
                },
            ),
            id='parameter-moved-to-components',
        ),
        pytest.param(
            api(
                operation(
                    parameters=[parameter('q', required=True)],
                ),
            ),
            spec({
                '/users': {
                    'parameters': [parameter('q')],
                    'post': operation(),
                },
            }),
            id='parameter-became-optional',
        ),
        pytest.param(
            api(
                operation(
                    parameters=[
                        parameter(
                            'X-Token',
                            location='header',
                            required=True,
                        ),
                    ],
                ),
            ),
            api(
                operation(
                    parameters=[
                        parameter(
                            'x-token',
                            location='header',
                            required=True,
                        ),
                    ],
                ),
            ),
            id='header-parameter-case-changed',
        ),
        pytest.param(
            api(
                operation(
                    parameters=[parameter('q', schema={'enum': ['a']})],
                ),
            ),
            api(operation(parameters=[parameter('q')])),
            id='parameter-schema-widened',
        ),
        pytest.param(
            _serialized(),
            _serialized(style='form', explode=True),
            id='parameter-default-serialization-written',
        ),
        pytest.param(
            _serialized(location='header'),
            _serialized(location='header', style='simple', explode=False),
            id='header-parameter-default-serialization-written',
        ),
        pytest.param(
            _serialized(style='pipeDelimited'),
            _serialized(style='pipeDelimited', explode=False),
            id='parameter-default-explode-follows-style',
        ),
        pytest.param(
            _serialized(),
            _serialized(allowReserved=True, allowEmptyValue=True),
            id='parameter-serialization-relaxed',
        ),
        pytest.param(
            _serialized(location='cookie'),
            _serialized(location='cookie', style='form', explode=True),
            id='cookie-parameter-default-serialization-written',
        ),
        pytest.param(
            _serialized(location='cookie', style='cookie'),
            _serialized(location='cookie', style='cookie', explode=True),
            id='parameter-default-explode-follows-cookie-style',
        ),
        pytest.param(
            _serialized(schema=STRING),
            _serialized(schema=STRING, style='pipeDelimited'),
            id='scalar-parameter-style-changed',
        ),
        pytest.param(
            _serialized(schema=STRING),
            _serialized(schema=STRING, explode=False),
            id='scalar-parameter-explode-changed',
        ),
        pytest.param(
            _encoded(JSON, STRING),
            _encoded(JSON, {'type': ['string', 'null']}),
            id='parameter-content-schema-widened',
        ),
        pytest.param(
            api(
                operation(
                    parameters=[
                        {
                            'name': 'q',
                            'in': 'query',
                            'content': {'application/json': {'schema': STRING}},
                        },
                    ],
                ),
            ),
            api(operation(parameters=[parameter('q', schema=STRING)])),
            id='parameter-content-replaced-with-schema',
        ),
        pytest.param(
            _serialized(location='header'),
            _serialized(location='header', explode=True),
            id='header-array-parameter-explode-changed',
        ),
        pytest.param(
            _serialized(location='header', schema=_UNCOMPARABLE_ARRAY),
            _serialized(
                location='header',
                schema=_UNCOMPARABLE_ARRAY,
                explode=True,
            ),
            id='header-uncomparable-array-parameter-explode-changed',
        ),
        pytest.param(
            _serialized(schema=UNCOMPARABLE),
            _serialized(schema=UNCOMPARABLE, explode=False),
            id='uncomparable-string-parameter-explode-changed',
        ),
        pytest.param(
            _serialized(schema={**UNCOMPARABLE, 'type': ['string', 'null']}),
            _serialized(
                schema={**UNCOMPARABLE, 'type': ['string', 'null']},
                style='pipeDelimited',
            ),
            id='uncomparable-nullable-string-parameter-style-changed',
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
            api(operation()),
            api(
                operation(
                    parameters=[parameter('q', required=True)],
                ),
            ),
            [change(PARAMETER_LOCATION, 'required query parameter "q" added')],
            id='required-parameter-added',
        ),
        pytest.param(
            api(operation(parameters=[parameter('q')])),
            api(
                operation(
                    parameters=[parameter('q', required=True)],
                ),
            ),
            [change(PARAMETER_LOCATION, 'query parameter "q" became required')],
            id='parameter-became-required',
        ),
        pytest.param(
            spec({
                '/users': {
                    'parameters': [parameter('q')],
                    'post': operation(),
                },
            }),
            api(operation()),
            [
                change(
                    '#/paths/~1users/parameters/0',
                    'query parameter "q" removed',
                ),
            ],
            id='parameter-removed',
        ),
        pytest.param(
            spec({
                '/users': {
                    'parameters': [parameter('q')],
                    'post': operation(),
                },
            }),
            spec({
                '/users': {
                    'parameters': [parameter('q')],
                    'post': operation(
                        parameters=[parameter('q', required=True)],
                    ),
                },
            }),
            [change(PARAMETER_LOCATION, 'query parameter "q" became required')],
            id='operation-parameter-overrides-path-item',
        ),
        pytest.param(
            api(operation(parameters=[parameter('q')])),
            api(
                operation(
                    parameters=[parameter('q', schema={'enum': ['a']})],
                ),
            ),
            [narrowed('#/paths/~1users/post/parameters/0/schema')],
            id='parameter-schema-narrowed',
        ),
        pytest.param(
            api(
                operation(
                    parameters=[ref('parameters', 'Q')],
                ),
                parameters={'Q': parameter('q')},
            ),
            api(
                operation(
                    parameters=[ref('parameters', 'Q')],
                ),
                parameters={'Q': parameter('q', required=True)},
            ),
            [
                change(
                    '#/components/parameters/Q',
                    'query parameter "q" became required',
                ),
            ],
            id='referenced-parameter-became-required',
        ),
        pytest.param(
            spec(
                {
                    '/users': {
                        **ref('pathItems', 'Users'),
                        'parameters': [parameter('q')],
                    },
                },
                pathItems={'Users': {'post': operation()}},
            ),
            spec(
                {
                    '/users': {
                        **ref('pathItems', 'Users'),
                        'parameters': [parameter('q', required=True)],
                    },
                },
                pathItems={'Users': {'post': operation()}},
            ),
            [
                change(
                    '#/paths/~1users/parameters/0',
                    'query parameter "q" became required',
                ),
            ],
            id='parameter-next-to-path-item-reference-became-required',
        ),
        pytest.param(
            _serialized(),
            _serialized(style='pipeDelimited'),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" style changed '
                    'from "form" to "pipeDelimited"',
                ),
            ],
            id='parameter-style-changed',
        ),
        pytest.param(
            _serialized(),
            _serialized(explode=False),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" "explode" changed from true to false',
                ),
            ],
            id='parameter-explode-changed',
        ),
        pytest.param(
            _encoded(JSON, {'type': ['string', 'null']}),
            _encoded(JSON, STRING),
            [
                change(
                    f'{PARAMETER_LOCATION}/content/application~1json/schema',
                    'null is no longer accepted',
                ),
            ],
            id='parameter-content-schema-narrowed',
        ),
        pytest.param(
            _encoded(JSON, STRING),
            _encoded('text/plain', STRING),
            [
                change(
                    f'{PARAMETER_LOCATION}/content/application~1json',
                    'media type "application/json" is no longer accepted',
                ),
            ],
            id='parameter-content-media-type-replaced',
        ),
        pytest.param(
            api(operation(parameters=[{'name': 'q', 'in': 'query'}])),
            api(operation(parameters=[parameter('q', schema=STRING)])),
            [
                change(
                    f'{PARAMETER_LOCATION}/schema',
                    'numbers, booleans, arrays, objects and null '
                    'are no longer accepted',
                ),
            ],
            id='parameter-schema-added',
        ),
        pytest.param(
            _serialized(location='header', schema={'type': 'object'}),
            _serialized(
                location='header',
                schema={'type': 'object'},
                explode=True,
            ),
            [
                change(
                    PARAMETER_LOCATION,
                    'header parameter "q" "explode" changed from false to true',
                ),
            ],
            id='header-object-parameter-explode-changed',
        ),
        pytest.param(
            _serialized(style='label'),
            _serialized(style='label', explode=True),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" "explode" changed from false to true',
                ),
            ],
            id='label-array-parameter-explode-changed',
        ),
        pytest.param(
            _serialized(allowReserved=True),
            _serialized(),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" no longer allows reserved characters',
                ),
            ],
            id='parameter-reserved-characters-disallowed',
        ),
        pytest.param(
            _serialized(allowEmptyValue=True),
            _serialized(allowEmptyValue=False),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" no longer allows empty values',
                ),
            ],
            id='parameter-empty-value-disallowed',
        ),
        pytest.param(
            _serialized(location='path', schema=STRING),
            _serialized(location='path', schema=STRING, style='label'),
            [
                change(
                    PARAMETER_LOCATION,
                    'path parameter "q" style changed from "simple" to "label"',
                ),
            ],
            id='scalar-path-parameter-style-changed',
        ),
        pytest.param(
            _serialized(schema=_UNTYPED_UNCOMPARABLE),
            _serialized(schema=_UNTYPED_UNCOMPARABLE, explode=False),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" "explode" changed from true to false',
                    level='unknown',
                ),
            ],
            id='parameter-with-uncomparable-schema-explode-changed',
        ),
        pytest.param(
            _serialized(schema=_UNCOMPARABLE_OR_ARRAY),
            _serialized(schema=_UNCOMPARABLE_OR_ARRAY, style='pipeDelimited'),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" style changed '
                    'from "form" to "pipeDelimited"',
                    level='unknown',
                ),
            ],
            id='parameter-with-uncomparable-schema-style-changed',
        ),
        pytest.param(
            _serialized(schema={**UNCOMPARABLE, 'type': [{}]}),
            _serialized(schema={**UNCOMPARABLE, 'type': [{}]}, explode=False),
            [
                change(
                    PARAMETER_LOCATION,
                    'query parameter "q" "explode" changed from true to false',
                    level='unknown',
                ),
            ],
            id='parameter-with-invalid-type-explode-changed',
        ),
        pytest.param(
            _serialized(schema=STRING, explode=False),
            _serialized(),
            [
                narrowed(
                    f'{PARAMETER_LOCATION}/schema',
                    'strings are no longer accepted',
                ),
            ],
            id='scalar-parameter-became-array',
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
