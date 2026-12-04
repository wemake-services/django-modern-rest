import enum
import inspect
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    NotRequired,
    TypeAlias,
    TypeVar,
    final,
    overload,
)

from django.http import HttpResponse
from django.utils.encoding import force_str
from typing_extensions import TypedDict

from dmr.exceptions import (
    BaseHttpError,
    BaseValidationError,
    DataRenderingError,
    InternalServerError,
    NotAcceptableError,
    NotAuthenticatedError,
    TooManyRequestsError,
)
from dmr.security.base import add_www_authenticate

if TYPE_CHECKING:
    from dmr.controller import Controller
    from dmr.endpoint import Endpoint
    from dmr.serializer import BaseSerializer


@final
@enum.unique
class ErrorType(enum.StrEnum):
    """
    Collection of all possible error types that we use in DMR.

    Attributes:
        value_error: Raised when we can't parse something.
        internal_error: Raised when internal error happens.
        not_allowed: Raised when using unsupported http method. 405 alias.
        security: Raised when security related error happens.
        ratelimit: Raised when ratelimit related error happens.
        user_msg: Raised for custom errors from users.
        not_found: Raised when we can't find controller.
        streaming: Happens when we stream events.

    """

    value_error = 'value_error'
    internal_error = 'internal_error'
    not_allowed = 'not_allowed'
    security = 'security'
    ratelimit = 'ratelimit'
    user_msg = 'user_msg'
    not_found = 'not_found'
    streaming = 'streaming'


class ErrorDetail(TypedDict):
    """Base schema for error details description."""

    msg: str
    """Text message of the error."""

    type: NotRequired[str]
    """Optional error type identifier."""

    loc: NotRequired[list[int | str]]
    """Optional location where this error happened."""


class ErrorModel(TypedDict):
    """
    Default error response schema.

    Can be customized.
    See :ref:`customizing-error-messages` for more details.
    """

    detail: list[ErrorDetail]
    """Wrapped collection of errors."""


def format_error(  # noqa: C901, WPS231
    error: str | Exception,
    *,
    loc: str | list[str | int] | None = None,
    error_type: str | ErrorType | None = None,
) -> ErrorModel:
    """
    Convert error to the common format.

    Default implementation.

    Args:
        error: A serialization exception like a validation error.
        loc: Location where this error happened.
            Like ``"headers"``, or ``"field_name"``,
            or ``["parsed_headers", "header_name"]``.
        error_type: Optional type of the error for extra metadata.

    Returns:
        Simple python object - exception converted to a common format.

    """
    # NOTE: keep this function in sync with `_default_handled_excs`
    from django.conf import settings  # noqa: PLC0415

    if isinstance(error, BaseValidationError):
        return {'detail': error.payload}

    if isinstance(
        error,
        (
            NotAcceptableError,
            NotAuthenticatedError,
            TooManyRequestsError,
        ),
    ):
        error_type = getattr(error, 'error_type', ErrorType.value_error)
        error = str(error.args[0])

    if isinstance(error, str):
        msg: ErrorDetail = {'msg': error}
        if loc is not None:
            msg.update({'loc': loc if isinstance(loc, list) else [loc]})
        if error_type is not None:
            msg.update({'type': str(error_type)})
        return {'detail': [msg]}

    if isinstance(error, (InternalServerError, DataRenderingError)):
        return {
            'detail': [
                {
                    'msg': (
                        str(error)
                        if settings.DEBUG
                        else force_str(error.default_message)
                    ),
                    # TODO: use `internal_error` as a type?
                },
            ],
        }

    raise NotImplementedError(
        f'Cannot format error {error!r} of type {type(error)} safely',
    )


#: Error handler type for sync callbacks.
SyncErrorHandler: TypeAlias = Callable[
    ['Endpoint', 'Controller[BaseSerializer]', Exception],  # noqa: WPS226
    HttpResponse,
]

#: Error handler type for async callbacks.
AsyncErrorHandler: TypeAlias = Callable[
    ['Endpoint', 'Controller[BaseSerializer]', Exception],
    Awaitable[HttpResponse],
]


_MethodSyncHandler: TypeAlias = Callable[
    # This is not `Any`, this a `Controller[BaseSerializer]` instance,
    # but mypy can't do better:
    [Any, 'Endpoint', 'Controller[Any]', Exception],
    HttpResponse,
]

_MethodAsyncHandler: TypeAlias = Callable[
    # This is not `Any`, this a `Controller[BaseSerializer]` instance,
    # but mypy can't do better:
    [Any, 'Endpoint', 'Controller[Any]', Exception],
    Awaitable[HttpResponse],
]


@overload
def wrap_handler(method: _MethodSyncHandler) -> SyncErrorHandler: ...


@overload
def wrap_handler(method: _MethodAsyncHandler) -> AsyncErrorHandler: ...


