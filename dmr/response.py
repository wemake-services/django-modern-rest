from collections.abc import Mapping
from http import HTTPMethod, HTTPStatus
from typing import TYPE_CHECKING, Any, ClassVar, Generic, overload
from urllib.parse import urlsplit

from django.core.exceptions import DisallowedRedirect
from django.http import HttpResponse
from django.utils.encoding import iri_to_uri
from typing_extensions import TypeVar

from dmr.cookies import NewCookie, set_cookies
from dmr.internal.types import StrOrPromise
from dmr.settings import Settings, resolve_setting

try:
    from django.utils.http import (
        MAX_URL_REDIRECT_LENGTH as MAX_URL_REDIRECT_LENGTH,
    )
except ImportError:  # pragma: no cover
    # Django 5.2.0 compat:
    MAX_URL_REDIRECT_LENGTH = 16384  # pyright: ignore[reportConstantRedefinition]

if TYPE_CHECKING:
    from dmr.renderers import Renderer
    from dmr.serializer import BaseSerializer

_ItemT = TypeVar('_ItemT', default=Any)


class APIError(Exception, Generic[_ItemT]):
    """
    Special class to fast return errors from API.

    Does perform the regular response validation.

    You can use APIError everywhere:
    - In endpoints
    - In components when parsing something
    - In auth if you want to change the response code

    Usage:

    .. code:: python

        >>> from http import HTTPStatus
        >>> from dmr import APIError, Controller, ResponseSpec, modify
        >>> from dmr.errors import ErrorType
        >>> from dmr.plugins.pydantic import PydanticSerializer

        >>> class UserController(Controller[PydanticSerializer]):
        ...     @modify(
        ...         extra_responses=[
        ...             ResponseSpec(
        ...                 str,
        ...                 status_code=HTTPStatus.IM_A_TEAPOT,
        ...             ),
        ...         ],
        ...     )
        ...     def get(self) -> str:
        ...         raise APIError(
        ...             self.format_error(
        ...                 'This API endpoint is not implemented yet',
        ...                 error_type=ErrorType.user_msg,
        ...             ),
        ...             status_code=HTTPStatus.IM_A_TEAPOT,
        ...         )

    .. important::

        Must not be used for redirects!

    """

    def __init__(
        self,
        raw_data: _ItemT,
        *,
        status_code: HTTPStatus,
        headers: Mapping[str, str] | None = None,
        cookies: Mapping[str, NewCookie] | None = None,
    ) -> None:
        """Create response from parts."""
        if HTTPStatus.MULTIPLE_CHOICES <= status_code < HTTPStatus.BAD_REQUEST:
            raise DisallowedRedirect(
                'APIError should not be used with redirects, '
                'use `RedirectTo` instead '
                f'with status code {status_code!s}',
            )

        super().__init__()
        self.raw_data = raw_data
        self.status_code = status_code
        self.headers = headers
        self.cookies = cookies


