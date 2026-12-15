from collections.abc import Callable
from typing import Any, ClassVar, Literal, TypeAlias

from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from typing_extensions import override

from dmr.decorators import dispatch_decorator
from dmr.openapi.openapi import OpenAPI
from dmr.openapi.views.base import OpenAPIView
from dmr.settings import Settings, resolve_setting

_RedocVersion: TypeAlias = Literal[2, 3]


@dispatch_decorator(ensure_csrf_cookie)
class RedocView(OpenAPIView):
    """
    View for rendering the OpenAPI schema with Redoc.

    Renders an interactive HTML page that allows exploring the
    :class:`~dmr.openapi.openapi.OpenAPI` specification using Redoc
    components.

    Attributes:
        content_type: Content type of the rendered response. Defaults to
            ``"text/html"``.
        template_name: Template used to render the Redoc page.
        version: Redoc major version. Defaults to 2.
            Use ``RedocView.as_view(schema, version=3)`` for Redoc 3.

            .. versionadded:: 0.18.0
    """

    content_type: ClassVar[str] = 'text/html'
    template_name: ClassVar[str] = 'dmr/redoc.html'

    version: _RedocVersion = 2

    @classmethod
    @override
    def as_view(  # type: ignore[override]
        cls,
        schema: OpenAPI,
        *,
        version: _RedocVersion = 2,
        skip_validation: bool = False,
        **initkwargs: Any,
    ) -> Callable[..., HttpResponseBase]:
        """Select the Redoc major version when registering the view."""
        return super().as_view(
            schema,
            version=version,
            skip_validation=skip_validation,
            **initkwargs,
        )

    def get(self, request: HttpRequest) -> HttpResponse:
        """Render the OpenAPI schema using Redoc template."""
        cdn_config = resolve_setting(Settings.openapi_static_cdn)
        cdn_key = 'redoc3' if self.version == 3 else 'redoc'

        return render(
            request,
            self.template_name,
            context={
                'title': self.schema.info.title,
                'schema': self.schema.convert(
                    skip_validation=self.skip_validation,
                ),
                'redoc_version': self.version,
                'redoc_cdn': cdn_config.get(cdn_key),
            },
            content_type=self.content_type,
        )
