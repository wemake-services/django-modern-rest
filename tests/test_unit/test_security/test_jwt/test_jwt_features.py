import datetime as dt
from collections.abc import Callable, Sequence
from http import HTTPStatus
from typing import Any, Final, TypeAlias, Unpack, final

import pytest
from django.conf import LazySettings
from django.contrib.auth.models import User
from django.http import HttpResponse
from freezegun.api import FrozenDateTimeFactory
from typing_extensions import TypedDict

from dmr import Controller, modify
from dmr.plugins.pydantic import PydanticSerializer
from dmr.security.jwt import HeaderJWTAsyncAuth, HeaderJWTSyncAuth, JWToken
from dmr.test import DMRAsyncRequestFactory, DMRRequestFactory

_TokenBuilder: TypeAlias = Callable[..., str]


@final
class _TokenData(TypedDict, total=False, closed=True):
    sub: str
    exp: dt.datetime
    iat: dt.datetime
    iss: str
    aud: str | Sequence[str]
    jti: str
    extras: dict[str, Any]


@pytest.fixture
def build_user_token(admin_user: User, settings: LazySettings) -> _TokenBuilder:
    """Token factory for tests."""

    def factory(**kwargs: Unpack[_TokenData]) -> str:
        exp_date = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)

        kwargs.setdefault('sub', str(admin_user.pk))
        kwargs.setdefault('exp', exp_date)
        kwargs.setdefault('extras', {'type': 'access'})
        return JWToken(
            **kwargs,
        ).encode(secret=settings.SECRET_KEY, algorithm='HS256')

    return factory


def _expected_headers(response_code: HTTPStatus) -> dict[str, str]:
    """A ``401`` from bearer auth also advertises the auth challenge."""
    if response_code == HTTPStatus.UNAUTHORIZED:
        return {
            'Content-Type': 'application/json',
            'WWW-Authenticate': 'Bearer',
        }
    return {'Content-Type': 'application/json'}


_ISSUER: Final = 'wemake-services/django-modern-rest'


@final
class _IssuerController(Controller[PydanticSerializer]):
    @modify(auth=[HeaderJWTSyncAuth(accepted_issuers=_ISSUER)])
    def get(self) -> str:
        return 'authed'


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('issuer', 'response_code'),
    [
        (_ISSUER, HTTPStatus.OK),
        ('wrong', HTTPStatus.UNAUTHORIZED),
    ],
)
def test_issuer_validation(
    dmr_rf: DMRRequestFactory,
    build_user_token: _TokenBuilder,
    *,
    issuer: str,
    response_code: HTTPStatus,
) -> None:
    """Ensures that issuer validation works."""
    token = build_user_token(iss=issuer)
    request = dmr_rf.get(
        '/whatever/',
        headers={
            'Authorization': f'Bearer {token}',
        },
    )

    response = _IssuerController.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.headers == _expected_headers(response_code)
    assert response.status_code == response_code


_AUDIENCE: Final = ('dev', 'qa')


@final
class _AudienceController(Controller[PydanticSerializer]):
    @modify(auth=[HeaderJWTSyncAuth(accepted_audiences=_AUDIENCE)])
    def get(self) -> str:
        return 'authed'


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('audience', 'response_code'),
    [
        (_AUDIENCE[0], HTTPStatus.OK),
        (_AUDIENCE[1], HTTPStatus.OK),
        ('wrong', HTTPStatus.UNAUTHORIZED),
    ],
)
def test_audience_validation(
    dmr_rf: DMRRequestFactory,
    build_user_token: _TokenBuilder,
    *,
    audience: str,
    response_code: HTTPStatus,
) -> None:
    """Ensures that audience validation works."""
    token = build_user_token(aud=audience)
    request = dmr_rf.get(
        '/whatever/',
        headers={
            'Authorization': f'Bearer {token}',
        },
    )

    response = _AudienceController.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.headers == _expected_headers(response_code)
    assert response.status_code == response_code


