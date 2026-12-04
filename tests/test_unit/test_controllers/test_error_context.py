import json
from http import HTTPStatus
from typing import Any, ClassVar, Final, Self, final

import pydantic
import pytest
from django.conf import LazySettings
from django.http import HttpResponse
from freezegun.api import FrozenDateTimeFactory
from typing_extensions import override

from dmr import Body, Controller, Query, modify
from dmr.controller import ErrorContext
from dmr.endpoint import Endpoint
from dmr.errors import (
    global_error_handler,
    global_resolve_error,
    maybe_replace_error_from_context,
    wrap_handler,
)
from dmr.exceptions import (  # noqa: WPS235
    DataRenderingError,
    EndpointMetadataError,
    InternalServerError,
    NotAcceptableError,
    NotAuthenticatedError,
    RequestSerializationError,
    RequestValidationError,
    ResponseValidationError,
    TooManyRequestsError,
)
from dmr.plugins.pydantic import PydanticSerializer
from dmr.security.http import HttpBasicAsyncAuth, HttpBasicSyncAuth
from dmr.serializer import BaseSerializer
from dmr.settings import Settings
from dmr.test import DMRAsyncRequestFactory, DMRRequestFactory
from dmr.throttling import Rate, SyncThrottle
from dmr.throttling.backends import SyncDjangoCache
from dmr.types import EMPTY
from dmr.validation import SettingsValidator

# All exception types that can be customized via ``error_context`` by default.
_CUSTOMIZABLE_ERRORS: Final = (
    RequestSerializationError,
    NotAuthenticatedError,
    NotAcceptableError,
    RequestValidationError,
    ResponseValidationError,
    InternalServerError,
    DataRenderingError,
    TooManyRequestsError,
)


@final
class _CustomAuthError(NotAuthenticatedError):
    status_code = HTTPStatus.IM_A_TEAPOT


@final
class _CustomThrottlingError(TooManyRequestsError):
    status_code = HTTPStatus.FORBIDDEN


@final
class _CustomNotAcceptableError(NotAcceptableError):
    status_code = HTTPStatus.BAD_REQUEST


@final
class _CustomSerializationError(RequestSerializationError):
    status_code = HTTPStatus.CONFLICT


@final
class _CustomRequestValidationError(RequestValidationError):
    # NOTE: request validation errors share the schema item
    # of `RequestSerializationError`, so both must resolve
    # to the same status code:
    status_code = HTTPStatus.CONFLICT


@final
class _CustomResponseValidationError(ResponseValidationError):
    status_code = HTTPStatus.BAD_GATEWAY


@final
class _CustomInternalError(InternalServerError):
    status_code = HTTPStatus.NOT_IMPLEMENTED


@final
class _CustomRenderingError(DataRenderingError):
    status_code = HTTPStatus.NOT_IMPLEMENTED


@final
class _SettingsAuthError(NotAuthenticatedError):
    """Error type to be used on the settings level."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE


@final
class _SettingsThrottlingError(TooManyRequestsError):
    """Error type to be used on the settings level."""

    status_code = HTTPStatus.PAYMENT_REQUIRED


@final
class _CustomValueError(Exception):
    """Not a `BaseHttpError` subclass, can't be used in `error_context`."""


@final
class _AllowAllSyncAuth(HttpBasicSyncAuth):
    @override
    def authenticate(
        self,
        endpoint: Endpoint,
        controller: Controller[BaseSerializer],
        username: str,
        password: str,
    ) -> Self | None:
        return self


@final
class _DenyAllSyncAuth(HttpBasicSyncAuth):
    @override
    def authenticate(  # noqa: WPS324
        self,
        endpoint: Endpoint,
        controller: Controller[BaseSerializer],
        username: str,
        password: str,
    ) -> Self | None:
        return None  # noqa: WPS324


@final
class _DenyAllAsyncAuth(HttpBasicAsyncAuth):
    @override
    async def authenticate(  # noqa: WPS324
        self,
        endpoint: Endpoint,
        controller: Controller[BaseSerializer],
        username: str,
        password: str,
    ) -> Self | None:
        return None  # noqa: WPS324


@final
class _BodyModel(pydantic.BaseModel):
    age: int


