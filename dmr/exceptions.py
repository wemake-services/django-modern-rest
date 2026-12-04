from http import HTTPStatus
from typing import TYPE_CHECKING, ClassVar, Self, final

from django.utils.translation import gettext_lazy as _

from dmr.internal.types import StrOrPromise

if TYPE_CHECKING:
    from dmr.errors import ErrorDetail, ErrorType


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

    .. important::

        Make sure that constructor parameters and :attr:`~BaseException.args`
        do match. Because we use them to change the type
        if :data:`dmr.settings.Settings.global_error_context` is configured.

    .. versionadded:: 0.18.0
    """

    status_code: ClassVar[HTTPStatus]
    description: ClassVar[StrOrPromise]


class DataRenderingError(BaseHttpError):  # TODO: remove?
    """Raised when output data cannot be properly renderer."""

    default_message: ClassVar[StrOrPromise] = _(
        'Response data rendering failed',
    )
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR


class InternalServerError(BaseHttpError):
    """
    Indicates that something is broken on our side.

    If ``settings.DEBUG`` is enabled, we share the details: what has happened.
    If it is disabled, we just show a generic message.
    """

    default_message: ClassVar[StrOrPromise] = _('Internal server error')
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR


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
    ) -> None:
        """Set required status code attribute."""
        # No empty items are allowed:
        assert payload  # noqa: S101
        self.payload = payload
        super().__init__(self.payload)

    @classmethod
    def from_msg(cls, msg: StrOrPromise) -> Self:
        """
        Create a validation error from a single :class:`str` message.

        .. versionadded:: 0.18.0
        """
        # circular import:
        from dmr.errors import ErrorDetail, ErrorType  # noqa: PLC0415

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


class NotAcceptableError(BaseHttpError):
    """Raised when client provides wrong ``Accept`` header."""

    status_code = HTTPStatus.NOT_ACCEPTABLE
    description: ClassVar[StrOrPromise] = _(
        'Raised when provided `Accept` header cannot be satisfied',
    )


class NotAuthenticatedError(BaseHttpError):
    """Raised when we fail to authenticate a user."""

    default_message: ClassVar[StrOrPromise] = _('Not authenticated')
    status_code = HTTPStatus.UNAUTHORIZED
    description: ClassVar[StrOrPromise] = _(
        'Raised when auth was not successful',
    )

    def __init__(
        self,
        msg: StrOrPromise | None = None,
        headers: dict[str, str] | None = None,
        error_type: 'ErrorType | None' = None,
    ) -> None:
        """
        Provides default error message.

        When *headers* is not passed, we fill it with
        the ``WWW-Authenticate`` challenge of the endpoint's auth chain.
        """
        # Circular import:
        from dmr.errors import ErrorType  # noqa: PLC0415

        self.msg = msg or self.default_message
        self.headers = headers
        self.error_type = error_type or ErrorType.security
        super().__init__(
            self.msg,
            self.headers,
            self.error_type,
        )


class TooManyRequestsError(BaseHttpError):
    """Raised when user fails the throttling check."""

    default_message: ClassVar[StrOrPromise] = _('Too many requests')
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    description: ClassVar[StrOrPromise] = _(
        'Raised when throttling rate was hit',
    )

    def __init__(
        self,
        msg: StrOrPromise | None = None,
        headers: dict[str, str] | None = None,
        error_type: 'ErrorType | None' = None,
    ) -> None:
        """Provides default error message."""
        # Circular import:
        from dmr.errors import ErrorType  # noqa: PLC0415

        self.msg = msg or self.default_message
        self.headers = headers
        self.error_type = error_type or ErrorType.ratelimit
        super().__init__(
            self.msg,
            self.headers,
            self.error_type,
        )
