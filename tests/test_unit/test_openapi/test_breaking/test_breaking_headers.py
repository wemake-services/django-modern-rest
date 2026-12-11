from typing import Final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (
    JSON,
    STRING,
    api,
    change,
    ref,
    widened,
)

_TOTAL: Final = 'X-Total'


_HEADERS_LOCATION: Final = '#/paths/~1users/post/responses/200/headers'


def _header(
    *,
    required: bool = True,
    schema: DumpedSchema = STRING,
) -> DumpedSchema:
    return {'required': required, 'schema': schema}


def _encoded(media_type: str, schema: DumpedSchema) -> DumpedSchema:
    return {'required': True, 'content': {media_type: {'schema': schema}}}


def _sending(headers: DumpedSchema, **components: DumpedSchema) -> DumpedSchema:
    response = {'description': 'ok', 'headers': headers}
    return api({'responses': {'200': response}}, headers=components)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            _sending({}),
            _sending({_TOTAL: _header()}),
            id='response-header-added',
        ),
        pytest.param(
            _sending({_TOTAL: _header(required=False)}),
            _sending({}),
            id='optional-response-header-removed',
        ),
        pytest.param(
            _sending({_TOTAL: _header(required=False)}),
            _sending({_TOTAL: _header()}),
            id='response-header-became-required',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({'x-total': _header()}),
            id='response-header-name-case-changed',
        ),
        pytest.param(
            _sending({_TOTAL: _header(schema={'type': ['string', 'null']})}),
            _sending({_TOTAL: _header()}),
            id='response-header-schema-narrowed',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({_TOTAL: ref('headers', 'Total')}, Total=_header()),
            id='response-header-moved-to-components',
        ),
        pytest.param(
            _sending({'Set-Cookie: token': _header()}),
            _sending({'set-cookie: token': _header()}),
            id='response-cookie-header-name-case-changed',
        ),
        pytest.param(
            _sending({'Content-Type': _header()}),
            _sending({}),
            id='response-content-type-header-removed',
        ),
        pytest.param(
            _sending({_TOTAL: _encoded(JSON, {'type': ['string', 'null']})}),
            _sending({_TOTAL: _encoded(JSON, STRING)}),
            id='response-header-content-schema-narrowed',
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
            _sending({_TOTAL: _header()}),
            _sending({}),
            [
                change(
                    f'{_HEADERS_LOCATION}/X-Total',
                    'required response header "X-Total" removed',
                    direction='response',
                ),
            ],
            id='required-response-header-removed',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({_TOTAL: _header(required=False)}),
            [
                change(
                    f'{_HEADERS_LOCATION}/X-Total',
                    'response header "X-Total" may now be missing',
                    direction='response',
                ),
            ],
            id='response-header-became-optional',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({_TOTAL: _header(schema={'type': ['string', 'null']})}),
            [
                widened(
                    f'{_HEADERS_LOCATION}/X-Total/schema',
                    'null may now be returned',
                ),
            ],
            id='response-header-schema-widened',
        ),
        pytest.param(
            _sending({_TOTAL: ref('headers', 'Total')}, Total=_header()),
            _sending(
                {_TOTAL: ref('headers', 'Total')},
                Total=_header(required=False),
            ),
            [
                change(
                    '#/components/headers/Total',
                    'response header "X-Total" may now be missing',
                    direction='response',
                ),
            ],
            id='response-header-behind-reference-became-optional',
        ),
        pytest.param(
            _sending({'Set-Cookie: Token': _header()}),
            _sending({'Set-Cookie: token': _header()}),
            [
                change(
                    f'{_HEADERS_LOCATION}/Set-Cookie: Token',
                    'required response header "Set-Cookie: Token" removed',
                    direction='response',
                ),
            ],
            id='response-cookie-name-case-changed',
        ),
        pytest.param(
            _sending({_TOTAL: _encoded(JSON, STRING)}),
            _sending({_TOTAL: _encoded(JSON, {'type': ['string', 'null']})}),
            [
                change(
                    f'{_HEADERS_LOCATION}/X-Total/content/application~1json/schema',
                    'null may now be returned',
                    direction='response',
                ),
            ],
            id='response-header-content-schema-widened',
        ),
        pytest.param(
            _sending({_TOTAL: _encoded(JSON, STRING)}),
            _sending({_TOTAL: _encoded('text/plain', STRING)}),
            [
                change(
                    f'{_HEADERS_LOCATION}/X-Total/content/application~1json',
                    'media type "application/json" is no longer returned',
                    direction='response',
                ),
            ],
            id='response-header-content-media-type-replaced',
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
