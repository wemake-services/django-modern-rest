import asyncio
import inspect
import threading
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import TYPE_CHECKING, Any, ClassVar, TypeAlias

from django.http import HttpResponse, HttpResponseBase

from dmr.errors import maybe_replace_error_from_context
from dmr.exceptions import (
    BaseHttpError,
    DataRenderingError,
    InternalServerError,
    NotAuthenticatedError,
    ResponseValidationError,
)
from dmr.internal.context import SerializerContext as SerializerContext
from dmr.internal.empty import EMPTY
from dmr.internal.endpoint import Extras as Extras
from dmr.internal.endpoint import ModifyAnyCallable as ModifyAnyCallable
from dmr.internal.endpoint import ModifyAsyncCallable as ModifyAsyncCallable
from dmr.internal.endpoint import ModifyEndpoint as ModifyEndpoint
from dmr.internal.endpoint import ModifySyncCallable as ModifySyncCallable
from dmr.internal.endpoint import ValidateAnyCallable as ValidateAnyCallable
from dmr.internal.endpoint import ValidateAsyncCallable as ValidateAsyncCallable
from dmr.internal.endpoint import ValidateEndpoint as ValidateEndpoint
from dmr.internal.endpoint import ValidateSyncCallable as ValidateSyncCallable
from dmr.internal.endpoint import modify as modify
from dmr.internal.endpoint import request_endpoint as request_endpoint
from dmr.internal.endpoint import validate as validate
from dmr.metadata import EndpointMetadata, ResponseModification
from dmr.negotiation import RequestNegotiator, ResponseNegotiator
from dmr.openapi.collector import InternalRouteMetadata
from dmr.openapi.objects import Operation
from dmr.response import APIError, RedirectTo
from dmr.security.base import AsyncAuth, SyncAuth
from dmr.serializer import BaseSerializer
from dmr.settings import Settings, resolve_setting
from dmr.throttling import AsyncThrottle, SyncThrottle
from dmr.validation import (
    EndpointMetadataBuilder,
    EndpointMetadataValidator,
    MetadataMerger,
    ResponseValidator,
)
from dmr.validation.payload import PayloadBuilder

if TYPE_CHECKING:
    from dmr.controller import Controller
    from dmr.openapi.core.context import OpenAPIContext
    from dmr.routing import Router

_HttpExceptions: TypeAlias = tuple[type[BaseHttpError], ...]


