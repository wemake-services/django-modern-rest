import json
from collections.abc import Callable
from http import HTTPStatus
from typing import Any, ClassVar, final

import pytest
from dirty_equals import IsInstance, IsOneOf, IsStr
from django.conf import LazySettings
from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpRequest, HttpResponse
from django.utils.functional import Promise
from inline_snapshot import snapshot
from typing_extensions import TypedDict, TypeForm

from dmr import APIError, Body, Controller, ResponseSpec, modify
from dmr.errors import ErrorType, format_error
from dmr.plugins.pydantic import PydanticSerializer
from dmr.security.django_session import DjangoSessionSyncAuth
from dmr.test import DMRRequestFactory

IsStrOrPromise = IsOneOf(IsStr(), IsInstance(Promise))


@final
class _ErrorDetail(TypedDict):
    message: str


@final
class _CustomErrorModel(TypedDict):
    error: list[_ErrorDetail]


class _CustomErrorMixin:
    error_model: ClassVar[TypeForm[Any]] = _CustomErrorModel

    def format_error(
        self,
        error: str | Exception,
        *,
        loc: str | list[str | int] | None = None,
        error_type: str | ErrorType | None = None,
    ) -> _CustomErrorModel:
        default = format_error(
            error,
            loc=loc,
            error_type=error_type,
        )
        return {
            'error': [
                {'message': detail['msg']} for detail in default['detail']
            ],
        }


@final
class _CustomErrorModelController(
    _CustomErrorMixin,
    Controller[PydanticSerializer],
):
    auth = (DjangoSessionSyncAuth(),)

    @modify(
        extra_responses=[
            ResponseSpec(
                return_type=_CustomErrorModel,
                status_code=HTTPStatus.PAYMENT_REQUIRED,
            ),
        ],
    )
    def post(self, parsed_body: Body[dict[str, str]]) -> str:
        raise APIError(
            self.format_error('test msg'),
            status_code=HTTPStatus.PAYMENT_REQUIRED,
        )


@pytest.mark.parametrize(
    'debug_mode',
    [True, False],
    ids=['debug_on', 'debug_off'],
)
def test_error_message_controller_customization(
    dmr_rf: DMRRequestFactory,
    fill_csrf: Callable[[HttpRequest], HttpRequest],
    settings: LazySettings,
    *,
    debug_mode: bool,
) -> None:
    """Ensures we can customize error message via controller."""
    settings.DEBUG = debug_mode
    metadata = _CustomErrorModelController.api_endpoints['POST'].metadata
    assert metadata.responses == snapshot({
        HTTPStatus.CREATED: ResponseSpec(
            return_type=str,
            status_code=HTTPStatus.CREATED,
        ),
        HTTPStatus.PAYMENT_REQUIRED: ResponseSpec(
            return_type=_CustomErrorModel,
            status_code=HTTPStatus.PAYMENT_REQUIRED,
        ),
        HTTPStatus.BAD_REQUEST: ResponseSpec(
            return_type=_CustomErrorModel,
            status_code=HTTPStatus.BAD_REQUEST,
            description=IsStrOrPromise,  # type: ignore[arg-type]
        ),
        HTTPStatus.NOT_ACCEPTABLE: ResponseSpec(
            return_type=_CustomErrorModel,
            status_code=HTTPStatus.NOT_ACCEPTABLE,
            description=IsStrOrPromise,  # type: ignore[arg-type]
        ),
        # From controller:
        HTTPStatus.UNAUTHORIZED: ResponseSpec(
            return_type=_CustomErrorModel,
            status_code=HTTPStatus.UNAUTHORIZED,
            description=IsStrOrPromise,  # type: ignore[arg-type]
        ),
        HTTPStatus.UNPROCESSABLE_ENTITY: ResponseSpec(
            return_type=_CustomErrorModel,
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            description=IsStrOrPromise,  # type: ignore[arg-type]
        ),
        HTTPStatus.FORBIDDEN: ResponseSpec(
            return_type=_CustomErrorModel,
            status_code=HTTPStatus.FORBIDDEN,
            description=IsStrOrPromise,  # type: ignore[arg-type]
        ),
    })

    request = dmr_rf.post('/whatever/', data={})
    fill_csrf(request)
    request.user = User()
    response = _CustomErrorModelController.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.PAYMENT_REQUIRED, response.content
    assert json.loads(response.content) == snapshot({
        'error': [{'message': 'test msg'}],
    })

    request = dmr_rf.post('/whatever/', data=[])
    fill_csrf(request)
    request.user = User()
    response = _CustomErrorModelController.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
    assert json.loads(response.content) == snapshot({
        'error': [{'message': 'Input should be a valid dictionary'}],
    })

    request = dmr_rf.post('/whatever/', data=[])
    request.user = User()
    response = _CustomErrorModelController.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.FORBIDDEN, response.content

    if settings.DEBUG:
        assert json.loads(response.content) == snapshot({
            'error': [{'message': 'CSRF Failed: CSRF cookie not set.'}],
        })
    else:
        assert json.loads(response.content) == snapshot({
            'error': [{'message': 'CSRF Failed.'}],
        })

    request = dmr_rf.post('/whatever/', data={})
    fill_csrf(request)
    request.user = AnonymousUser()
    response = _CustomErrorModelController.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.UNAUTHORIZED, response.content
    assert json.loads(response.content) == snapshot({
        'error': [{'message': 'Not authenticated'}],
    })