_FULL_ERROR_CONTEXT: Final[ErrorContext] = {  # noqa: WPS407
    NotAuthenticatedError: _CustomAuthError,
    TooManyRequestsError: _CustomThrottlingError,
    NotAcceptableError: _CustomNotAcceptableError,
    RequestSerializationError: _CustomSerializationError,
    RequestValidationError: _CustomRequestValidationError,
    ResponseValidationError: _CustomResponseValidationError,
    InternalServerError: _CustomInternalError,
    DataRenderingError: _CustomRenderingError,
}
_BASIC_CREDENTIALS: Final = 'Basic dTpw'


def _full_controller(
    context: 'ErrorContext | EMPTY',
) -> type[Controller[PydanticSerializer]]:
    """Builds a controller with auth, throttling, and parsed components."""

    class _Controller(Controller[PydanticSerializer]):
        error_context: ClassVar[Any] = context
        auth = (_DenyAllSyncAuth(),)
        throttling = (
            SyncThrottle(
                1,
                Rate.second,
                backend=SyncDjangoCache(allow_unsafe_cache=True),
            ),
        )

        def post(
            self,
            parsed_body: Body[_BodyModel],
            parsed_query: Query[int],
        ) -> str:
            return 'ok'

    return _Controller


def test_default_schema_items() -> None:
    """Ensures all customizable errors produce default schema items."""
    controller = _full_controller(EMPTY)
    responses = controller.api_endpoints['POST'].metadata.responses
    assert responses.keys() == {
        HTTPStatus.CREATED,
        HTTPStatus.BAD_REQUEST,
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.NOT_ACCEPTABLE,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
    }
    for status_code, spec in responses.items():
        if status_code != HTTPStatus.CREATED:
            assert spec.return_type is controller.error_model


def test_schema_items_from_controller_context() -> None:
    """Ensures per-controller `error_context` changes all schema items."""
    controller = _full_controller(_FULL_ERROR_CONTEXT)
    responses = controller.api_endpoints['POST'].metadata.responses
    assert responses.keys() == {
        HTTPStatus.CREATED,
        _CustomAuthError.status_code,
        _CustomThrottlingError.status_code,
        _CustomNotAcceptableError.status_code,
        _CustomSerializationError.status_code,
        _CustomResponseValidationError.status_code,
    }
    # `RequestValidationError` does not have its own schema item,
    # it shares the one from `RequestSerializationError`,
    # that's why both of them must resolve to the same status code:
    assert (
        _CustomRequestValidationError.status_code
        == _CustomSerializationError.status_code
    )


def test_schema_items_from_settings_context(
    settings: LazySettings,
) -> None:
    """Ensures `global_error_context` setting changes schema items."""
    settings.DMR_SETTINGS = {
        Settings.global_error_context: {
            NotAuthenticatedError: _SettingsAuthError,
        },
    }
    controller = _full_controller(EMPTY)
    responses = controller.api_endpoints['POST'].metadata.responses
    assert _SettingsAuthError.status_code in responses
    assert HTTPStatus.UNAUTHORIZED not in responses
    # All other items keep their default status codes:
    assert HTTPStatus.TOO_MANY_REQUESTS in responses


def test_controller_context_overrides_settings(
    settings: LazySettings,
) -> None:
    """Ensures per-controller `error_context` fully replaces the settings."""
    settings.DMR_SETTINGS = {
        Settings.global_error_context: {
            NotAuthenticatedError: _SettingsAuthError,
            TooManyRequestsError: _SettingsThrottlingError,
        },
    }
    controller = _full_controller({
        NotAuthenticatedError: _CustomAuthError,
    })
    responses = controller.api_endpoints['POST'].metadata.responses
    # Controller-level value wins:
    assert _CustomAuthError.status_code in responses
    assert _SettingsAuthError.status_code not in responses
    # Settings are not merged, they are ignored completely:
    assert _SettingsThrottlingError.status_code not in responses
    assert HTTPStatus.TOO_MANY_REQUESTS in responses