class RedirectTo(Exception):  # noqa: N818
    """
    Special class to redirect from ``@modify`` styled endpoints.

    It is modeled as an exception, because you can't return ``HttpResponse``
    subclasses from :func:`~dmr.endpoint.modify` endpoints.

    We model this class closely
    to match :class:`django.http.HttpResponseRedirect`.

    Usage:

    .. code:: python

        >>> from http import HTTPStatus
        >>> from dmr import (
        ...     RedirectTo,
        ...     Controller,
        ...     ResponseSpec,
        ...     modify,
        ...     HeaderSpec,
        ... )
        >>> from dmr.errors import ErrorType
        >>> from dmr.plugins.pydantic import PydanticSerializer

        >>> class UserController(Controller[PydanticSerializer]):
        ...     @modify(
        ...         extra_responses=[
        ...             ResponseSpec(
        ...                 None,
        ...                 status_code=HTTPStatus.FOUND,
        ...                 headers={'Location': HeaderSpec()},
        ...             ),
        ...         ],
        ...     )
        ...     def get(self) -> str:
        ...         # This API endpoint is deprecated, use new one:
        ...         raise RedirectTo(
        ...             '/api/new/users/',
        ...             status_code=HTTPStatus.FOUND,
        ...         )

    .. warning::

        If you don't need ``HTTP`` redirects and only need ``HTTPS`` redirects,
        prefer using :class:`SecureRedirectTo`.

    """

    # Django allows `ftp` redirects, but we don't:
    allowed_schemes: ClassVar[frozenset[str]] = frozenset(('http', 'https'))

    def __init__(
        self,
        redirect_to: StrOrPromise,
        *,
        status_code: HTTPStatus = HTTPStatus.FOUND,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Create redirect response from parts."""
        redirect_to = str(redirect_to)
        # This code is taken from Django's `HttpResponseRedirect`:
        if len(redirect_to) > MAX_URL_REDIRECT_LENGTH:
            raise DisallowedRedirect(
                f'Unsafe redirect exceeding {MAX_URL_REDIRECT_LENGTH} '
                'characters',
            )
        parsed = urlsplit(redirect_to)
        if parsed.scheme and parsed.scheme not in self.allowed_schemes:
            raise DisallowedRedirect(
                f'Unsafe redirect to URL with protocol {parsed.scheme!r}',
            )
        # End
        if (
            status_code >= HTTPStatus.BAD_REQUEST
            or status_code < HTTPStatus.MULTIPLE_CHOICES
        ):
            raise DisallowedRedirect(
                'RedirectTo might be used only with 3xx statuses, '
                f'given: {status_code!s}',
            )
        super().__init__()
        self.redirect_to = redirect_to
        self.status_code = status_code
        self.headers = {'Location': iri_to_uri(redirect_to), **(headers or {})}
        self.raw_data = None  # empty response body by default


class SecureRedirectTo(RedirectTo):
    """
    Version of :class:`RedirectTo` that only allows ``HTTPS`` redirects.

    Builtin type for extra security. Prefer it over ``RedirectTo``
    if you only redirect to ``HTTPS`` endpoints.

    .. versionadded:: 0.18.0
    """

    allowed_schemes: ClassVar[frozenset[str]] = frozenset(('https',))


@overload
def build_response(
    serializer: type['BaseSerializer'],
    *,
    raw_data: Any,
    method: HTTPMethod | str,
    headers: Mapping[str, str] | None = None,
    cookies: Mapping[str, NewCookie] | None = None,
    status_code: HTTPStatus | None = None,
    renderer: 'Renderer | None' = None,
) -> HttpResponse: ...


@overload
def build_response(
    serializer: type['BaseSerializer'],
    *,
    raw_data: Any,
    status_code: HTTPStatus,
    method: None = None,
    headers: Mapping[str, str] | None = None,
    cookies: Mapping[str, NewCookie] | None = None,
    renderer: 'Renderer | None' = None,
) -> HttpResponse: ...


def build_response(  # noqa: WPS211
    serializer: type['BaseSerializer'],
    *,
    raw_data: Any,
    method: HTTPMethod | str | None = None,
    headers: Mapping[str, str] | None = None,
    cookies: Mapping[str, NewCookie] | None = None,
    status_code: HTTPStatus | None = None,
    renderer: 'Renderer | None' = None,
) -> HttpResponse:
    """
    Utility that returns the actual `HttpResponse` object from its parts.

    Does not perform extra validation, only regular response validation.
    We need this as a function, so it can be called when no endpoints exist.

    Do not use directly, prefer using
    :meth:`~dmr.controller.Controller.to_response` method.
    Unless you are using a lower-level API. Like in middlewares, for example.

    You have to provide either *method* or *status_code*.
    """
    if status_code is not None:
        status = status_code
    elif method is not None:
        status = infer_status_code(method)
    else:
        raise ValueError(
            f'Cannot pass {method=!r} and {status_code=!r} '
            'to build_response at the same time',
        )

    if renderer is None:
        # IndexError here can't happen, because we validate
        # that all endpoints have at least one configured type in settings.
        renderer = resolve_setting(
            Settings.renderers,
        )[0]
        # Needed for type checking:
        assert renderer is not None  # noqa: S101

    # This is a really hot path, so we prefer to be very stupid with the code,
    # but do not make any unnecessary copies of dicts if possible.
    # We trade readability and complexity for a bit of speed here:
    if headers is None:
        response_headers = {'Content-Type': renderer.content_type}
    else:
        response_headers = {
            **headers,
            'Content-Type': renderer.content_type,
        }

    response = HttpResponse(
        content=(
            # This is done here, because only `HttpResponse` body needs this
            # modification. While `JsonL` and `SSE` need `null` as events.
            b''
            if raw_data is None
            else serializer.serialize(raw_data, renderer=renderer)
        ),
        status=status,
        headers=response_headers,
    )
    if cookies:
        set_cookies(response, cookies)
    return response


def infer_status_code(
    method_name: HTTPMethod | str,
    *,
    streaming: bool = False,
) -> HTTPStatus:
    """
    Infer status code based on method name.

    >>> from http import HTTPMethod
    >>> infer_status_code(HTTPMethod.POST)
    <HTTPStatus.CREATED: 201>

    >>> infer_status_code('post')
    <HTTPStatus.CREATED: 201>

    >>> infer_status_code('get')
    <HTTPStatus.OK: 200>

    >>> infer_status_code('post', streaming=True)
    <HTTPStatus.OK: 200>
    """
    if isinstance(method_name, HTTPMethod):
        method = method_name
    else:
        method = HTTPMethod(method_name.upper())
    if not streaming and method is HTTPMethod.POST:
        return HTTPStatus.CREATED
    return HTTPStatus.OK
