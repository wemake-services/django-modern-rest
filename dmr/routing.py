from collections.abc import Callable, Coroutine, Iterable, Sequence
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, TypeAlias, TypeVar, overload

from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.urls import include, re_path
from django.urls import path as _django_path
from django.urls.resolvers import RegexPattern, URLPattern, URLResolver
from django.utils.encoding import force_str
from django.views import defaults

from dmr.errors import ErrorType, format_error
from dmr.exceptions import InternalServerError
from dmr.internal.error_handlers import (
    NegotiatedErrorRenderer,
    has_path_prefix,
    normalize_languages,
    normalize_prefixes,
)
from dmr.internal.routing import PrefixRoutePattern, RouterMetadata
from dmr.internal.types import FormatError, StrOrPromise
from dmr.openapi.collector import (
    ExternalRouteMetadata,
    PatternChain,
    collect_pattern_chains,
    controller_mapping_collector,
    normalize_pattern_chain,
)
from dmr.openapi.objects import PathItem, Paths
from dmr.openapi.openapi import OpenAPI

if TYPE_CHECKING:
    from dmr.openapi.core.context import OpenAPIContext
    from dmr.renderers import Renderer
    from dmr.serializer import BaseSerializer

_AnyPattern: TypeAlias = URLPattern | URLResolver
_DjangoView: TypeAlias = Callable[
    ...,
    HttpResponseBase | Coroutine[Any, Any, HttpResponseBase],
]

_SerializerT = TypeVar('_SerializerT', bound='BaseSerializer')


class Router:
    """
    Collection of HTTP routes for REST framework.

    Attributes:
        prefix: URL prefix for all routes (e.g., 'api/v1/').
            Defaults to empty string ``''``.
        urls: Sequence of URL patterns and resolvers.
        tags: Optional sequence of tags to group operations in OpenAPI.
            Used for operations that do not have
            controller-level or endpoint-level tags.
        deprecated: Optional flag to mark all operations as deprecated.
            Used for operations that do not have
            controller-level or endpoint-level ``deprecated`` value.
        ignore_from_spec: If set to ``True``, all routes from this router
            are excluded from the generated OpenAPI specification.
            Runtime URL routing is not affected.

    .. note::

        *tags* and *deprecated* is not applied to external urls'
        metadata. It is always included as-is.

    .. versionchanged:: 0.7.0
        Added *tags* and *deprecated* parameters.

    .. versionchanged:: 0.13.0
        Now you can pass :func:`external_path` objects in *urls*.
        Also accept any :class:`collections.abc.Sequence` as *tags*.
        *urls* parameter is now optional.

    .. versionchanged:: 0.15.0
        Added *ignore_from_spec* parameter.

    """

    __slots__ = (
        '_path_metadata',
        'deprecated',
        'ignore_from_spec',
        'prefix',
        'tags',
        'urls',
    )

    def __init__(
        self,
        prefix: str = '',
        urls: Iterable[_AnyPattern] = (),
        *,
        tags: Sequence[str] | None = None,
        deprecated: bool = False,
        ignore_from_spec: bool = False,
    ) -> None:
        """Initialize a router with routes and optional OpenAPI metadata."""
        self.prefix = prefix
        self.urls = list(urls)
        self.tags = list(tags or [])
        self.deprecated = deprecated
        self.ignore_from_spec = ignore_from_spec
        # Construct metadata for this new router:
        self._path_metadata: dict[PatternChain, RouterMetadata] = {
            pattern_chain: RouterMetadata.from_router(self)
            for pattern_chain in collect_pattern_chains(self.urls)
        }

    def get_schema(self, context: 'OpenAPIContext') -> OpenAPI:  # noqa: WPS231
        """
        Builds OpenAPI specification.

        This class orchestrates the process of generating a complete OpenAPI
        specification by collecting controllers from the router, generating path
        items for each controller, extracting shared components, and merging
        everything together with the configuration.
        """
        paths_items: Paths = {}

        for route_metadata, controller_cls in controller_mapping_collector(
            self.urls,
            base_path=self.prefix,
        ):
            if self.metadata_for(
                route_metadata.pattern_chain,
            ).ignore_from_spec:
                # Skip paths hidden by any router in the inclusion chain:
                continue
            if isinstance(route_metadata, ExternalRouteMetadata):
                if isinstance(route_metadata.openapi, PathItem):
                    # Case for including extrnal views with OpenAPI:
                    paths_items[route_metadata.normalized_path] = (
                        route_metadata.openapi
                    )
                # You can also add external views without adding any OpenAPI,
                # this way, it would be hidden from the docs:
                continue

            # Some type checkers can't inference the type here:
            assert controller_cls is not None  # noqa: S101
            path_item = controller_cls.get_schema(
                route_metadata,
                context,
                router=self,
            )
            if path_item is None:
                continue  # It can be private for a reason.
            paths_items[route_metadata.normalized_path] = path_item

        # Sort paths, so the schema does not depend on the url order:
        return context.config_merger(
            dict(sorted(paths_items.items())),
            context.get_components(),
        )

    def include(
        self,
        router: 'Router',
        *,
        namespace: str | None = None,
        app_name: str | None = None,
    ) -> None:
        """
        Include a router's URLs under a given app name and namespace.

        .. versionadded:: 0.13.0
        """
        included = router.to_urlpatterns(
            namespace=namespace,
            app_name=app_name,
        )
        for pattern_chain in collect_pattern_chains(router.urls):
            self._path_metadata[included, *pattern_chain] = (
                RouterMetadata.from_included(
                    self,
                    router.metadata_for(pattern_chain),
                )
            )

        self.urls.append(included)

    def to_urlpatterns(
        self,
        *,
        namespace: str | None = None,
        app_name: str | None = None,
    ) -> URLResolver:
        """
        Convert router instance into ``urlpatterns`` include API.

        Can be used to include one router into another.
        Or to include a router into the final ``urlpatterns`` list.

        Automatically uses our own faster :func:`path` function.

        .. versionadded:: 0.14.0
        """
        if app_name is None and namespace is not None:
            app_name = namespace

        path_spec = self.urls if app_name is None else (self.urls, app_name)
        return path(self.prefix, include(path_spec, namespace=namespace))

    def metadata_for(
        self,
        openapi_path: str | PatternChain,
    ) -> RouterMetadata:
        """
        Returns applied nested metadata from all router layers.

        Raises:
            KeyError: if *openapi_path* is not found.

        .. versionadded:: 0.15.0
        """
        if isinstance(openapi_path, str):
            for pattern_chain, metadata in self._path_metadata.items():
                if (
                    normalize_pattern_chain(self.prefix, pattern_chain)
                    == openapi_path
                ):
                    return metadata
            raise KeyError(openapi_path)
        return self._path_metadata[openapi_path]


