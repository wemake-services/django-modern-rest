from typing import Final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (  # noqa: WPS235
    INTEGER,
    JSON,
    STRING,
    api,
    change,
    media,
    media_types,
    operation,
    receiving,
)

_ANY_JSON: Final[DumpedSchema] = {'content': {JSON: {}}}
_JSON_LOCATION: Final = 'content/application~1json'


def _receiving(body: DumpedSchema) -> DumpedSchema:
    return api({'requestBody': {'required': True, **body}, 'responses': {}})


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            api({
                'requestBody': media(STRING),
                'responses': {'200': media(STRING)},
            }),
            api({
                'requestBody': media_types({
                    JSON: STRING,
                    'application/xml': INTEGER,
                }),
                'responses': {
                    '200': media_types({
                        JSON: STRING,
                        'application/xml': INTEGER,
                    }),
                },
            }),
            id='media-type-added',
        ),
        pytest.param(
            api({
                'responses': {
                    '200': media(STRING),
                    '404': media(STRING),
                },
            }),
            api({'responses': {'200': media(STRING)}}),
            id='documented-status-removed',
        ),
        pytest.param(
            api({
                'responses': {
                    '4XX': media(STRING),
                    'default': media(INTEGER),
                },
            }),
            api({
                'responses': {
                    '404': media(STRING),
                    '500': media(INTEGER),
                },
            }),
            id='status-covered-by-range-or-default',
        ),
        pytest.param(
            api({'responses': {'200': media(STRING)}}),
            api({
                'responses': {
                    '200': media(STRING),
                    'x-internal': {'owner': 'team'},
                },
            }),
            id='responses-extension-added',
        ),
        pytest.param(
            api({
                'requestBody': media_types({
                    JSON: STRING,
                    'text/plain': STRING,
                }),
                'responses': {},
            }),
            api({
                'requestBody': media_types({
                    'application/*': STRING,
                    '*/*': STRING,
                }),
                'responses': {},
            }),
            id='request-media-type-covered-by-range',
        ),
        pytest.param(
            api({
                'requestBody': media(STRING),
                'responses': {'200': media(STRING)},
            }),
            api({
                'requestBody': media_types({
                    'Application/JSON; charset=utf-8': STRING,
                }),
                'responses': {
                    '200': media_types({
                        'Application/JSON; charset=utf-8': STRING,
                    }),
                },
            }),
            id='media-type-written-differently',
        ),
        pytest.param(
            api({
                'responses': {
                    '200': media_types({
                        'application/*': STRING,
                        '*/*': STRING,
                    }),
                },
            }),
            api({'responses': {'200': media(STRING)}}),
            id='response-media-type-range-narrowed',
        ),
        pytest.param(
            api({
                'responses': {
                    'default': media(STRING),
                    'x-internal': media_types({'application/xml': STRING}),
                },
            }),
            api({'responses': {'default': media(STRING)}}),
            id='responses-extension-removed',
        ),
        pytest.param(
            api({
                'requestBody': media_types({JSON: INTEGER, '*/*': STRING}),
                'responses': {
                    '200': media_types({JSON: INTEGER, '*/*': STRING}),
                },
            }),
            api({
                'requestBody': media_types({JSON: INTEGER, '*/*': STRING}),
                'responses': {
                    '200': media_types({JSON: INTEGER, '*/*': STRING}),
                },
            }),
            id='media-type-next-to-range-untouched',
        ),
        pytest.param(
            _receiving(media(STRING)),
            _receiving(_ANY_JSON),
            id='request-schema-removed',
        ),
        pytest.param(
            api({'responses': {'200': _ANY_JSON}}),
            api({'responses': {'200': media(STRING)}}),
            id='response-schema-added',
        ),
        pytest.param(
            _receiving(_ANY_JSON),
            _receiving(media({})),
            id='request-schema-allowing-anything-added',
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
            receiving(STRING),
            [
                change(
                    '#/paths/~1users/post/requestBody',
                    'required request body added',
                ),
            ],
            id='required-request-body-added',
        ),
        pytest.param(
            api({'requestBody': media(STRING), 'responses': {}}),
            api({
                'requestBody': {'required': True, **media(STRING)},
                'responses': {},
            }),
            [
                change(
                    '#/paths/~1users/post/requestBody',
                    'request body became required',
                ),
            ],
            id='request-body-became-required',
        ),
        pytest.param(
            receiving(STRING),
            api(operation()),
            [
                change(
                    '#/paths/~1users/post/requestBody',
                    'request body removed',
                ),
            ],
            id='request-body-removed',
        ),
        pytest.param(
            api({'requestBody': media(STRING), 'responses': {}}),
            api({
                'requestBody': media_types({'application/xml': STRING}),
                'responses': {},
            }),
            [
                change(
                    '#/paths/~1users/post/requestBody/content/application~1json',
                    'media type "application/json" is no longer accepted',
                ),
            ],
            id='request-media-type-removed',
        ),
        pytest.param(
            api({'responses': {'200': media(STRING)}}),
            api({'responses': {'201': media(STRING)}}),
            [
                change(
                    '#/paths/~1users/post/responses/201',
                    'status code 201 may now be returned',
                    direction='response',
                ),
            ],
            id='status-code-added',
        ),
        pytest.param(
            api({'responses': {'200': media(STRING)}}),
            api({
                'responses': {
                    '200': media_types({'application/xml': STRING}),
                },
            }),
            [
                change(
                    '#/paths/~1users/post/responses/200/content/application~1json',
                    'media type "application/json" is no longer returned',
                    direction='response',
                ),
            ],
            id='response-media-type-removed',
        ),
        pytest.param(
            api({
                'responses': {
                    '400': media(STRING),
                    '404': media(STRING),
                },
            }),
            api({'responses': {'4XX': media(STRING)}}),
            [
                change(
                    '#/paths/~1users/post/responses/4XX',
                    'status codes in the 4XX range may now be returned',
                    direction='response',
                ),
            ],
            id='status-code-range-added',
        ),
        pytest.param(
            api({'responses': {'200': media(STRING)}}),
            api({
                'responses': {
                    '200': media(STRING),
                    'default': media(STRING),
                },
            }),
            [
                change(
                    '#/paths/~1users/post/responses/default',
                    'undocumented status codes may now be returned',
                    direction='response',
                ),
            ],
            id='default-response-added',
        ),
        pytest.param(
            api({'responses': {'200': media(STRING)}}),
            api({'responses': {'200': media_types({'*/*': STRING})}}),
            [
                change(
                    '#/paths/~1users/post/responses/200/content/*~1*',
                    'media types other than "application/json" '
                    'may now be returned',
                    direction='response',
                ),
            ],
            id='response-media-type-replaced-by-range',
        ),
        pytest.param(
            api({
                'requestBody': media_types({'*/*': STRING}),
                'responses': {},
            }),
            api({
                'requestBody': media_types({
                    JSON: STRING,
                    'text/plain': STRING,
                }),
                'responses': {},
            }),
            [
                change(
                    '#/paths/~1users/post/requestBody/content/application~1json',
                    'media types other than "application/json" and '
                    '"text/plain" are no longer accepted',
                ),
            ],
            id='request-media-type-range-replaced-by-media-types',
        ),
        pytest.param(
            api({
                'requestBody': media_types({'*/*': STRING}),
                'responses': {},
            }),
            api({
                'requestBody': media_types({JSON: INTEGER, '*/*': STRING}),
                'responses': {},
            }),
            [
                change(
                    '#/paths/~1users/post/requestBody/content/application~1json/schema',
                    'strings are no longer accepted',
                ),
            ],
            id='request-media-type-split-from-range-and-narrowed',
        ),
        pytest.param(
            api({'responses': {'200': media_types({'*/*': STRING})}}),
            api({
                'responses': {
                    '200': media_types({JSON: INTEGER, '*/*': STRING}),
                },
            }),
            [
                change(
                    '#/paths/~1users/post/responses/200/content/application~1json/schema',
                    'integers may now be returned',
                    direction='response',
                ),
            ],
            id='response-media-type-split-from-range-and-widened',
        ),
        pytest.param(
            api({
                'responses': {
                    '404': media(STRING),
                    '4XX': media_types({'application/xml': STRING}),
                },
            }),
            api({
                'responses': {
                    '4XX': media_types({'application/xml': STRING}),
                },
            }),
            [
                change(
                    '#/paths/~1users/post/responses/404/content/application~1json',
                    'media type "application/json" is no longer returned',
                    direction='response',
                ),
            ],
            id='status-code-replaced-by-range',
        ),
        pytest.param(
            _receiving(_ANY_JSON),
            _receiving(media(STRING)),
            [
                change(
                    f'#/paths/~1users/post/requestBody/{_JSON_LOCATION}/schema',
                    'numbers, booleans, arrays, objects and null '
                    'are no longer accepted',
                ),
            ],
            id='request-schema-added',
        ),
        pytest.param(
            api({'responses': {'200': media(STRING)}}),
            api({'responses': {'200': _ANY_JSON}}),
            [
                change(
                    f'#/paths/~1users/post/responses/200/{_JSON_LOCATION}',
                    'numbers, booleans, arrays, objects and null '
                    'may now be returned',
                    direction='response',
                ),
            ],
            id='response-schema-removed',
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
