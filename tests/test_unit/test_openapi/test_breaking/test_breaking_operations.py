import dataclasses
import re
from typing import Final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (
    api,
    change,
    operation,
    ref,
    spec,
)

_COPY_LOCATION: Final = '#/paths/~1users/additionalOperations/COPY'


def _copying(copy: DumpedSchema) -> DumpedSchema:
    return spec({'/users': {'additionalOperations': {'COPY': copy}}})


def _copy_change(location: str, message: str) -> Change:
    return dataclasses.replace(
        change(location, message),
        operations=('COPY /users',),
    )


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            api(operation()),
            spec({'/users': {'get': operation(), 'post': operation()}}),
            id='operation-added',
        ),
        pytest.param(
            spec({'/users': {'summary': 'Users', 'post': operation()}}),
            api(operation()),
            id='non-operation-key-removed',
        ),
        pytest.param(
            api(operation()),
            spec({
                '/users': {
                    'post': operation(),
                    'additionalOperations': {'COPY': operation()},
                },
            }),
            id='operation-with-custom-method-added',
        ),
        pytest.param(
            spec({'/users/{id}': {'get': operation()}}),
            spec({'/users/{user_id}': {'get': operation()}}),
            id='path-parameter-renamed',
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
            spec({'/users': {'get': operation(), 'post': operation()}}),
            spec({'/users': {'get': operation()}}),
            [change('#/paths/~1users/post', 'operation removed')],
            id='one-operation-removed',
        ),
        pytest.param(
            _copying(operation()),
            spec({'/users': {}}),
            [_copy_change(_COPY_LOCATION, 'operation removed')],
            id='operation-with-custom-method-removed',
        ),
        pytest.param(
            api(operation()),
            spec({}),
            [change('#/paths/~1users/post', 'operation removed')],
            id='path-removed',
        ),
        pytest.param(
            spec(
                {'/users': ref('pathItems', 'Users')},
                pathItems={
                    'Users': {'get': operation(), 'post': operation()},
                },
            ),
            spec(
                {'/users': ref('pathItems', 'Users')},
                pathItems={'Users': {'get': operation()}},
            ),
            [change('#/components/pathItems/Users/post', 'operation removed')],
            id='referenced-path-item-operation-removed',
        ),
        pytest.param(
            spec(
                {
                    '/users': {
                        **ref('pathItems', 'Users'),
                        'post': operation(),
                    },
                },
                pathItems={'Users': {'get': operation()}},
            ),
            spec(
                {'/users': ref('pathItems', 'Users')},
                pathItems={'Users': {'get': operation()}},
            ),
            [change('#/paths/~1users/post', 'operation removed')],
            id='operation-next-to-path-item-reference-removed',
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


@pytest.mark.parametrize(
    ('document', 'reason'),
    [
        ({'openapi': '3.0.3'}, 'got 3.0.3'),
        ({'openapi': '2.0'}, 'got 2.0'),
        ({'openapi': 'latest'}, 'got latest'),
        ({'openapi': None}, 'the "openapi" field is missing'),
        ({}, 'the "openapi" field is missing'),
    ],
)
def test_unsupported_version(*, document: DumpedSchema, reason: str) -> None:
    """Ensures that only OpenAPI 3.1+ is supported."""
    message = f'Only OpenAPI 3.1+ schemas are supported, {reason}'
    with pytest.raises(ValueError, match=re.escape(message)):
        find_breaking_changes(document, spec({}))
    with pytest.raises(ValueError, match=re.escape(message)):
        find_breaking_changes(spec({}), document)


def test_unresolvable_reference() -> None:
    """Ensures that a reference that leads nowhere is an error."""
    document = spec({'/users': ref('pathItems', 'Missing')})
    message = (
        'Cannot resolve a schema reference: '
        "Pointer '/components/pathItems/Missing' does not exist"
    )
    with pytest.raises(ValueError, match=re.escape(message)):
        find_breaking_changes(document, document)