def wrap_handler(
    method: _MethodSyncHandler | _MethodAsyncHandler,
) -> SyncErrorHandler | AsyncErrorHandler:
    """
    Utility function to wrap controller methods.

    It is used to wrap an existing controller method
    and pass it as ``error_handler=`` argument to an endpoint.
    """
    if inspect.iscoroutinefunction(method):

        @wraps(method)
        async def decorator(  # pyright: ignore[reportRedeclaration]
            endpoint: 'Endpoint',
            controller: 'Controller[BaseSerializer]',
            exc: Exception,
        ) -> HttpResponse:
            return await method(  # type: ignore[no-any-return]
                controller,
                endpoint,
                controller,
                exc,
            )

    else:

        @wraps(method)
        def decorator(
            endpoint: 'Endpoint',
            controller: 'Controller[BaseSerializer]',
            exc: Exception,
        ) -> HttpResponse:
            return method(  # type: ignore[return-value]
                controller,
                endpoint,
                controller,
                exc,
            )

    return decorator


# NOTE: keep this tuple in sync with `format_error()`
_default_handled_excs: Final = (
    NotAuthenticatedError,
    NotAcceptableError,
    BaseValidationError,
    InternalServerError,
    DataRenderingError,
    TooManyRequestsError,
)


def global_error_handler(
    endpoint: 'Endpoint',
    controller: 'Controller[BaseSerializer]',
    exc: Exception,
) -> HttpResponse:
    """
    Global error handler for all cases.

    It is the last item in the chain that we try:

    1. Per endpoint configuration via
       :meth:`~dmr.endpoint.Endpoint.handle_error`
       and :meth:`~dmr.endpoint.Endpoint.handle_async_error`
       methods
    2. Per controller handlers
    3. This global handler, specified via the configuration

    If some exception cannot be handled, it is just reraised.

    Args:
        endpoint: Endpoint where error happened.
        controller: Controller instance that *endpoint* belongs to.
        exc: Exception instance that happened.

    Returns:
        :class:`~django.http.HttpResponse` with proper response for this error.
        Or raise *exc* back.

    Here's an example that will produce
    ``{'detail': [{'msg': 'inf', 'type': 'user_msg'}]}``
    for any :exc:`ZeroDivisionError` in your application:

    .. code:: python

       >>> from http import HTTPStatus
       >>> from django.http import HttpResponse
       >>> from dmr.controller import Controller
       >>> from dmr.endpoint import Endpoint
       >>> from dmr.errors import global_error_handler, ErrorType

       >>> def custom_error_handler(
       ...     controller: Controller,
       ...     endpoint: Endpoint,
       ...     exc: Exception,
       ... ) -> HttpResponse:
       ...     if isinstance(exc, ZeroDivisionError):
       ...         return controller.to_error(
       ...             controller.format_error(
       ...                 'inf',
       ...                 error_type=ErrorType.user_msg,
       ...             ),
       ...             status_code=HTTPStatus.NOT_IMPLEMENTED,
       ...         )
       ...     # Call the original handler to handle default errors:
       ...     return global_error_handler(controller, endpoint, exc)

       >>> # And then in your settings file:
       >>> DMR_SETTINGS = {
       ...     # Object `custom_error_handler` will also work:
       ...     'global_error_handler': 'path.to.custom_error_handler',
       ... }

    .. warning::

        Make sure you always call original ``global_error_handler``
        in the very end. Unless, you want to disable original error handling.

    """
    if isinstance(exc, NotAuthenticatedError):
        # :rfc:`9110#section-15.5.2` wants every `401` to say
        # how to authenticate. Replace this handler to change or drop it.
        add_www_authenticate(exc, endpoint.metadata.auth)
    if isinstance(exc, _default_handled_excs):
        return controller.to_error(
            controller.format_error(exc),
            status_code=exc.status_code,
            headers=getattr(exc, 'headers', None),
            cookies=getattr(exc, 'cookies', None),
            renderer=getattr(exc, 'renderer', None),
        )
    raise  # noqa: PLE0704


_HttpErrorT = TypeVar('_HttpErrorT', bound=BaseHttpError)


def global_resolve_error(exc: type[_HttpErrorT]) -> type[_HttpErrorT]:
    """
    Resolves exception type from the global settings.

    .. versionadded:: 0.18.0
    """
    # circular import:
    from dmr.settings import Settings, resolve_setting  # noqa: PLC0415

    return resolve_setting(  # type: ignore[no-any-return]
        Settings.global_error_context,
    ).get(exc, exc)


_ExceptionT = TypeVar('_ExceptionT', bound=Exception)


def maybe_replace_error_from_context(
    controller: 'Controller[BaseSerializer]',
    exc: _ExceptionT,
) -> _ExceptionT:
    """
    Maybe changes the error type and copies all other parts to the new type.

    .. important::

        All subclasses of :exc:`dmr.exceptions.BaseHttpError` must accept
        and store the same :attr:`~BaseException.args`, which we use
        to send to the exception constructor to change the type.

    .. versionadded:: 0.18.0
    """
    exc_type = type(exc)
    if not issubclass(exc_type, BaseHttpError):
        return exc  # not something we can change and handle
    new_exc_type = controller.resolve_error(exc_type)
    if exc_type is new_exc_type:
        return exc  # was not changed
    return new_exc_type(*exc.args)  # pyrefly: ignore[bad-return]