def test_empty_context_dict_disables_settings(
    settings: LazySettings,
) -> None:
    """Ensures that even an empty `error_context` dict disables settings."""
    settings.DMR_SETTINGS = {
        Settings.global_error_context: {
            NotAuthenticatedError: _SettingsAuthError,
        },
    }
    controller = _full_controller({})
    responses = controller.api_endpoints['POST'].metadata.responses
    assert HTTPStatus.UNAUTHORIZED in responses
    assert _SettingsAuthError.status_code not in responses


def test_error_context_is_inherited() -> None:
    """Ensures that `error_context` is inherited by subclasses."""

    class _Base(Controller[PydanticSerializer]):
        error_context = {
            NotAuthenticatedError: _CustomAuthError,
        }

        def get(self) -> str:
            raise NotImplementedError

    class _Subclass(_Base):
        """Empty subclass that inherits everything."""

    assert _Subclass.resolve_error(NotAuthenticatedError) is _CustomAuthError


def test_resolve_error_controller_level() -> None:
    """Ensures `resolve_error` hits and misses on the controller level."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            NotAuthenticatedError: _CustomAuthError,
        }

        def get(self) -> str:
            raise NotImplementedError

    assert _Controller.resolve_error(NotAuthenticatedError) is _CustomAuthError
    assert (
        _Controller.resolve_error(TooManyRequestsError) is TooManyRequestsError
    )


def test_resolve_error_falls_back_to_settings(
    settings: LazySettings,
) -> None:
    """Ensures `resolve_error` uses settings when `error_context` is `EMPTY`."""
    settings.DMR_SETTINGS = {
        Settings.global_error_context: {
            NotAuthenticatedError: _SettingsAuthError,
        },
    }

    class _Controller(Controller[PydanticSerializer]):
        def get(self) -> str:
            raise NotImplementedError

    assert (
        _Controller.resolve_error(NotAuthenticatedError) is _SettingsAuthError
    )
    assert (
        _Controller.resolve_error(TooManyRequestsError) is TooManyRequestsError
    )


def test_global_resolve_error(settings: LazySettings) -> None:
    """Ensures `global_resolve_error` hits and misses on the settings level."""
    settings.DMR_SETTINGS = {
        Settings.global_error_context: {
            NotAuthenticatedError: _SettingsAuthError,
        },
    }
    assert global_resolve_error(NotAuthenticatedError) is _SettingsAuthError
    assert global_resolve_error(TooManyRequestsError) is TooManyRequestsError


def test_global_resolve_error_defaults(dmr_clean_settings: None) -> None:
    """Ensures `global_resolve_error` resolves to the same types by default."""
    for exc_type in _CUSTOMIZABLE_ERRORS:
        assert global_resolve_error(exc_type) is exc_type


# `maybe_replace_error_from_context` unit tests:
def test_maybe_replace_copies_all_parts() -> None:
    """Ensures that all exception parts are copied to the new type."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            TooManyRequestsError: _CustomThrottlingError,
        }

        def get(self) -> str:
            raise NotImplementedError

    exc = TooManyRequestsError('slow down', headers={'Retry-After': '1'})
    replaced = maybe_replace_error_from_context(_Controller(), exc)
    assert type(replaced) is _CustomThrottlingError  # noqa: WPS516
    assert replaced is not exc
    assert replaced.args == exc.args
    assert replaced.msg == exc.msg
    assert replaced.headers == exc.headers
    assert replaced.error_type == exc.error_type


def test_maybe_replace_copies_validation_payload() -> None:
    """Ensures that `BaseValidationError` payload is copied to the new type."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            RequestValidationError: _CustomRequestValidationError,
        }

        def get(self) -> str:
            raise NotImplementedError

    exc = RequestValidationError([{'msg': 'wrong'}])
    replaced = maybe_replace_error_from_context(_Controller(), exc)
    assert type(replaced) is _CustomRequestValidationError  # noqa: WPS516
    assert replaced.payload == exc.payload


def test_maybe_replace_returns_same_on_miss() -> None:
    """Ensures that unmapped types are returned as-is."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            NotAuthenticatedError: _CustomAuthError,
        }

        def get(self) -> str:
            raise NotImplementedError

    exc = TooManyRequestsError('slow down')
    assert maybe_replace_error_from_context(_Controller(), exc) is exc