def external_path(
    route: StrOrPromise,
    view: _DjangoView,
    *,
    openapi: PathItem | None,
    kwargs: dict[str, Any] | None = None,
    name: str | None = None,
) -> URLPattern:
    """
    Add an external path onto the DMR routing system.

    Automatically uses our own faster :func:`path` function.

    Parameters:
        route: String route for the view.
        view: Function or class view, supports both sync and async callables.
        openapi: OpenAPI metadata to show in the spec.
            Or ``None`` to hide this endpoint.
        kwargs: Init kwargs for the view.
        name: Name to resolve this URL.

    See :ref:`external-views` for more info.

    .. versionadded:: 0.13.0
    .. versionchanged:: 0.16.0
        Now it can be nested anywhere in the ``Router`` urls tree.

    """

    class _Pattern(PrefixRoutePattern):  # type: ignore[misc]  # noqa: WPS431
        __dmr_external_openapi__ = openapi

    return _django_path(  # type: ignore[call-overload, no-any-return]
        route,
        view,
        kwargs=kwargs,
        name=name,
        Pattern=_Pattern,
    )


def external_re_path(
    route: StrOrPromise,
    view: _DjangoView,
    *,
    openapi: PathItem | None,
    kwargs: dict[str, Any] | None = None,
    name: str | None = None,
) -> URLPattern:
    """
    Add an external path onto the DMR routing system.

    Parameters:
        route: String route for the view.
        view: Function or class view, supports both sync and async callables.
        openapi: OpenAPI metadata to show in the spec.
            Or ``None`` to hide this endpoint.
        kwargs: Init kwargs for the view.
        name: Name to resolve this URL.

    See :ref:`external-views` for more info.

    .. versionadded:: 0.16.0
    """

    class _Pattern(RegexPattern):  # noqa: WPS431
        __dmr_external_openapi__ = openapi

    return re_path(  # type: ignore[call-overload, no-any-return]
        route,
        view,
        kwargs=kwargs,
        name=name,
        Pattern=_Pattern,
    )