@final
class _RequireClaimsController(Controller[PydanticSerializer]):
    @modify(auth=[HeaderJWTSyncAuth(require_claims=['jti'])])
    def get(self) -> str:
        return 'authed'


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('jti', 'response_code'),
    [
        ('some-random-string', HTTPStatus.OK),
        (None, HTTPStatus.UNAUTHORIZED),
    ],
)
def test_require_claims_validation(
    dmr_rf: DMRRequestFactory,
    build_user_token: _TokenBuilder,
    *,
    jti: str | None,
    response_code: HTTPStatus,
) -> None:
    """Ensures that require_claims validation works."""
    token = build_user_token(jti=jti)
    request = dmr_rf.get(
        '/whatever/',
        headers={
            'Authorization': f'Bearer {token}',
        },
    )

    response = _RequireClaimsController.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.headers == _expected_headers(response_code)
    assert response.status_code == response_code


_LEEWAY: Final = 2


@final
class _LeewayController(Controller[PydanticSerializer]):
    @modify(auth=[HeaderJWTSyncAuth(leeway=_LEEWAY)])
    def get(self) -> str:
        return 'authed'


@pytest.mark.django_db
@pytest.mark.freeze_time('02-11-2025 10:15:00')
@pytest.mark.parametrize(
    ('seconds', 'response_code'),
    [
        (_LEEWAY - 1, HTTPStatus.OK),
        (_LEEWAY, HTTPStatus.UNAUTHORIZED),
        (_LEEWAY + 1, HTTPStatus.UNAUTHORIZED),
    ],
)
def test_leeway_exp(
    dmr_rf: DMRRequestFactory,
    build_user_token: _TokenBuilder,
    freezer: FrozenDateTimeFactory,
    *,
    seconds: int,
    response_code: HTTPStatus,
) -> None:
    """Ensures that leeway time gap works."""
    token = build_user_token(exp=dt.datetime.now(dt.UTC))
    # Now, go forward into the future for several seconds:
    freezer.tick(delta=seconds)
    # From now on token is expired, let's check that leeway works:
    request = dmr_rf.get(
        '/whatever/',
        headers={
            'Authorization': f'Bearer {token}',
        },
    )

    response = _LeewayController.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.headers == _expected_headers(response_code)
    assert response.status_code == response_code


@final
class _CustomHeaderController(Controller[PydanticSerializer]):
    @modify(
        auth=[HeaderJWTAsyncAuth(auth_header='X-Api-Auth', auth_scheme='JWT')],
    )
    async def get(self) -> str:
        return 'authed'


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ('header', 'prefix', 'response_code'),
    [
        ('X-Api-Auth', 'JWT ', HTTPStatus.OK),
        ('X-Api-Auth', 'Bearer ', HTTPStatus.UNAUTHORIZED),
        ('Authorization', 'JWT ', HTTPStatus.UNAUTHORIZED),
        ('Authorization', 'Bearer ', HTTPStatus.UNAUTHORIZED),
    ],
)
async def test_custom_jwt_header(
    dmr_async_rf: DMRAsyncRequestFactory,
    build_user_token: _TokenBuilder,
    *,
    header: str,
    prefix: str,
    response_code: HTTPStatus,
) -> None:
    """Ensures that custom header works."""
    token = build_user_token()
    request = dmr_async_rf.get(
        '/whatever/',
        headers={
            header: prefix + token,
        },
    )

    response = await dmr_async_rf.wrap(
        _CustomHeaderController.as_view()(request),
    )

    assert isinstance(response, HttpResponse)
    assert response.headers == {'Content-Type': 'application/json'}
    assert response.status_code == response_code


@final
class _TokenTypeController(Controller[PydanticSerializer]):
    @modify(auth=[HeaderJWTSyncAuth()])
    def get(self) -> str:
        return 'authed'


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('token_type', 'response_code'),
    [
        ('access', HTTPStatus.OK),
        ('refresh', HTTPStatus.UNAUTHORIZED),
    ],
)
def test_jwt_token_type_validation(
    dmr_rf: DMRRequestFactory,
    build_user_token: _TokenBuilder,
    *,
    token_type: str,
    response_code: HTTPStatus,
) -> None:
    """Ensures that only access tokens can be used for authentication."""
    token = build_user_token(extras={'type': token_type})
    request = dmr_rf.get(
        '/whatever/',
        headers={
            'Authorization': f'Bearer {token}',
        },
    )

    response = _TokenTypeController.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.status_code == response_code
