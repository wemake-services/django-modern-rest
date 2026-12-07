from typing import Final

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema
from tests.infra.breaking import (
    api,
    change,
    operation,
)

_TOKEN: Final[DumpedSchema] = {
    'type': 'apiKey',
    'name': 'X-Token',
    'in': 'header',
}


_BEARER: Final[DumpedSchema] = {'type': 'http', 'scheme': 'Bearer'}


_OAUTH: Final[DumpedSchema] = {'type': 'oauth2', 'flows': {}}


_SECURITY_LOCATION: Final = '#/paths/~1users/post/security'


def _secured(
    *security: DumpedSchema,
    **schemes: DumpedSchema,
) -> DumpedSchema:
    return api(operation(security=list(security)), securitySchemes=schemes)


_ROOT_SECURED: Final[DumpedSchema] = {
    **api(operation(), securitySchemes={'token': _TOKEN}),
    'security': [{'token': []}],
}


_ROOT_SECURED_EXCEPT_OPERATION: Final[DumpedSchema] = {
    **api(operation(security=[]), securitySchemes={'token': _TOKEN}),
    'security': [{'token': []}],
}


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured(token=_TOKEN),
            id='security-removed',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured({'token': []}, {'jwt': []}, token=_TOKEN, jwt=_BEARER),
            id='security-alternative-added',
        ),
        pytest.param(
            _secured({'token': []}, {'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured(
                {'api_key': []},
                {'bearer': []},
                api_key={**_TOKEN, 'name': 'x-token', 'description': 'Key'},
                bearer={**_BEARER, 'scheme': 'bearer'},
            ),
            id='security-scheme-renamed',
        ),
        pytest.param(
            _secured({'oauth': ['read', 'write']}, oauth=_OAUTH),
            _secured({'oauth': ['read']}, oauth=_OAUTH),
            id='security-scope-removed',
        ),
        pytest.param(
            _ROOT_SECURED,
            _secured({'token': []}, token=_TOKEN),
            id='security-moved-to-operation',
        ),
        pytest.param(
            _secured({'token': [], 'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured({'token': []}, token=_TOKEN, jwt=_BEARER),
            id='security-scheme-removed-from-requirement',
        ),
        pytest.param(
            _secured(
                {'first': ['admin'], 'second': []},
                first=_BEARER,
                second=_BEARER,
            ),
            _secured({'first': ['admin']}, first=_BEARER),
            id='security-same-credential-twice',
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
            _secured({'token': []}, token=_TOKEN),
            [change(_SECURITY_LOCATION, 'authentication became required')],
            id='security-added',
        ),
        pytest.param(
            _secured({'token': []}, {'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured({'jwt': []}, token=_TOKEN, jwt=_BEARER),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "token" is no longer accepted',
                ),
            ],
            id='security-alternative-removed',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured({'token': [], 'jwt': []}, token=_TOKEN, jwt=_BEARER),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "jwt" became required',
                ),
            ],
            id='security-scheme-added-to-requirement',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured(
                {'token': [], 'jwt': [], 'oauth': []},
                token=_TOKEN,
                jwt=_BEARER,
                oauth=_OAUTH,
            ),
            [
                change(
                    _SECURITY_LOCATION,
                    'security schemes "jwt" and "oauth" became required',
                ),
            ],
            id='security-schemes-added-to-requirement',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured({'token': []}, token={**_TOKEN, 'name': 'X-Key'}),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "token" is no longer accepted',
                ),
            ],
            id='security-scheme-changed',
        ),
        pytest.param(
            _secured({'token': []}, token={**_TOKEN, 'in': 'cookie'}),
            _secured(
                {'token': []},
                token={**_TOKEN, 'in': 'cookie', 'name': 'x-token'},
            ),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "token" is no longer accepted',
                ),
            ],
            id='security-cookie-name-case-changed',
        ),
        pytest.param(
            _secured({'token': []}, token={**_TOKEN, 'in': 'query'}),
            _secured({'token': []}, token={**_TOKEN, 'in': 'cookie'}),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "token" is no longer accepted',
                ),
            ],
            id='security-api-key-moved-to-cookie',
        ),
        pytest.param(
            _secured({'jwt': []}, jwt=_BEARER),
            _secured({'jwt': []}, jwt={**_BEARER, 'scheme': 'Basic'}),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "jwt" is no longer accepted',
                ),
            ],
            id='security-http-scheme-changed',
        ),
        pytest.param(
            _ROOT_SECURED_EXCEPT_OPERATION,
            _ROOT_SECURED,
            [change('#/security', 'authentication became required')],
            id='operation-security-override-removed',
        ),
        pytest.param(
            _secured({'oauth': ['read']}, oauth=_OAUTH),
            _secured({'oauth': ['read', 'write']}, oauth=_OAUTH),
            [
                change(
                    _SECURITY_LOCATION,
                    'scope "write" became required for security scheme "oauth"',
                ),
            ],
            id='security-scope-added',
        ),
        pytest.param(
            _secured({'oauth': ['read']}, oauth=_OAUTH),
            _secured({'oauth': ['read', 'write', 'admin']}, oauth=_OAUTH),
            [
                change(
                    _SECURITY_LOCATION,
                    'scopes "admin" and "write" became required '
                    'for security scheme "oauth"',
                ),
            ],
            id='security-scopes-added',
        ),
        pytest.param(
            _secured(
                {'token': [], 'oauth': ['read']},
                token=_TOKEN,
                oauth=_OAUTH,
            ),
            _secured(
                {'token': [], 'oauth': ['read', 'write']},
                token=_TOKEN,
                oauth=_OAUTH,
            ),
            [
                change(
                    _SECURITY_LOCATION,
                    'scope "write" became required for security scheme "oauth"',
                ),
            ],
            id='security-scope-added-next-to-another-scheme',
        ),
        pytest.param(
            _secured({'users': [], 'pets': []}, users=_OAUTH, pets=_OAUTH),
            _secured(
                {'users': ['read'], 'pets': ['write']},
                users=_OAUTH,
                pets=_OAUTH,
            ),
            [
                change(
                    _SECURITY_LOCATION,
                    'scope "read" became required '
                    'for security scheme "users" and '
                    'scope "write" became required '
                    'for security scheme "pets"',
                ),
            ],
            id='security-scope-added-to-each-scheme',
        ),
        pytest.param(
            _secured(
                {'token': []},
                {'oauth': ['read']},
                token=_TOKEN,
                oauth=_OAUTH,
            ),
            _secured(
                {'token': [], 'jwt': []},
                {'oauth': ['read', 'write']},
                token=_TOKEN,
                jwt=_BEARER,
                oauth=_OAUTH,
            ),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "jwt" became required',
                ),
                change(
                    _SECURITY_LOCATION,
                    'scope "write" became required for security scheme "oauth"',
                ),
            ],
            id='security-alternatives-each-ask-for-more',
        ),
        pytest.param(
            api(operation()),
            _ROOT_SECURED,
            [change('#/security', 'authentication became required')],
            id='root-security-added',
        ),
        pytest.param(
            _secured({}, {'token': []}, token=_TOKEN),
            _secured({'token': []}, token=_TOKEN),
            [change(_SECURITY_LOCATION, 'authentication became required')],
            id='security-anonymous-alternative-removed',
        ),
        pytest.param(
            _secured({'token': [], 'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured(
                {'token': [], 'oauth': []},
                token=_TOKEN,
                jwt=_BEARER,
                oauth=_OAUTH,
            ),
            [
                change(
                    _SECURITY_LOCATION,
                    'security scheme "jwt" is no longer accepted',
                ),
            ],
            id='security-scheme-replaced-in-requirement',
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
