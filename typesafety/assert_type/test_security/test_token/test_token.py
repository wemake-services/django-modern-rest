import datetime as dt
from typing import assert_type

from django.contrib.auth.models import AbstractBaseUser, User
from django.http import HttpRequest

from dmr.security.token import request_token
from dmr.security.token.app.models import Token
from dmr.security.token.token import TokenLikeAsync, TokenLikeSync


def accepts_token(token: Token, user: User) -> None:
    assert_type(token.user, AbstractBaseUser)
    token.user = User()
    assert_type(token.name, str)
    assert_type(token.token_hash, str)
    assert_type(token.expires_at, dt.datetime | None)
    assert_type(token.revoked_at, dt.datetime | None)
    assert_type(token.last_used_at, dt.datetime | None)
    assert_type(token.created_at, dt.datetime)
    assert_type(token.updated_at, dt.datetime)


def token_from_request(request: HttpRequest) -> None:
    assert_type(request_token(request), TokenLikeSync | None)
    assert_type(request_token(request, strict=True), TokenLikeSync)
    assert_type(request_token(request, sync=False), TokenLikeAsync | None)
    assert_type(request_token(request, sync=False, strict=True), TokenLikeAsync)
