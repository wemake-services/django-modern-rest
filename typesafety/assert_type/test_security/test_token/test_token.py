import datetime as dt
from typing import assert_type

from django.contrib.auth.models import AbstractBaseUser, User
from django.http import HttpRequest

from dmr.security.token import request_token
from dmr.security.token.app.models import Token
from dmr.security.token.token import TokenLikeAsync, TokenLikeSync

timestamp = '2022-01-01 10:10:30'


def accepts_token(token: Token, user: User, now: dt.datetime) -> None:
    assert_type(token.user, AbstractBaseUser)
    token.user = User()
    token.user = None  # type: ignore[assignment]  # ty: ignore[invalid-assignment]
    assert_type(token.name, str)
    assert_type(token.token_hash, str)
    assert_type(token.expires_at, dt.datetime | None)
    token.expires_at = None
    token.expires_at = now
    token.expires_at = timestamp
    assert_type(token.revoked_at, dt.datetime | None)
    assert_type(token.last_used_at, dt.datetime | None)
    assert_type(token.created_at, dt.datetime)
    token.created_at = now
    token.created_at = timestamp
    token.created_at = None  # type: ignore[assignment]  # ty: ignore[invalid-assignment]
    assert_type(token.updated_at, dt.datetime)


def token_from_request(request: HttpRequest) -> None:
    assert_type(request_token(request), TokenLikeSync | None)
    assert_type(request_token(request, strict=True), TokenLikeSync)
    assert_type(request_token(request, sync=False), TokenLikeAsync | None)
    assert_type(request_token(request, sync=False, strict=True), TokenLikeAsync)
