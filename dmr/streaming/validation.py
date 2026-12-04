import abc
import dataclasses
from collections.abc import Callable, Iterable
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Generic, Self, TypeVar

from django.http import HttpResponseBase
from typing_extensions import TypeForm, override

from dmr.exceptions import EndpointMetadataError, ResponseValidationError
from dmr.metadata import EndpointMetadata, ResponseModification
from dmr.streaming.endpoint import Streaming
from dmr.validation.response import ResponseValidator

if TYPE_CHECKING:
    from dmr.renderers import Renderer
    from dmr.serializer import BaseSerializer
    from dmr.streaming.controller import StreamingController

_EventT = TypeVar('_EventT')


def validate_event_type(
    event: _EventT,
    model: TypeForm[Any],
    controller: 'StreamingController[BaseSerializer]',
) -> _EventT:
    """
    Validate that the event type matches the model.

    .. versionchanged:: 0.18.0
        It is now generic.

    """
    serializer = controller.serializer
    try:
        serializer.from_python(
            event,
            model=model,
            strict=True,
        )
    except serializer.validation_error as exc:
        raise ResponseValidationError(
            serializer.serialize_validation_error(exc),
        ) from None
    return event


_ValidationPipeline = Callable[
    [_EventT, TypeForm[Any], 'StreamingController[BaseSerializer]'],
    _EventT,
]


class StreamingValidator(Generic[_EventT]):
    """
    Injects itself into the stream of SSE to validate the events.

    This is very different from any other validator. Why?

    1. Because we send just one response. No events can be produced
       at all for a long period of time. Some events can be correct,
       while other can be wrong
    2. We can't close the connection when finding wrong events,
       it will be a big problem for our users and it would be hard to debug
    3. But, we can modify events to be ``error`` events instead!
    4. When validation is active and the event
       is either not the model we expect
       or has the wrong payload type - we send the error event

    .. versionchanged:: 0.18.0
        It is now generic on the ``_EventT``.
        Now it stores the controller instance instead of a serializer class.

    """

    __slots__ = ('_controller', '_event_model', '_validate_events')

    def __init__(
        self,
        event_model: TypeForm[Any],
        controller: 'StreamingController[BaseSerializer]',
        *,
        validate_events: bool,
    ) -> None:
        """Initialize the validator."""
        self._event_model = event_model
        self._controller = controller
        self._validate_events = validate_events

    def apply_event_pipeline(self, event: _EventT) -> _EventT:
        """Runs the pipeline."""
        if not self._validate_events:
            return event

        for func in self.validation_pipeline():
            event = func(
                event,
                self._event_model,
                self._controller,
            )
        return event

    @abc.abstractmethod
    def validation_pipeline(self) -> Iterable[_ValidationPipeline[_EventT]]:
        """
        Abstract method to define the event validation pipeline.

        .. versionchanged:: 0.18.0
            The third parameter in a callback is a ``StreamingController``
            now instead of a just serializer.

        """
        raise NotImplementedError

    @classmethod
    def from_controller(
        cls,
        controller: 'StreamingController[BaseSerializer]',
        status_code: HTTPStatus,
    ) -> Self:
        """
        Construct validator from a controller instance.

        Inferences event type model from the endpoint metadata.
        Also knows whether or not the events validation is turned on or not.
        """
        method = controller.request.method
        # for mypy: it can't be `None` at this point
        assert method is not None  # noqa: S101
        metadata = controller.api_endpoints[method].metadata
        extras = Streaming.of(controller)

        return cls(
            event_model=_resolve_event_model(
                metadata,
                status_code,
                validate_events=extras.validate_events,
            ),
            controller=controller,
            validate_events=extras.validate_events,
        )


@dataclasses.dataclass(frozen=True, slots=True)
class StreamingResponseValidator(ResponseValidator):
    """
    Streaming response validator.

    .. versionadded:: 0.16.0
    """

    @override
    def _build_new_response(  # pyrefly: ignore[bad-override]  # pyright: ignore[reportIncompatibleMethodOverride]
        self,
        structured: Any,
        modification: 'ResponseModification',
        controller: 'StreamingController[BaseSerializer]',  # type: ignore[override]
        renderer: 'Renderer',
    ) -> HttpResponseBase:
        return controller.to_stream(
            structured,
            status_code=modification.status_code,
            headers=modification.actionable_headers,
            cookies=modification.actionable_cookies,
        )


def _resolve_event_model(
    metadata: EndpointMetadata,
    status_code: HTTPStatus,
    *,
    validate_events: bool,
) -> TypeForm[Any]:
    try:
        return metadata.responses[status_code].return_type
    except (KeyError, ValueError):
        if validate_events:
            raise EndpointMetadataError(
                'Cannot resolve event model for endpoint '
                f'{metadata.endpoint_name!r} and {status_code=}',
            ) from None
        return Any