# We mimic django's name here:
def build_404_handler(
    prefix: str,
    /,
    *prefixes: str,
    serializer: type['BaseSerializer'],
    format_error: FormatError = format_error,
    renderers: Sequence['Renderer'] | None = None,
    languages: Sequence[str] | None = None,
) -> Callable[[HttpRequest, Exception], HttpResponse]:
    """
    Create a 404 handler that returns a response with content negotiation.

    All prefixes are normalized to start with a leading slash.
    If the request path matches any of them, a 404 response is returned
    using the same serializer and renderers as your API.
    If the client's ``Accept`` does not match any renderer, the first
    configured renderer is used.
    For non-matching paths, Django's default ``page_not_found`` handler
    is used.

    Args:
        prefix: Path prefix (e.g. ``'api/'``) for which to return API 404.
        *prefixes: Additional path prefixes.
        format_error: Callable used to build the error body for the response.
        serializer: Serializer class used to serialize the error body.
        renderers: Optional sequence of renderers. If omitted, uses
            :attr:`~dmr.settings.Settings.renderers` from settings.
        languages: Optional languages that can start the path, like
            ``('en', 'ru')`` for ``i18n_patterns``. Only these languages
            are allowed and they must match the path exactly,
            so ``en`` does not match ``/en-gb/api/``.
            If omitted, all languages of Django are allowed.

    .. warning::

        There's an important difference between raising
        :exc:`dmr.exceptions.NotFoundError`, or
        :exc:`dmr.response.APIError` with ``404`` status code,
        or Django's native :exc:`django.http.Http404`.
        While all are supported: the first and the second exceptions will return
        the data directly from the endpoint and won't reach ``handler404``.
        The third one will fallback to ``handler404`` and its response.

    .. seealso::
        https://docs.djangoproject.com/en/stable/ref/views/#the-404-page-not-found-view

    .. versionchanged:: 0.17.0
        Added ``languages`` argument.

    """
    all_prefixes = normalize_prefixes(prefix, *prefixes)
    all_languages = normalize_languages(languages)
    render_error = NegotiatedErrorRenderer(
        serializer=serializer,
        format_error=format_error,
        renderers=renderers,
    )

    def factory(
        request: HttpRequest,
        exception: Exception,
    ) -> HttpResponse:
        if not has_path_prefix(request, all_prefixes, all_languages):
            return defaults.page_not_found(request, exception)
        return render_error(
            request,
            raw_data=format_error(
                'Page not found',
                error_type=ErrorType.not_found,
            ),
            status_code=HTTPStatus.NOT_FOUND,
        )

    return factory


# We mimic django's name here:
def build_500_handler(  # noqa: WPS211
    prefix: str,
    /,
    *prefixes: str,
    serializer: type['BaseSerializer'],
    format_error: FormatError = format_error,
    renderers: Sequence['Renderer'] | None = None,
    languages: Sequence[str] | None = None,
    internal_error_type: type[InternalServerError] = InternalServerError,
) -> Callable[[HttpRequest], HttpResponse]:
    """
    Create a 500 handler that returns a response with content negotiation.

    All prefixes are normalized to start with a leading slash.
    If the request path matches any of them, a 500 response is returned
    using the same serializer and renderers as your API.
    If the client's ``Accept`` does not match any renderer, the first
    configured renderer is used.
    For non-matching paths, Django's default ``server_error`` handler
    is used.

    Args:
        prefix: Path prefix (e.g. ``'api/'``) for which to return API 500.
        *prefixes: Additional path prefixes.
        format_error: Callable used to build the error body for the response.
        serializer: Serializer class used to serialize the error body.
        renderers: Optional sequence of renderers. If omitted, uses
            :attr:`~dmr.settings.Settings.renderers` from settings.
        languages: Optional languages that can start the path, like
            ``('en', 'ru')`` for ``i18n_patterns``. Only these languages
            are allowed and they must match the path exactly,
            so ``en`` does not match ``/en-gb/api/``.
            If omitted, all languages of Django are allowed.
        internal_error_type: :exc:`dmr.exceptions.InternalServerError` subtype
            to be used to customize the internal error response.

    See also:
        https://docs.djangoproject.com/en/stable/ref/views/#the-500-server-error-view

    .. versionchanged:: 0.17.0
        Added *languages* parameter.

    .. versionchanged:: 0.18.0
        Added *internal_error_type* parameter.

    """
    all_prefixes = normalize_prefixes(prefix, *prefixes)
    all_languages = normalize_languages(languages)
    render_error = NegotiatedErrorRenderer(
        serializer=serializer,
        format_error=format_error,
        renderers=renderers,
    )

    def factory(request: HttpRequest) -> HttpResponse:
        if not has_path_prefix(request, all_prefixes, all_languages):
            return defaults.server_error(request)
        return render_error(
            request,
            raw_data=format_error(
                force_str(internal_error_type.default_message),
                error_type=ErrorType.internal_error,
            ),
            status_code=internal_error_type.status_code,
        )

    return factory


# NOTE: keep in sync with `django-stubs`!
@overload
def path(
    route: StrOrPromise,
    view: _DjangoView,
    kwargs: dict[str, Any] | None = None,
    name: str | None = None,
) -> URLPattern: ...
@overload
def path(
    route: StrOrPromise,
    view: tuple[Sequence[_AnyPattern], str | None, str | None],
    kwargs: dict[str, Any] | None = None,
    name: str | None = None,
) -> URLResolver: ...
@overload
def path(
    route: StrOrPromise,
    view: Sequence[URLResolver | str],
    kwargs: dict[str, Any] | None = None,
    name: str | None = None,
) -> URLResolver: ...


def path(
    route: StrOrPromise,
    view: (
        _DjangoView
        | tuple[Sequence[_AnyPattern], str | None, str | None]
        | Sequence[URLResolver | str]
    ),
    kwargs: dict[str, Any] | None = None,
    name: str | None = None,
) -> _AnyPattern:
    """Creates URL pattern using prefix-based matching for faster routing."""
    return _django_path(  # type: ignore[call-overload,no-any-return]
        route,
        view,
        kwargs,
        name,
        Pattern=PrefixRoutePattern,
    )