class Endpoint:  # noqa: WPS214
    """
    Represents the single API endpoint.

    Is built during the import time.
    In the runtime only does response validate, which can be disabled.

    .. versionchanged:: 0.16.0
        Endpoint no longer creates ``HttpResponseBase`` objects
        from modifications, now ``ResponseValidator`` returns full responses.
        ``func`` is now public, but ``__call__`` is removed.

    .. versionchanged:: 0.18.0
        Added ``response_validation_errors`` to handle other errors
        in the response validation pert.

    """

    __slots__ = (
        '_async_lock',
        '_serializer_context',
        '_sync_lock',
        'func',
        'is_async',
        'metadata',
        'request_negotiator',
        'response_negotiator',
        'response_validator',
    )

    # Instance API:
    func: Callable[..., HttpResponseBase]

    # Class API:
    serializer_context_cls: ClassVar[type[SerializerContext]] = (
        SerializerContext
    )
    metadata_builder_cls: ClassVar[type[EndpointMetadataBuilder]] = (
        EndpointMetadataBuilder
    )
    metadata_validator_cls: ClassVar[type[EndpointMetadataValidator]] = (
        EndpointMetadataValidator
    )
    metadata_merger_cls: ClassVar[type[MetadataMerger]] = MetadataMerger
    metadata_cls: ClassVar[type[EndpointMetadata]] = EndpointMetadata
    response_modification_cls: ClassVar[type[ResponseModification]] = (
        ResponseModification
    )
    request_negotiator_cls: ClassVar[type[RequestNegotiator]] = (
        RequestNegotiator
    )
    response_negotiator_cls: ClassVar[type[ResponseNegotiator]] = (
        ResponseNegotiator
    )
    response_validator_cls: ClassVar[type[ResponseValidator]] = (
        ResponseValidator
    )
    payload_builder_cls: ClassVar[type[PayloadBuilder]] = PayloadBuilder
    response_validation_errors: ClassVar[_HttpExceptions] = (
        ResponseValidationError,
        DataRenderingError,
        InternalServerError,
    )

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        controller_cls: type['Controller[BaseSerializer]'],
    ) -> None:
        """
        Create an entrypoint.

        Args:
            func: Entrypoint handler. An actual function to be called.
            controller_cls: ``Controller`` class that this endpoint belongs to.

        .. danger::

            Endpoint object must **not** have any mutable instance state,
            because its instance is reused for all requests.
            It is fine to have common locks for throttling, because
            this way we guard cache concurrent access
            from different thread / coroutines.

        """
        type_annotations = controller_cls.annotations_context(func)
        self._serializer_context = self.serializer_context_cls(
            func,
            controller_cls,
            type_annotations,
        )
        # We need to add payloads to functions that don't have it,
        # since decorator is optional:
        payload = self.payload_builder_cls(func)(controller_cls)
        # We add metadata in two steps:
        # 1. We construct metadata with no responses yet.
        #    We only do basic validation at this point: structure, types, etc.
        #    No semantics validation / etc.
        # 2. When metadata is ready, we collect all the responses from all
        #    of the components that support it. Including custom ones.
        #    Then we enrich metadata with collected responses and use it.
        # Done!
        metadata = self.metadata_builder_cls(
            payload=payload,
            controller_cls=controller_cls,
            func=func,
            metadata_cls=self.metadata_cls,
            metadata_merger_cls=self.metadata_merger_cls,
            response_modification_cls=self.response_modification_cls,
            component_parsers=self._serializer_context.component_parsers,
            type_annotations=type_annotations,
        )()
        self.metadata_validator_cls(
            metadata=metadata,
            metadata_merger_cls=self.metadata_merger_cls,
        )(
            func,
            payload=payload,
            controller_cls=controller_cls,
        )
        self.metadata = metadata
        self.request_negotiator = self.request_negotiator_cls(
            self.metadata,
            controller_cls.serializer,
        )
        self.response_negotiator = self.response_negotiator_cls(
            self.metadata,
            controller_cls.serializer,
            streaming=controller_cls.streaming,
        )

        # We need a func before any wrappers, but with metadata:
        self.response_validator = self.response_validator_cls(
            metadata,
            controller_cls.serializer,
        )
        # We can now run endpoint's optimization:
        controller_cls.serializer.optimizer.optimize_endpoint(metadata)

        # Locks:
        self._sync_lock = threading.Lock()
        self._async_lock = asyncio.Lock()

        # Now we can add wrappers:
        if inspect.iscoroutinefunction(func):
            self.is_async = True
            # We lie about the return type here, because Django will
            # automatically unwrap `Coroutine[HttpResponseBase]` into regular
            # response object, so just simplify the async / sync mess.
            self.func = self._async_endpoint(func)  # type: ignore[assignment]
        else:
            self.is_async = False
            self.func = self._sync_endpoint(func)

    def handle_error(
        self,
        controller: 'Controller[BaseSerializer]',
        exc: Exception,
    ) -> HttpResponseBase:
        """
        Return error response if possible.

        Override this method to change the endpoint error handling logic.

        .. versionchanged:: 0.16.0
            Now you can raise different errors from layers above.
            Which would be handled by lower layers.

        .. versionchanged:: 0.18.0
            Now we try to replace the error type from ``global_error_context``
            first and only then pass it to handlers.

        """
        # NOTE: if you change something here,
        # also change in `handle_async_error`
        exc = maybe_replace_error_from_context(controller, exc)
        if self.metadata.error_handler is not None:
            try:
                # We validate this, no error possible in runtime:
                return self.metadata.error_handler(  # type: ignore[return-value]
                    self,
                    controller,
                    exc,
                )
            except Exception as new_exc:
                exc = new_exc
        # Per-endpoint error handler didn't work.
        # Now, try the per-controller one.
        try:
            return controller.handle_error(
                self,
                controller,
                exc,
            )
        except Exception as new_exc:
            # And the last option is to handle error globally:
            return self._global_error_handler(controller, new_exc)

    async def handle_async_error(
        self,
        controller: 'Controller[BaseSerializer]',
        exc: Exception,
    ) -> HttpResponse:
        """
        Return error response if possible.

        Override this method to change the endpoint error handling logic.

        .. versionchanged:: 0.16.0
            Now you can raise different errors from layers above.
            Which would be handled by lower layers.

        .. versionchanged:: 0.18.0
            Now we try to replace the error type from ``global_error_context``
            first and only then pass it to handlers.

        """
        # NOTE: if you change something here, also change in `handle_error`
        exc = maybe_replace_error_from_context(controller, exc)
        if self.metadata.error_handler is not None:
            try:
                # We validate this, no error possible in runtime:
                return await self.metadata.error_handler(  # type: ignore[no-any-return, misc]
                    self,
                    controller,
                    exc,
                )
            except Exception as new_exc:
                exc = new_exc
        # Per-endpoint error handler didn't work.
        # Now, try the per-controller one.
        try:
            return await controller.handle_async_error(
                self,
                controller,
                exc,
            )
        except Exception as new_exc:
            # And the last option is to handle error globally:
            return self._global_error_handler(controller, new_exc)

    def handle_response_validation_error(
        self,
        controller: 'Controller[BaseSerializer]',
        exc: BaseHttpError,
    ) -> HttpResponse:
        """
        Handles errors that can be raised when ``validate_responses`` raises.

        For example, this path will be taken when trying
        to return a response with undocumented status code.
        Or with a missing header.
        Only when ``validate_responses`` is ``True``.

        We can't use the normal flow here,
        because it can create potential recursion loops.

        Only works for errors defined in ``response_validation_errors``.

        .. versionadded:: 0.18.0
        """
        assert self.metadata.validate_responses  # noqa: S101
        return controller.handle_response_validation_error(
            maybe_replace_error_from_context(controller, exc),
        )

    def validate_response(
        self,
        controller: 'Controller[BaseSerializer]',
        response: HttpResponseBase,
    ) -> HttpResponseBase:
        """
        Validate a response that was created outside of this endpoint.

        For example, by a middleware from
        :func:`~dmr.decorators.wrap_middleware`.
        Responses of the endpoint itself are already validated.

        Returns the same *response* when it is valid,
        or an error response when it is not,
        just like the endpoint does for its own responses.

        .. versionadded:: 0.17.0
        """
        return self._make_http_response(controller, response)

    def get_schema(
        self,
        route_metadata: InternalRouteMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
        router: 'Router',
    ) -> Operation:
        """
        Build an OpenAPI Operation from an endpoint.

        .. versionchanged:: 0.16.0
            Now accepts *controller_cls* parameter instead
            of *controller_name* and *serializer*.
            Changed *path* and *pattern* parameters to be *route_metadata*.

        """
        operation_id = context.generators.operation_id(
            route_metadata.normalized_path,
            self.metadata,
            controller_cls,
        )
        request_body, params_list = context.generators.component_parsers(
            operation_id,
            route_metadata,
            self.metadata,
            controller_cls,
        )

        router_metadata = router.metadata_for(route_metadata.normalized_path)
        # Endpoint and controller tags are already resolved,
        # router tags are the last level:
        tags = (
            router_metadata.tags
            if self.metadata.tags is EMPTY
            else self.metadata.tags
        )

        return Operation(
            tags=tags or None,
            summary=(
                None
                if self.metadata.summary is None
                else str(self.metadata.summary)
            ),
            description=(
                None
                if self.metadata.description is None
                else str(self.metadata.description)
            ),
            deprecated=(
                router_metadata.deprecated or None
                if self.metadata.deprecated is EMPTY
                else self.metadata.deprecated or None
            ),
            security=context.generators.security_scheme(
                self.metadata,
                controller_cls,
            ),
            external_docs=self.metadata.external_docs,
            servers=self.metadata.servers,
            callbacks=(
                None
                if self.metadata.callbacks is None
                else dict(self.metadata.callbacks)
            ),
            x_extensions=self.metadata.x_extensions,
            operation_id=operation_id,
            request_body=request_body,
            responses=context.generators.response(
                self.metadata,
                controller_cls,
            ),
            parameters=params_list,
        )

    def _async_endpoint(
        self,
        func: Callable[..., Any],
    ) -> Callable[..., Awaitable[HttpResponseBase]]:
        # NOTE: if you change something here, also change in `_sync_endpoint`
        @wraps(func)
        async def decorator(
            controller: 'Controller[BaseSerializer]',
            *args: Any,
            **kwargs: Any,
        ) -> HttpResponseBase:
            try:  # noqa: WPS229
                controller.request.__dmr_endpoint__ = self  # type: ignore[attr-defined]

                # Run checks:
                await self._run_async_checks(controller)

                # Parse request and return response.
                # NOTE: the parsed context is inlined on purpose,
                # it must not become a local variable of this frame,
                # because it can contain credentials that would leak
                # into error reports of any endpoint.
                func_result = await func(
                    controller,
                    **self._serializer_context.parse(self, controller),
                )
            except (APIError, RedirectTo) as exc:
                func_result = controller.to_error(
                    exc.raw_data,
                    status_code=exc.status_code,
                    headers=exc.headers,
                    cookies=getattr(exc, 'cookies', None),
                    renderer=getattr(exc, 'renderer', None),
                )
            except Exception as exc:
                func_result = await self.handle_async_error(controller, exc)
            return self._make_http_response(controller, func_result)

        return decorator

    def _sync_endpoint(
        self,
        func: Callable[..., Any],
    ) -> Callable[..., HttpResponseBase]:
        # NOTE: if you change something here, also change in `_async_endpoint`
        @wraps(func)
        def decorator(
            controller: 'Controller[BaseSerializer]',
            *args: Any,
            **kwargs: Any,
        ) -> HttpResponseBase:
            try:  # noqa: WPS229
                controller.request.__dmr_endpoint__ = self  # type: ignore[attr-defined]

                # Run checks:
                self._run_checks(controller)

                # Parse request and return response.
                # NOTE: the parsed context is inlined on purpose,
                # it must not become a local variable of this frame,
                # because it can contain credentials that would leak
                # into error reports of any endpoint.
                func_result = func(
                    controller,
                    **self._serializer_context.parse(self, controller),
                )
            except (APIError, RedirectTo) as exc:
                func_result = controller.to_error(
                    exc.raw_data,
                    status_code=exc.status_code,
                    headers=exc.headers,
                    cookies=getattr(exc, 'cookies', None),
                    renderer=getattr(exc, 'renderer', None),
                )
            except Exception as exc:
                func_result = self.handle_error(controller, exc)
            return self._make_http_response(controller, func_result)

        return decorator

    # Sync checks:

    def _run_checks(self, controller: 'Controller[BaseSerializer]') -> None:
        # We validated this during the startup:
        metadata: EndpointMetadata[Any, SyncAuth, SyncThrottle] = self.metadata  # type: ignore[assignment]

        # First round of throttling:
        if metadata.throttling_before_auth is not None:
            self._run_throttle_before(
                controller,
                metadata.throttling_before_auth,
            )
        # Negotiate response:
        self.response_negotiator(controller.request)
        # Auth:
        if metadata.auth is not None:
            self._run_auth(controller, metadata.auth)
        # Second round of throttling:
        if metadata.throttling_after_auth is not None:
            self._run_throttle_after(controller, metadata.throttling_after_auth)

    def _run_throttle_before(
        self,
        controller: 'Controller[BaseSerializer]',
        throttling: list[SyncThrottle],
    ) -> None:
        for throttle in throttling:
            throttle(self, controller, self._sync_lock)

    def _run_auth(
        self,
        controller: 'Controller[BaseSerializer]',
        auths: list[SyncAuth],
    ) -> None:
        for auth in auths:
            authed_by = auth(self, controller)
            if authed_by is not None:
                controller.request.__dmr_auth__ = authed_by  # type: ignore[attr-defined]
                return
        raise NotAuthenticatedError

    def _run_throttle_after(
        self,
        controller: 'Controller[BaseSerializer]',
        throttling: list[SyncThrottle],
    ) -> None:
        for throttle in throttling:
            throttle(self, controller, self._sync_lock)

    # Async checks:

    async def _run_async_checks(
        self,
        controller: 'Controller[BaseSerializer]',
    ) -> None:
        # We validated this during the startup:
        metadata: EndpointMetadata[Any, AsyncAuth, AsyncThrottle] = (
            self.metadata  # type: ignore[assignment]
        )

        # First round of throttling:
        if metadata.throttling_before_auth is not None:
            await self._run_async_throttle_before(
                controller,
                metadata.throttling_before_auth,
            )
        # Negotiate response:
        self.response_negotiator(controller.request)
        # Auth:
        if metadata.auth is not None:
            await self._run_async_auth(controller, metadata.auth)
        # Second round of throttling:
        if metadata.throttling_after_auth is not None:
            await self._run_async_throttle_after(
                controller,
                metadata.throttling_after_auth,
            )

    async def _run_async_throttle_before(
        self,
        controller: 'Controller[BaseSerializer]',
        throttling: list[AsyncThrottle],
    ) -> None:
        for throttle in throttling:
            # We have to check them in sync one by one :(
            await throttle(self, controller, self._async_lock)  # noqa: WPS476

    async def _run_async_auth(
        self,
        controller: 'Controller[BaseSerializer]',
        auths: list[AsyncAuth],
    ) -> None:
        for auth in auths:
            authed_by = await auth(self, controller)  # noqa: WPS476
            if authed_by is not None:
                controller.request.__dmr_auth__ = authed_by  # type: ignore[attr-defined]
                return
        raise NotAuthenticatedError

    async def _run_async_throttle_after(
        self,
        controller: 'Controller[BaseSerializer]',
        throttling: list[AsyncThrottle],
    ) -> None:
        for throttle in throttling:
            # We have to check them in sync one by one :(
            await throttle(self, controller, self._async_lock)  # noqa: WPS476

    # Utils:

    def _make_http_response(
        self,
        controller: 'Controller[BaseSerializer]',
        raw_data: Any | HttpResponse,
    ) -> HttpResponseBase:
        """
        Returns the actual ``HttpResponse`` object after optional validation.

        If it is already the :class:`django.http.HttpResponse` object,
        just validates it before returning.
        """
        try:
            return self._validate_response(controller, raw_data)
        except self.response_validation_errors as exc:
            # We can't call `self.handle_error` or `self.handle_async_error`
            # in exception handlers here,
            # because it is too late. Since `ResponseValidationError`
            # happened most likely because the return
            # schema validation was not successful.
            # Calling regular error handling can also create a loop,
            # because the error itself can not be in the spec and cause
            # one more validation error. We have to break it.
            return self.handle_response_validation_error(controller, exc)

    def _validate_response(
        self,
        controller: 'Controller[BaseSerializer]',
        response_data: Any | HttpResponseBase,
    ) -> HttpResponseBase:
        if isinstance(response_data, HttpResponseBase):
            return self.response_validator.validate_response(
                self,
                controller,
                response_data,
            )

        return self.response_validator.validate_modification(
            self,
            controller,
            response_data,
        )

    def _global_error_handler(
        self,
        controller: 'Controller[BaseSerializer]',
        exc: Exception,
    ) -> HttpResponse:
        """
        Import the global error handling and call it.

        If not class level error handling has happened.
        """
        return resolve_setting(  # type: ignore[no-any-return]
            Settings.global_error_handler,
            import_string=True,
        )(self, controller, exc)
