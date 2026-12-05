from collections.abc import Mapping
from http import HTTPStatus
from typing import TYPE_CHECKING, ClassVar, Self, final

from django.utils.translation import gettext_lazy as _

from dmr.internal.enums import ErrorType
from dmr.internal.types import StrOrPromise

if TYPE_CHECKING:
    from dmr.cookies import NewCookie
    from dmr.errors import ErrorDetail


# Regular exceptions:


@final
class UnsolvableAnnotationsError(Exception):
    """
    Raised when we can't solve function's annotations using ``get_type_hints``.

    Only raised when there are no other options.
    """


@final
class EndpointMetadataError(Exception):
    """Raised when user didn't specify some required endpoint metadata."""


# HTTP errors:


class BaseHttpError(Exception):
    """
    Base class for all exceptions that we handle to be HTTP responses.

    Do not create direct subclasses for this type.
    One must use :exc:`BaseDetailedHttpError`
    or :exc:`BaseValidationError` instead for subtypes.

    .. important::

        Make sure that constructor parameters and :attr:`~BaseException.args`
        do match. Because we use them to change the type
        if :data:`dmr.settings.Settings.global_error_context` is configured.

    .. versionadded:: 0.18.0
    """

    status_code: ClassVar[HTTPStatus]
    description: ClassVar[StrOrPromise]


class BaseDetailedHttpError(BaseHttpError):
    """
    Provides a common constructor for errors that propagate to the top.

    .. versionadded:: 0.18.0
    """

    default_message: ClassVar[StrOrPromise]
    default_error_type: ClassVar[ErrorType | None] = None

    def __init__(
        self,
        msg: StrOrPromise | None = None,
        # It is important for these parameters to be named-or-positional,
        # because we use `*exc.args` to change the error type
        # with `error_context` feature:
        headers: Mapping[str, str] | None = None,
        cookies: Mapping[str, 'NewCookie'] | None = None,
        error_type: ErrorType | None = None,
    ) -> None:
        """Provides default error message."""
        self.msg = msg or self.default_message
        self.headers = headers
        self.cookies = cookies
        self.error_type = error_type or self.default_error_type
        super().__init__(
            # Order here must match the constructor:
            self.msg,
            self.headers,
            self.cookies,
            self.error_type,
        )


class InternalServerError(BaseDetailedHttpError):
    """
    Indicates that something is broken on our side.

    If ``settings.DEBUG`` is enabled, we share the details: what has happened.
    If it is disabled, we just show a generic message.

    .. versionchanged:: 0.18.0
        Can now add *headers*, *cookies*, and *error_type* parameters,
        when creating a new exception instance.

    """

    status_code = HTTPStatus.INTERNAL_SERVER_ERROR
    description: ClassVar[StrOrPromise] = _(
        'Raised when internal error happens',
    )
    default_message: ClassVar[StrOrPromise] = _('Internal server error')
    default_error_type = ErrorType.internal_error


class NotFoundError(BaseDetailedHttpError):
    """
    Raised when a page is not found.

    It is mostly needed to setup the status code and spec description.
    You can freely use this type
    or :exc:`dmr.response.APIError` type for ``404``.

    .. versionadded:: 0.18.0
    """

    status_code = HTTPStatus.NOT_FOUND
    description: ClassVar[StrOrPromise] = _('Raised when path does not exist')
    default_message: ClassVar[StrOrPromise] = _('Page not found')
    default_error_type = ErrorType.not_found


class NotAcceptableError(BaseDetailedHttpError):
    """
    Raised when client provides wrong ``Accept`` header.

    .. versionchanged:: 0.18.0
        Can now add *headers*, *cookies*, and *error_type* parameters,
        when creating a new exception instance.

    """

    status_code = HTTPStatus.NOT_ACCEPTABLE
    description: ClassVar[StrOrPromise] = _(
        'Raised when provided `Accept` header cannot be satisfied',
    )
    default_message: ClassVar[StrOrPromise] = _('Not acceptable')
    default_error_type = ErrorType.value_error


class NotAuthenticatedError(BaseDetailedHttpError):
    """
    Raised when we fail to authenticate a user.

    .. versionchanged:: 0.18.0
        Can now add *headers*, *cookies*, and *error_type* parameters,
        when creating a new exception instance.

    """

    status_code = HTTPStatus.UNAUTHORIZED
    description: ClassVar[StrOrPromise] = _(
        'Raised when auth was not successful',
    )
    default_message: ClassVar[StrOrPromise] = _('Not authenticated')
    default_error_type = ErrorType.security


class TooManyRequestsError(BaseDetailedHttpError):
    """
    Raised when user fails the throttling check.

    .. versionchanged:: 0.18.0
        Can now add *headers*, *cookies*, and *error_type* parameters,
        when creating a new exception instance.

    """

    status_code = HTTPStatus.TOO_MANY_REQUESTS
    description: ClassVar[StrOrPromise] = _(
        'Raised when throttling rate was hit',
    )
    default_message: ClassVar[StrOrPromise] = _('Too many requests')
    default_error_type = ErrorType.ratelimit


class CSRFError(BaseDetailedHttpError):
    """
    Raised CSRF check fails.

    .. versionadded:: 0.18.0
    """

    status_code = HTTPStatus.FORBIDDEN
    description: ClassVar[StrOrPromise] = _('Raised when CSRF check fails')
    default_message: ClassVar[StrOrPromise] = _('CSRF Failed.')


class BaseValidationError(BaseHttpError):
    """
    Base class for validation errors.

    .. versionchanged:: 0.18.0
        It use to be named ``ValidationError`` before.
        It is not split into :exc:`RequestError`
        and :exc:`ResponseError`.
        Can no longer customize the status code on the instance.

    """

    def __init__(
        self,
        payload: list['ErrorDetail'],
        # It is important for these parameters to be named-or-positional,
        # because we use `*exc.args` to change the error type
        # with `error_context` feature:
        headers: Mapping[str, str] | None = None,
        cookies: Mapping[str, 'NewCookie'] | None = None,
    ) -> None:
        """Set required status code attribute."""
        # No empty items are allowed:
        assert payload  # noqa: S101
        self.payload = payload
        self.headers = headers
        self.cookies = cookies
        super().__init__(self.payload, self.headers, self.cookies)

    @classmethod
    def from_msg(cls, msg: StrOrPromise) -> Self:
        """
        Create a validation error from a single :class:`str` message.

        .. versionadded:: 0.18.0
        """
        # circular import:
        from dmr.errors import ErrorDetail  # noqa: PLC0415

        return cls([ErrorDetail(msg=str(msg), type=ErrorType.value_error)])


class RequestError(BaseValidationError):
    """
    Raised when we cannot properly validate response model.

    It should be only raised when serializer raise
    its internal validation error.

    It is an universal way of handling validation errors
    from different serializers.

    .. versionadded:: 0.18.0
    """

    status_code = HTTPStatus.BAD_REQUEST
    description: ClassVar[StrOrPromise] = _(
        'Raised when request components cannot be parsed',
    )


class ResponseError(BaseValidationError):
    """
    Raised when we cannot properly validate response model.

    It should be only raised when serializer raise
    its internal validation error.

    It is an universal way of handling validation errors
    from different serializers.

    .. versionadded:: 0.18.0
    """

    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    description: ClassVar[StrOrPromise] = _(
        'Raised when returned response does not match the response schema',
    )
