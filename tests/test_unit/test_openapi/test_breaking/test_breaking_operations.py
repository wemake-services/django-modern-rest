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


@pytest.mark.parametrize('version', ['3.0.3', '2.0', None])
def test_unsupported_version(*, version: str | None) -> None:
    """Ensures that only OpenAPI 3.1+ is supported."""
    with pytest.raises(ValueError, match=r'3\.1'):
        find_breaking_changes({'openapi': version}, spec({}))
    with pytest.raises(ValueError, match=r'3\.1'):
        find_breaking_changes(spec({}), {'openapi': version})
