import dataclasses
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, TypeVar

from django.http import FileResponse, HttpResponse, HttpResponseBase

from dmr.exceptions import InternalServerError, ResponseValidationError
from dmr.files import FileBody
from dmr.internal.enums import stringify
from dmr.internal.media_compat import media_by_precedence
from dmr.internal.negotiation import negotiatiate_response_validation
from dmr.internal.types import EMPTY
from dmr.metadata import EndpointMetadata, ResponseModification, ResponseSpec
from dmr.negotiation import get_conditional_types, request_renderer
from dmr.serializer import BaseSerializer

if TYPE_CHECKING:
    from dmr.controller import Controller
    from dmr.endpoint import Endpoint
    from dmr.parsers import Parser
    from dmr.renderers import Renderer

_InputT = TypeVar('_InputT')
_ResponseT = TypeVar('_ResponseT', bound=HttpResponseBase)


@dataclasses.dataclass(frozen=True, slots=True)
class ResponseValidator:  # noqa: WPS214
    """
    Response validator.

    Can validate responses that return raw data as well as real ``HttpResponse``
    that are returned from endpoints.
    """

    # Public API:
    metadata: EndpointMetadata
    serializer: type[BaseSerializer]

    def validate_response(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        response: _ResponseT,
    ) -> _ResponseT:
        """
        Validate response based on provided schema.

        .. versionchanged:: 0.15.0

            Respects
            :data:`~dmr.settings.Settings.exclude_validate_responses`.

        """
        if not self._should_validate_responses(response.status_code):
            return response
        schema = self._get_response_schema(response.status_code)
        self._validate_content_type(response, endpoint.metadata)
        renderer = request_renderer(
            controller.request,
            use_nonstreaming_renderer=True,
        )
        parser = negotiatiate_response_validation(
            controller.request,
            response,
            renderer,
            endpoint.metadata,
        )

        self._maybe_validate_body(
            response,
            schema,
            controller,
            parser,
            renderer,
        )
        self._validate_response_headers(response, schema)
        self._validate_response_cookies(response, schema)
        return response

    def validate_modification(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        structured: Any,
    ) -> HttpResponseBase:
        """
        Validate *structured* data before dumping it to json.

        .. versionchanged:: 0.16.0
            Now returns ``HttpResponseBase`` object directly.
            Removed ``ValidatedModification`` creation.

        """
        modification = self.metadata.modification
        if modification is None:
            # Happens in cases when `@validate` returns raw data:
            method = self.metadata.method
            raise InternalServerError(
                f'{type(controller)!r} in {method!r} returned '
                f'raw data of type {type(structured)!r} '
                'without associated `@modify` usage.',
            )

        renderer = request_renderer(controller.request, strict=True)
        if not self._should_validate_responses(modification.status_code):
            return self._build_new_response(
                structured,
                modification,
                controller,
                renderer,
            )
        schema = self._get_response_schema(modification.status_code)
        self._validate_body(
            structured,
            schema,
            content_type=renderer.content_type,
            strict=True,
        )
        return self._build_new_response(
            structured,
            modification,
            controller,
            renderer,
        )

    def _build_new_response(
        self,
        structured: Any,
        modification: 'ResponseModification',
        controller: 'Controller[BaseSerializer]',
        renderer: 'Renderer',
    ) -> HttpResponseBase:
        return controller.to_response(
            structured,
            status_code=modification.status_code,
            headers=modification.actionable_headers,
            cookies=modification.actionable_cookies,
            renderer=renderer,
        )

    def _should_validate_responses(
        self,
        status_code: HTTPStatus | int,
    ) -> bool:
        return (
            self.metadata.validate_responses
            and status_code not in self.metadata.exclude_validate_responses
        )

    def _get_response_schema(
        self,
        status_code: HTTPStatus | int,
    ) -> ResponseSpec:
        status = HTTPStatus(status_code)
        schema = self.metadata.responses.get(status)
        if schema is not None:
            return schema

        allowed = list(map(int, self.metadata.responses.keys()))
        raise ResponseValidationError.from_msg(
            f'Returned status code {status_code} is not specified '
            f'in the list of allowed status codes: {allowed!r}',
        )

    def _maybe_validate_body(
        self,
        response: HttpResponseBase,
        schema: ResponseSpec,
        controller: 'Controller[BaseSerializer]',
        parser: 'Parser',
        renderer: 'Renderer | None',
    ) -> None:
        if isinstance(response, HttpResponse):
            # When we have a regular response, we deserialize
            # its content the regular way.
            structured = self.serializer.deserialize(
                response.content,
                parser=parser,
                request=controller.request,
                # We don't care about the exact model here, because later
                # it would be validated with `.from_python()` call:
                model=Any,
            )
        elif isinstance(response, FileResponse):
            # But, when we are dealing with `FileResponse`
            # there's nothing really to deserialize.
            # So, we end up working with some specific markers / abstractions.
            structured = FileBody()
        elif getattr(response, 'streaming', False):
            # If this is a streaming response,
            # we know that there's no real body. Just skip it.
            return
        else:
            # If this response is something else, we raise an error.
            # Because, we don't know how to deserialize the response body.
            raise InternalServerError(
                f'Unsupported response type {type(response)!r}',
            )

        self._validate_body(
            structured,
            schema,
            # Here's the tricky part:
            # 1. We first try to use the actual Content-Type from the response
            # 2. But, there might be no Content-Type header yet
            # 3. So, we fallback to the default parser
            content_type=response.headers.get(
                'Content-Type',
                parser.content_type,
            ),
            strict=None,
        )

    def _validate_body(
        self,
        structured: Any,
        schema: ResponseSpec,
        *,
        content_type: str,
        strict: bool | None,
    ) -> None:
        """
        Does structured validation based on the provided schema.

        Args:
            structured: data to be validated.
            schema: exact response description schema to be a validator.
            content_type: content type that is used for this body.
            strict: should we apply strict validation rules?
                Basically, we do for ``@modify`` responses and fallback
                to default ``None`` on ``@validate`` responses, because
                it is re-parsed from the response (xml or json, etc) body.

        Raises:
            ResponseValidationError: When validation fails.

        """
        if (
            schema.limit_to_content_types
            and content_type not in schema.limit_to_content_types
        ):
            hint = list(map(str, schema.limit_to_content_types))
            raise ResponseValidationError.from_msg(
                f'Response {schema.status_code} is not allowed '
                f'for {content_type!r}, '
                f'only for {hint!r}',
            )

        content_types = get_conditional_types(schema.return_type, ())
        if content_types:
            model = content_types.get(content_type, EMPTY)
            if model is EMPTY:
                hint = [stringify(ct) for ct in content_types]
                raise ResponseValidationError.from_msg(
                    f'Content-Type {content_type!r} is not '
                    f'listed in supported content types {hint!r}',
                )
        else:
            model = schema.return_type

        if schema.streaming:
            return  # We can't validate stream returns below this point.

        try:
            self.serializer.from_python(structured, model, strict=strict)
        except self.serializer.validation_error as exc:
            raise ResponseValidationError(
                self.serializer.serialize_validation_error(exc),
            ) from None

    def _validate_response_headers(  # noqa: WPS210
        self,
        response: HttpResponseBase,
        schema: ResponseSpec,
    ) -> None:
        """Validates response headers against provided metadata."""
        response_headers = {header.lower() for header in response.headers}
        metadata_headers = {header.lower() for header in (schema.headers or {})}
        if schema.headers is not None:
            missing_required_headers = {
                header.lower()
                for header, response_header in schema.headers.items()
                if (
                    response_header.required
                    and not response_header.skip_validation
                )
            } - response_headers
            if missing_required_headers:
                raise ResponseValidationError.from_msg(
                    'Response has missing required '
                    f'{missing_required_headers!r} headers',
                )

        extra_response_headers = (
            response_headers
            - metadata_headers
            - {'content-type'}  # it is added automatically
        )
        if extra_response_headers:
            raise ResponseValidationError.from_msg(
                'Response has extra real undescribed '
                f'{extra_response_headers!r} headers',
            )

    def _validate_response_cookies(  # noqa: WPS210
        self,
        response: HttpResponseBase,
        schema: ResponseSpec,
    ) -> None:
        """Validates response cookies against provided metadata."""
        # NOTE: unlike http headers, cookies are case sensitive.
        metadata_cookies = schema.cookies or {}

        # Find missing cookies:
        missing_required_cookies = {
            cookie
            for cookie, response_cookie in metadata_cookies.items()
            if response_cookie.required and not response_cookie.skip_validation
        } - response.cookies.keys()
        if missing_required_cookies:
            raise ResponseValidationError.from_msg(
                'Response has missing required '
                f'{missing_required_cookies!r} cookie',
            )

        # Find extra cookies:
        extra_response_cookies = (
            response.cookies.keys() - metadata_cookies.keys()
        )
        if extra_response_cookies:
            raise ResponseValidationError.from_msg(
                'Response has extra real undescribed '
                f'{extra_response_cookies!r} cookies',
            )

        # Find not fully described cookies:
        for cookie_key, cookie_body in response.cookies.items():
            if not metadata_cookies[cookie_key].is_equal(cookie_body):
                raise ResponseValidationError.from_msg(
                    f'Response cookie {cookie_key}={cookie_body!r} is not '
                    f'equal to {metadata_cookies[cookie_key]!r}',
                )

    def _validate_content_type(
        self,
        response: HttpResponseBase,
        metadata: EndpointMetadata,
    ) -> None:
        """
        We need to be sure that returned response has listed content type.

        Because real endpoints can return a response manually,
        and any content type might be set.
        """
        content_type = response.headers['Content-Type']
        media_types = metadata.renderers.keys()
        for media in media_by_precedence(media_types):
            if media.match(content_type):
                return
        raise ResponseValidationError.from_msg(
            f'Response content type {content_type!r} is not '
            f'listed as a possible to be returned {list(media_types)!r}',
        )