def test_maybe_replace_ignores_non_http_errors() -> None:
    """Ensures that non-`BaseHttpError` types are returned as-is."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            # Even explicit mappings of non-http errors are ignored:
            ValueError: _CustomValueError,  # type: ignore[dict-item]
        }

        def get(self) -> str:
            raise NotImplementedError

    exc = ValueError('original')
    assert maybe_replace_error_from_context(_Controller(), exc) is exc


def test_all_levels_receive_customized_error(
    dmr_rf: DMRRequestFactory,
    settings: LazySettings,
) -> None:
    """Ensures endpoint, controller, and global levels see the new type."""
    seen: dict[str, type[Exception]] = {}

    def global_handler(
        endpoint: Endpoint,
        controller: Controller[BaseSerializer],
        exc: Exception,
    ) -> HttpResponse:
        seen['global'] = type(exc)
        return global_error_handler(endpoint, controller, exc)

    settings.DMR_SETTINGS = {
        Settings.global_error_handler: global_handler,
    }

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            NotAuthenticatedError: _CustomAuthError,
        }
        auth = (_DenyAllSyncAuth(),)

        def endpoint_handler(
            self,
            endpoint: Endpoint,
            controller: Controller[BaseSerializer],
            exc: Exception,
        ) -> HttpResponse:
            seen['endpoint'] = type(exc)
            raise exc

        @modify(error_handler=wrap_handler(endpoint_handler))
        def get(self) -> str:
            return 'ok'

        @override
        def handle_error(
            self,
            endpoint: Endpoint,
            controller: Controller[BaseSerializer],
            exc: Exception,
        ) -> HttpResponse:
            seen['controller'] = type(exc)
            raise exc

    request = dmr_rf.get('/whatever/')
    response = _Controller.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.IM_A_TEAPOT, response.content
    assert seen == {
        'endpoint': _CustomAuthError,
        'controller': _CustomAuthError,
        'global': _CustomAuthError,
    }


@pytest.mark.asyncio
async def test_async_levels_receive_customized_error(
    dmr_async_rf: DMRAsyncRequestFactory,
    settings: LazySettings,
) -> None:
    """Ensures async endpoint, controller, and global levels see new type."""
    seen: dict[str, type[Exception]] = {}

    def global_handler(
        endpoint: Endpoint,
        controller: Controller[BaseSerializer],
        exc: Exception,
    ) -> HttpResponse:
        seen['global'] = type(exc)
        return global_error_handler(endpoint, controller, exc)

    settings.DMR_SETTINGS = {
        Settings.global_error_handler: global_handler,
    }

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            NotAuthenticatedError: _CustomAuthError,
        }
        auth = (_DenyAllAsyncAuth(),)

        async def endpoint_handler(
            self,
            endpoint: Endpoint,
            controller: Controller[BaseSerializer],
            exc: Exception,
        ) -> HttpResponse:
            seen['endpoint'] = type(exc)
            raise exc

        @modify(error_handler=wrap_handler(endpoint_handler))
        async def get(self) -> str:
            return 'ok'

        @override
        async def handle_async_error(
            self,
            endpoint: Endpoint,
            controller: Controller[BaseSerializer],
            exc: Exception,
        ) -> HttpResponse:
            seen['controller'] = type(exc)
            raise exc

    request = dmr_async_rf.get('/whatever/')
    response = await dmr_async_rf.wrap(_Controller.as_view()(request))
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.IM_A_TEAPOT, response.content
    assert seen == {
        'endpoint': _CustomAuthError,
        'controller': _CustomAuthError,
        'global': _CustomAuthError,
    }


def test_runtime_auth_error_is_customized(dmr_rf: DMRRequestFactory) -> None:
    """Ensures that `NotAuthenticatedError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            NotAuthenticatedError: _CustomAuthError,
        }
        auth = (_DenyAllSyncAuth(),)

        def get(self) -> str:
            return 'ok'

    request = dmr_rf.get('/whatever/')
    response = _Controller.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.IM_A_TEAPOT, response.content
    assert json.loads(response.content) == {
        'detail': [{'msg': 'Not authenticated', 'type': 'security'}],
    }
    # The auth challenge survives the type replacement:
    assert 'WWW-Authenticate' in response.headers


def test_runtime_throttling_error_is_customized(
    dmr_rf: DMRRequestFactory,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Ensures that `TooManyRequestsError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            TooManyRequestsError: _CustomThrottlingError,
        }
        auth = (_AllowAllSyncAuth(),)
        throttling = (
            SyncThrottle(
                1,
                Rate.second,
                backend=SyncDjangoCache(allow_unsafe_cache=True),
            ),
        )

        def get(self) -> str:
            return 'ok'

    request = dmr_rf.get(
        '/whatever/',
        headers={'Authorization': _BASIC_CREDENTIALS},
    )
    first_response = _Controller.as_view()(request)
    assert isinstance(first_response, HttpResponse)
    assert first_response.status_code == HTTPStatus.OK, first_response.content
    second_response = _Controller.as_view()(request)
    assert isinstance(second_response, HttpResponse)
    assert second_response.status_code == HTTPStatus.FORBIDDEN, (
        second_response.content
    )
    assert json.loads(second_response.content) == {
        'detail': [{'msg': 'Too many requests', 'type': 'ratelimit'}],
    }
    # Throttling headers survive the type replacement:
    assert 'Retry-After' in second_response.headers


def test_runtime_not_acceptable_is_customized(
    dmr_rf: DMRRequestFactory,
) -> None:
    """Ensures that `NotAcceptableError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            NotAcceptableError: _CustomNotAcceptableError,
        }

        def get(self) -> str:
            return 'ok'

    request = dmr_rf.get('/whatever/', headers={'Accept': 'wrong'})
    response = _Controller.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.BAD_REQUEST, response.content
    assert 'Cannot serialize response body' in response.content.decode()


def test_runtime_serialization_is_customized(
    dmr_rf: DMRRequestFactory,
) -> None:
    """Ensures that `RequestSerializationError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            RequestSerializationError: _CustomSerializationError,
            RequestValidationError: _CustomRequestValidationError,
        }

        def post(self, parsed_body: Body[_BodyModel]) -> str:
            return 'ok'

    request = dmr_rf.post(
        '/whatever/',
        data='{',
        content_type='application/json',
    )

    response = _Controller.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.CONFLICT, response.content


def test_runtime_body_validation_is_customized(
    dmr_rf: DMRRequestFactory,
) -> None:
    """Ensures that `RequestValidationError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            RequestSerializationError: _CustomSerializationError,
            RequestValidationError: _CustomRequestValidationError,
        }

        def post(self, parsed_body: Body[_BodyModel]) -> str:
            return 'ok'

    request = dmr_rf.post(
        '/whatever/',
        data=json.dumps({'age': 'not a number'}),
        content_type='application/json',
    )
    response = _Controller.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.CONFLICT, response.content


def test_runtime_response_is_customized(
    dmr_rf: DMRRequestFactory,
) -> None:
    """Ensures that `ResponseValidationError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            ResponseValidationError: _CustomResponseValidationError,
        }

        def get(self) -> str:
            return 1  # type: ignore[return-value]

    request = dmr_rf.get('/whatever/')
    response = _Controller.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.content


def test_runtime_settings_error_context(
    dmr_rf: DMRRequestFactory,
    settings: LazySettings,
) -> None:
    """Ensures that settings-level context replaces errors in runtime."""
    settings.DMR_SETTINGS = {
        Settings.global_error_context: {
            NotAuthenticatedError: _CustomAuthError,
        },
    }

    class _Controller(Controller[PydanticSerializer]):
        auth = (_DenyAllSyncAuth(),)

        def get(self) -> str:
            return 'ok'

    request = dmr_rf.get('/whatever/')
    response = _Controller.as_view()(request)
    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.IM_A_TEAPOT, response.content


def test_value_error_cannot_be_customized(dmr_rf: DMRRequestFactory) -> None:
    """Ensures non-`BaseHttpError` types can't be customized in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        error_context = {
            ValueError: _CustomValueError,  # type: ignore[dict-item]
        }

        def get(self) -> str:
            raise ValueError('original')

    request = dmr_rf.get('/whatever/')
    with pytest.raises(ValueError, match='original'):
        _Controller.as_view()(request)
