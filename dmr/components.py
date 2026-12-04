import abc
import inspect
from collections.abc import Callable, Mapping
from http import HTTPStatus
from operator import attrgetter
from typing import (  # noqa: WPS235
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    Final,
    NamedTuple,
    TypeAlias,
    TypeVar,
    final,
)

from django.utils.translation import gettext_lazy as _
from typing_extensions import TypeForm, override

from dmr.exceptions import (
    DataParsingError,
    EndpointMetadataError,
    RequestSerializationError,
    RequestValidationError,
    UnsolvableAnnotationsError,
)
from dmr.internal.django import (
    convert_multi_value_dict,
    extract_files_metadata,
    parse_headers,
)
from dmr.internal.types import has_nested_annotated_metadata
from dmr.metadata import (
    EndpointMetadata,
    ResponseSpec,
    ResponseSpecProvider,
    get_annotated_metadata,
)
from dmr.negotiation import get_conditional_types
from dmr.openapi.objects import (
    MediaType,
    MediaTypeMetadata,
    Parameter,
    Reference,
    RequestBody,
)
from dmr.parsers import SupportsDjangoDefaultParsing, SupportsFileParsing
from dmr.types import EMPTY, TypeVarInference

if TYPE_CHECKING:
    from django.http import HttpRequest

    from dmr.controller import Controller
    from dmr.endpoint import Endpoint
    from dmr.openapi.core.context import OpenAPIContext
    from dmr.serializer import BaseSerializer

_UNNAMED_PATH_PARAMS_MSG: Final = _(
    'Path {cls} with field_model={field_model}'
    ' does not allow unnamed path parameters'
    ' args={args}',
)
_UNSUPPORTED_FILE_PARSER_MSG: Final = _(
    'Trying to parse files with {parser_name}'
    ' that does not support'
    ' SupportsFileParsing protocol',
)

_QueryT = TypeVar('_QueryT')
_BodyT = TypeVar('_BodyT')
_HeadersT = TypeVar('_HeadersT')
_PathT = TypeVar('_PathT')
_CookiesT = TypeVar('_CookiesT')
_FileMetadataT = TypeVar('_FileMetadataT')


@final
class ComponentParserSpec(NamedTuple):
    """
    Describes a single component parser of an endpoint.

    .. versionchanged:: 0.16.0
        Now it is a named tuple with the *default* field,
        previously it was a regular tuple of three elements.
        Moved from ``dmr.metadata`` to ``dmr.components``.

    """

    parser: 'ComponentParser'
    """Component parser instance, like :class:`BodyComponent`."""

    model: TypeForm[Any]
    """Model to parse the component data into."""

    model_meta: tuple[Any, ...]
    """Extra :data:`typing.Annotated` metadata of the component."""

    default: Any = EMPTY
    """
    Default value of the endpoint parameter for this component.

    :data:`~dmr.types.EMPTY` means that there's no default value,
    so the component data must be present in every request.
    """


class FunctionDefaults:
    """
    Find default values of all function parameters.

    Both regular and keyword-only defaults are supported.
    Component parameters with defaults are optional:
    when a request has no data for such a component,
    the default value is used as-is, without any parsing.

    .. versionadded:: 0.16.0
    """

    __slots__ = ('_func',)

    def __init__(self, func: Callable[..., Any]) -> None:
        """Initialize the defaults finder."""
        self._func = func

    def __call__(self) -> Mapping[str, Any]:
        """
        Return a mapping of parameter names to their defaults.

        Parameters without defaults map to :data:`~dmr.types.EMPTY`.
        """
        return {
            name: (
                EMPTY
                if parameter.default is inspect.Parameter.empty
                else parameter.default
            )
            for name, parameter in self.get_signature().parameters.items()
        }

    def get_signature(self) -> inspect.Signature:
        """Method that can be easily customized to change the signature."""
        return inspect.signature(self._func)


class ComponentParserBuilder:
    """
    Find the component parser types in the MRO and find model types for them.

    Validates that component parsers can't have
    type vars as models at this point.

    .. versionchanged:: 0.16.0
        Now also finds default values of component parameters.
        Component annotations hidden inside other types,
        like ``Body[Model] | None``, are now rejected.

    """

    __slots__ = ('_controller_cls', '_func')

    type_var_inference_cls: ClassVar[type[TypeVarInference]] = TypeVarInference
    defaults_cls: ClassVar[type[FunctionDefaults]] = FunctionDefaults

    def __init__(
        self,
        func: Callable[..., Any],
        controller_cls: type['Controller[BaseSerializer]'],
    ) -> None:
        """Initialize the builder."""
        self._func = func
        self._controller_cls = controller_cls

    def __call__(
        self,
        type_annotations: dict[str, Any],
    ) -> list[ComponentParserSpec]:
        """Run the building process, infer type vars if needed."""
        return self._resolve_type_vars(
            self._find_components(type_annotations),
        )

    def _find_components(  # noqa: WPS231
        self,
        type_annotations: dict[str, Any],
    ) -> list[ComponentParserSpec]:
        components: list[ComponentParserSpec] = []
        defaults = self.defaults_cls(self._func)()
        for context_name, component in type_annotations.items():
            if context_name == 'return':
                continue

            metadata = get_annotated_metadata(
                component,
                ComponentParser,  # type: ignore[type-abstract]
            )
            if metadata is None:
                self._validate_no_hidden_component(context_name, component)
                continue

            if context_name != metadata.context_name:
                raise UnsolvableAnnotationsError(
                    f'Parameter name for {metadata} must always be '
                    f'{metadata.context_name} not {context_name!r} '
                    f'in {self._controller_cls!r}',
                )

            components.append(
                ComponentParserSpec(
                    metadata,
                    component.__origin__,
                    component.__metadata__,
                    defaults.get(context_name, EMPTY),
                ),
            )

        return components

    def _validate_no_hidden_component(
        self,
        context_name: str,
        annotation: TypeForm[Any],
    ) -> None:
        # Things like `parsed_body: Body[Model] | None` are not components,
        # because `Union` hides the component annotation from us.
        # They would be silently ignored, so we raise instead.
        # Regular parameters like `help_text: str = 'default'` are fine.
        if has_nested_annotated_metadata(annotation, ComponentParser):
            raise UnsolvableAnnotationsError(
                f'Parameter {context_name!r} in {self._controller_cls!r} '
                f'has a component hidden inside {annotation!r}. '
                'Make sure that component is the top-most annotation, '
                'for example: `Body[Model | None] = None`, '
                'not `Body[Model] | None = None`',
            )

    def _resolve_type_vars(
        self,
        components: list[ComponentParserSpec],
    ) -> list[ComponentParserSpec]:
        return [self._resolve_component(component) for component in components]

    def _resolve_component(
        self,
        component_spec: ComponentParserSpec,
    ) -> ComponentParserSpec:
        if not isinstance(component_spec.model, TypeVar):
            # Component is not generic, just return whatever it has.
            return component_spec

        # Type vars are not type forms for type checkers,
        # but generic components have them in runtime until resolved here:
        type_map = self.type_var_inference_cls(  # type: ignore[unreachable]
            component_spec.model,
            self._controller_cls,
        )()
        return ComponentParserSpec(
            component_spec.parser,
            type_map[component_spec.model],
            component_spec.model_meta,
            component_spec.default,
        )


class ComponentParser(ResponseSpecProvider):
    """Base abstract provider for request components."""

    __slots__ = ()

    # Public API:
    context_name: ClassVar[str]
    """
    All subtypes must provide a unique name that will be used to parse context.

    We use a single context for all parsing, this component
    will live under a dict field with this name.
    """

    needs_from_python: ClassVar[bool] = True
    """
    Does this component need a final ``.from_python()`` call when parsing?

    This is needed for optimizations in some components, like ``BodyMsgspec``
    that do not need the final conversion call. When all parsed components
    do not need this step, we skip it.
    """

    @abc.abstractmethod
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> Any | tuple[Any, ...]:
        """
        Return unstructured raw values for ``serializer.from_python()``.

        It must return the same number of elements that has type vars.
        Basically, each type var is a model.
        Each element in a tuple is the corresponding data for that model.

        When this method returns not a tuple and there's only one type variable,
        it also works.

        *default* is the default value of the endpoint parameter,
        like ``parsed_body: Body[Model | None] = None``.
        When it is not :data:`~dmr.types.EMPTY` and the request
        has no data for this component, return *default* as-is.

        .. versionchanged:: 0.16.0
            Added *default* parameter.

        """
        raise NotImplementedError

    @override
    def provide_response_specs(
        self,
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        existing_responses: Mapping[HTTPStatus, ResponseSpec],
    ) -> list[ResponseSpec]:
        """
        Return a list of extra responses that this component produces.

        For example, when parsing something, we always have an option
        to fail a parsing, if some request does not fit our model.
        """
        # TODO: move to validation
        request_serialization_cls = controller_cls.resolve_error(
            RequestSerializationError,
        )
        request_validation_cls = controller_cls.resolve_error(
            RequestValidationError,
        )
        assert (  # noqa: S101
            request_serialization_cls.status_code
            == request_validation_cls.status_code
        ), (
            'RequestSerializationError and RequestValidationError must have '
            'the same status codes, got: '
            f'{request_serialization_cls.status_code} and '
            f'{request_validation_cls.status_code}'
        )
        return self._add_new_response(
            ResponseSpec(
                controller_cls.error_model,
                status_code=request_serialization_cls.status_code,
                # TODO: attach descriptions to exception types and i18n them
                description='Raised when request components cannot be parsed',
            ),
            existing_responses,
        )

    def conditional_types(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
    ) -> Mapping[str, Any]:
        """
        Provide conditional parsing types based on content type.

        Some components parser might define different input models
        based on the request's content type.

        This method must return a mapping of content_type to the model.
        If this component support this.
        """
        return {}

    def validate(
        self,
        controller_cls: type['Controller[BaseSerializer]'],
        metadata: EndpointMetadata,
    ) -> None:
        """
        Validates that the component is correctly defined.

        By default does nothing.
        Runs in import time.
        """

    @abc.abstractmethod
    def get_schema(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        """
        Generate OpenAPI spec for component.

        .. versionchanged:: 0.16.0
            *serializer* parameter was changed to be *controller_cls*.

        """
        raise NotImplementedError


class QueryComponent(ComponentParser):
    """
    Parses query params of the request.

    For example:

    .. code:: python

        >>> import pydantic
        >>> from dmr import Query, Controller
        >>> from dmr.plugins.pydantic import PydanticSerializer

        >>> class ProductQuery(pydantic.BaseModel):
        ...     category: str
        ...     reversed: bool

        >>> class ProductListController(Controller[PydanticSerializer]):
        ...     def get(self, parsed_query: Query[ProductQuery]) -> str:
        ...         return parsed_query.category

    Will parse a request like ``?category=cars&reversed=true``
    into ``ProductQuery`` model.

    Parameter for ``Query`` component must be named ``parsed_query``.
    """

    __slots__ = ()
    context_name: ClassVar[str] = 'parsed_query'

    @override
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> dict[str, Any]:
        query = controller.request.GET
        if default is not EMPTY and not query:
            return default  # type: ignore[no-any-return]
        force_list: frozenset[str] = getattr(
            field_model,
            '__dmr_force_list__',
            frozenset(),
        )
        cast_null: frozenset[str] = getattr(
            field_model,
            '__dmr_cast_null__',
            frozenset(),
        )
        return convert_multi_value_dict(
            query,
            force_list=force_list,
            cast_null=cast_null,
        )

    @override
    def get_schema(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        return context.generators.parameter(
            model,
            model_meta,
            metadata,
            controller_cls,
            param_in='query',
        )


Query: TypeAlias = Annotated[_QueryT, QueryComponent()]
"""Annotated alias for parsing query parameters."""


class BodyComponent(ComponentParser):
    """
    Parses body of the request.

    For example:

    .. code:: python

        >>> import pydantic
        >>> from dmr import Body, Controller
        >>> from dmr.plugins.pydantic import PydanticSerializer

        >>> class UserCreateInput(pydantic.BaseModel):
        ...     email: str
        ...     age: int

        >>> class UserCreateController(Controller[PydanticSerializer]):
        ...     def post(self, parsed_body: Body[UserCreateInput]) -> str:
        ...         return parsed_body.email

    Will parse a body like ``{'email': 'user@example.org', 'age': 18}`` into
    ``UserCreateInput`` model.

    Parameter for ``Body`` component must be named ``parsed_body``.

    When working with parsers that support
    :class:`dmr.parsers.SupportsDjangoDefaultParsing` interface,
    you can specify ``__dmr_split_commas__`` attribute:
    it must contain a :class:`frozenset` of field aliases
    that will be split by ``','`` char.

    See :ref:`conditional-types` to learn more about conditional bodies.

    Args:
        pass_model: Whether or not to pass ``model``
            to the serializer or ``Any``.
            Plugins that support direct model parsing provide their own aliases,
            like :data:`~dmr.plugins.msgspec.BodyMsgspec`,
            and validate that their serializer is used to parse objects faster.
            See :ref:`msgspec-body-component` to learn more.

    .. versionchanged:: 0.16.0
        Added *pass_model* parameter.

    """

    __slots__ = ('pass_model',)
    context_name: ClassVar[str] = 'parsed_body'

    def __init__(self, *, pass_model: bool = False) -> None:
        """Initialize the body parsing mode."""
        self.pass_model = pass_model

    @override
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> Any:
        if default is not EMPTY and not self._has_body(controller.request):
            return default

        parser = endpoint.request_negotiator(controller.request)
        if isinstance(parser, SupportsDjangoDefaultParsing):
            # Special case, since this is the default content type
            # for Django's request body, it is already parsed.
            # No double work will be done:
            controller.serializer.deserialize(
                b'',  # it does not matter what to send here.
                parser=parser,
                request=controller.request,
                model=field_model,
            )
            # Django's native parsing is a mess:
            force_list: frozenset[str] = getattr(
                field_model,
                '__dmr_force_list__',
                frozenset(),
            )
            cast_null: frozenset[str] = getattr(
                field_model,
                '__dmr_cast_null__',
                frozenset(),
            )
            split_commas: frozenset[str] = getattr(
                field_model,
                '__dmr_split_commas__',
                frozenset(),
            )
            return convert_multi_value_dict(
                controller.request.POST,
                force_list=force_list,
                cast_null=cast_null,
                split_commas=split_commas,
            )

        try:
            return controller.serializer.deserialize(
                controller.request.body,
                parser=parser,
                request=controller.request,
                # Regular bodies are decoded into simple python objects,
                # which are validated later together with all other
                # components, passing the real model here would raise
                # errors for some valid cases that we handle later.
                # Fast bodies are decoded and validated right here:
                model=field_model if self.pass_model else Any,
            )
        except DataParsingError as exc:
            raise RequestSerializationError(str(exc)) from None

    @override
    def conditional_types(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
    ) -> Mapping[str, Any]:
        """
        Provide conditional parsing types based on content type.

        Body model can be conditional based on a content_type.
        If :data:`typing.Annotated` is passed together
        with :func:`dmr.negotiation.conditional_type`
        we treat the body as conditional. Otherwise, returns an empty dict.
        """
        return get_conditional_types(model, model_meta) or {}

    @override
    def get_schema(  # noqa: WPS210
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        schema = context.generators.schema(model, controller_cls.serializer)
        conditional_types = self.conditional_types(model, model_meta)
        conditional_schemas = {
            content_type: context.generators.schema(
                conditional_model,
                controller_cls.serializer,
            )
            for content_type, conditional_model in conditional_types.items()
        }
        media_types: dict[str, MediaType | Reference] = {}
        # Sorted by content type, not by the parsers order:
        for parser in sorted(
            metadata.parsers.values(),
            key=attrgetter('content_type'),
        ):
            media_type_meta = (
                get_annotated_metadata(
                    conditional_types.get(parser.content_type, model),
                    MediaTypeMetadata,
                    model_meta=model_meta,
                )
                or MediaTypeMetadata()
            )
            media_types[parser.content_type] = MediaType(
                schema=conditional_schemas.get(parser.content_type, schema),
                description=media_type_meta.description,
                example=media_type_meta.example,
                examples=media_type_meta.examples,
                encoding=media_type_meta.encoding,
                item_encoding=media_type_meta.item_encoding,
                prefix_encoding=media_type_meta.prefix_encoding,
                x_extensions=media_type_meta.x_extensions,
            )

        return RequestBody(
            content=media_types,
            required=True,
            description=context.registries.schema.maybe_resolve_reference(
                schema,
            ).description,
        )

    def _has_body(self, request: 'HttpRequest') -> bool:
        # Requests without bodies usually don't have any `Content-Type`,
        # that's why we don't negotiate the parser here: it would fail.
        if request.content_type == 'multipart/form-data':
            # Reading `.body` of a multipart request loads all files
            # into memory, Django parses this content type as a stream:
            return bool(request.POST) or bool(request.FILES)
        return bool(request.body)


Body: TypeAlias = Annotated[_BodyT, BodyComponent()]
"""Annotated alias for parsing requests bodies."""


class HeadersComponent(ComponentParser):
    """
    Parses request headers.

    For example:

    .. code:: python

        >>> import pydantic
        >>> from dmr import Headers, Controller
        >>> from dmr.plugins.pydantic import PydanticSerializer

        >>> class AuthHeaders(pydantic.BaseModel):
        ...     token: str = pydantic.Field(alias='X-API-Token')

        >>> class UserCreateController(Controller[PydanticSerializer]):
        ...     def get(self, parsed_headers: Headers[AuthHeaders]) -> str:
        ...         return parsed_headers.token

    Will parse request headers like ``Token: secret`` into ``AuthHeaders``
    model.

    Parameter for ``Headers`` component must be named ``parsed_headers``.
    """

    __slots__ = ()
    context_name: ClassVar[str] = 'parsed_headers'

    @override
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> Any:
        headers = controller.request.headers
        if default is not EMPTY and not headers:
            return default
        split_commas: frozenset[str] | None = getattr(
            field_model,
            '__dmr_split_commas__',
            None,
        )
        if not split_commas:
            return headers
        return parse_headers(headers, split_commas=split_commas)

    @override
    def get_schema(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        return context.generators.parameter(
            model,
            model_meta,
            metadata,
            controller_cls,
            param_in='header',
        )


Headers: TypeAlias = Annotated[_HeadersT, HeadersComponent()]
"""Annotated alias for parsing header parameters."""


class PathComponent(ComponentParser):
    """
    Parses the url part of the request.

    For example:

    .. code:: python

        >>> import pydantic
        >>> from dmr import Path, Controller
        >>> from dmr.routing import Router
        >>> from dmr.plugins.pydantic import PydanticSerializer
        >>> from django.urls import include, path

        >>> class UserPath(pydantic.BaseModel):
        ...     user_id: int

        >>> class UserUpdateController(Controller[PydanticSerializer]):
        ...     def get(self, parsed_path: Path[UserPath]) -> int:
        ...         return parsed_path.user_id

        >>> router = Router(
        ...     'api/',
        ...     [
        ...         path(
        ...             'user/<int:user_id>',
        ...             UserUpdateController.as_view(),
        ...             name='users',
        ...         ),
        ...     ],
        ... )

        >>> urlpatterns = [
        ...     path(
        ...         router.prefix,
        ...         include((router.urls, 'rest_app'), namespace='api'),
        ...     ),
        ... ]

    Will parse a url path like ``/user_id/100``
    which will be translated into ``{'user_id': 100}``
    into ``UserPath`` model.

    Parameter for ``Path`` component must be named ``parsed_path``.

    It is way stricter than the original Django's routing system.
    For example, django allows to such cases:

    - ``user_id`` is defined as ``int`` in the ``path('user/<int:user_id>')``
    - ``user_id`` is defined as ``str`` in the view function:
      ``def get(self, request, user_id: str): ...``

    In ``django-modern-rest`` there's now a way to validate this in runtime.
    """

    __slots__ = ()
    context_name: ClassVar[str] = 'parsed_path'

    @override
    def provide_response_specs(
        self,
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        existing_responses: Mapping[HTTPStatus, ResponseSpec],
    ) -> list[ResponseSpec]:
        """
        Return a list of extra responses that this component produces.

        Path component implies that we are looking for something.
        So, it is natural to have 404 in the specification.
        """
        return [
            *super().provide_response_specs(
                metadata,
                controller_cls,
                existing_responses,
            ),
            *self._add_new_response(
                ResponseSpec(
                    controller_cls.error_model,
                    status_code=HTTPStatus.NOT_FOUND,
                    description='Raised when path parameters do not match',
                ),
                existing_responses,
            ),
        ]

    @override
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> Any:
        if controller.args:
            raise RequestSerializationError(
                _UNNAMED_PATH_PARAMS_MSG.format(
                    cls=type(controller),
                    field_model=repr(field_model),
                    args=repr(controller.args),
                ),
            )
        if default is not EMPTY and not controller.kwargs:
            return default
        return controller.kwargs

    @override
    def get_schema(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        return context.generators.parameter(
            model,
            model_meta,
            metadata,
            controller_cls,
            param_in='path',
        )


Path: TypeAlias = Annotated[_PathT, PathComponent()]
"""Annotated alias for parsing path parameters."""


class CookiesComponent(ComponentParser):
    """
    Parses the cookies from :attr:`django.http.HttpRequest.COOKIES`.

    For example:

    .. code:: python

        >>> import pydantic
        >>> from dmr import Cookies, Controller
        >>> from dmr.plugins.pydantic import PydanticSerializer

        >>> class UserSession(pydantic.BaseModel):
        ...     session_id: int

        >>> class UserUpdateController(Controller[PydanticSerializer]):
        ...     def get(self, parsed_cookies: Cookies[UserSession]) -> int:
        ...         return parsed_cookies.session_id

    Will parse a request header like ``Cookie: session_id=123``
    into a model ``UserSession``.

    Parameter for ``Cookies`` component must be named ``parsed_cookies``.

    .. seealso::

        https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cookie

    """

    __slots__ = ()
    context_name: ClassVar[str] = 'parsed_cookies'

    @override
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> Any:
        cookies = controller.request.COOKIES
        if default is not EMPTY and not cookies:
            return default
        return cookies

    @override
    def get_schema(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        return context.generators.parameter(
            model,
            model_meta,
            metadata,
            controller_cls,
            param_in='cookie',
        )


Cookies: TypeAlias = Annotated[_CookiesT, CookiesComponent()]
"""Annotated alias for parsing cookie parameters."""


class FileMetadataComponent(ComponentParser):
    """
    Parses files metadata from :attr:`django.http.HttpRequest.FILES`.

    Django handles files itself natively, we don't need to do anything
    in ``django-modern-rest``. Everything just works, including all
    Django's advanced file features like customizing the storage backends.

    But, we need a way to represent and validate the metadata.

    This class is designed to do just that: validate files' metadata.

    .. code:: python

        >>> from typing import Literal
        >>> import pydantic
        >>> from dmr import Controller, FileMetadata
        >>> from dmr.plugins.pydantic import PydanticSerializer
        >>> from dmr.parsers import MultiPartParser

        >>> class TextFile(pydantic.BaseModel):
        ...     # Will validate that all files are text files
        ...     # and are less than 1000 bytes in size:
        ...     name: str
        ...     content_type: Literal['text/plain']
        ...     size: int = pydantic.Field(lt=1000)

        >>> class ContractPayload(pydantic.BaseModel):
        ...     receipt: TextFile
        ...     contract: TextFile

        >>> class ContractController(Controller[PydanticSerializer]):
        ...     parsers = (MultiPartParser(),)
        ...
        ...     def post(
        ...         self,
        ...         parsed_file_metadata: FileMetadata[ContractPayload],
        ...     ) -> str:
        ...         return 'Valid files!'

    What attributes are available to be validated?
    See :class:`django.core.files.uploadedfile.UploadedFile`
    for the full list of metadata attributes.

    Parameter for ``FileMetadata`` component
    must be named ``parsed_file_metadata``.

    Users can customize how they want their file metadata values:
    as single values or as lists of values.
    To do so, use ``__dmr_force_list__`` optional attribute.
    Set it to :class:`frozenset` of file keys that need to be lists.
    All other values will be regular single values:

    .. code:: python

        >>> class ContractPayload(pydantic.BaseModel):
        ...     __dmr_force_list__: ClassVar[frozenset[str]] = frozenset((
        ...         'receipts',
        ...     ))
        ...
        ...     receipts: list[TextFile]
        ...     contract: TextFile

    This will parse a ``multipart/form-data`` request with potentially multiple
    receipts and a single contract files.

    See :ref:`conditional-file-types` to learn more about conditional bodies.

    .. versionchanged:: 0.15.0
        Added support for conditional types.
        Removed ``self.schema_metadata`` attribute.

    .. seealso::

        https://docs.djangoproject.com/en/stable/topics/http/file-uploads/

    """

    __slots__ = ()
    context_name: ClassVar[str] = 'parsed_file_metadata'

    @override
    def provide_context_data(
        self,
        endpoint: 'Endpoint',
        controller: 'Controller[BaseSerializer]',
        *,
        field_model: TypeForm[Any],
        default: Any = EMPTY,
    ) -> Mapping[str, Any]:
        if default is not EMPTY and not controller.request.FILES:
            return default  # type: ignore[no-any-return]

        parser = endpoint.request_negotiator(controller.request)
        if not isinstance(parser, SupportsFileParsing):
            raise RequestSerializationError(
                _UNSUPPORTED_FILE_PARSER_MSG.format(
                    parser_name=repr(type(parser).__name__),
                ),
            )

        # NOTE: double parsing does not happen.
        # Cases:
        # 1. `Body[]` exists: we set the parsing results on first request
        #    parsing and reuse it
        # 2. It is a single component: we reuse `request.FILES`
        #    when it is possible.
        controller.serializer.deserialize(
            b'',  # it does not matter what to send here.
            # Actual `parser` will parse data and populate `request.FILES`:
            parser=parser,
            request=controller.request,
            model=field_model,
        )

        conditional_types = self.conditional_types(field_model, ())
        target_model = conditional_types.get(parser.content_type, field_model)
        force_list: frozenset[str] = getattr(
            target_model,
            '__dmr_force_list__',
            frozenset(),
        )
        return extract_files_metadata(controller.request.FILES, force_list)

    @override
    def validate(
        self,
        controller_cls: type['Controller[BaseSerializer]'],
        metadata: EndpointMetadata,
    ) -> None:
        """
        Validates that the component is correctly defined.

        When ``FileMetadata`` is required, all parsers must support
        :class:`dmr.parsers.SupportsFileParsing`.
        When it is optional (has a default), at least one must.

        Runs in import time.
        """
        is_optional = any(
            spec.parser is self and spec.default is not EMPTY
            for spec in metadata.component_parsers
        )
        check = any if is_optional else all
        if not check(
            isinstance(parser, SupportsFileParsing)
            for parser in metadata.parsers.values()
        ):
            hint = list(metadata.parsers.keys())
            if is_optional:
                raise EndpointMetadataError(
                    f'Class {controller_cls!r} requires at least one parser '
                    f'that can parse files, found: {hint}',
                )
            raise EndpointMetadataError(
                f'Class {controller_cls!r} requires all parsers '
                f'to support file parsing, found: {hint}',
            )

    @override
    def conditional_types(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
    ) -> Mapping[str, Any]:
        """
        Provide conditional parsing types based on a content type.

        FileMetadata model can be conditional based on the content_type.
        If :data:`typing.Annotated` is passed together
        with :func:`dmr.negotiation.conditional_type`
        we treat the model as conditional. Otherwise, returns an empty dict.
        """
        return get_conditional_types(model, model_meta) or {}

    @override
    def get_schema(
        self,
        model: TypeForm[Any],
        model_meta: tuple[Any, ...],
        metadata: EndpointMetadata,
        controller_cls: type['Controller[BaseSerializer]'],
        context: 'OpenAPIContext',
    ) -> list[Parameter | Reference] | RequestBody:
        # File models are not real models, they are replaced with files.
        # So, we load them without registering anything:
        loaded = context.generators.schema.load(
            model,
            controller_cls.serializer,
            inline=True,
        )
        conditional_schemas = {
            content_type: context.generators.schema.load(
                conditional_model,
                controller_cls.serializer,
                inline=True,
            )
            for content_type, conditional_model in self.conditional_types(
                model,
                model_meta,
            ).items()
        }
        request_body = RequestBody(
            content={
                # Sorted by content type, not by the parsers order:
                parser.content_type: parser.schema_metadata(
                    model,
                    model_meta,
                    metadata,
                    controller_cls,
                    context,
                ).media_type(
                    conditional_schemas.get(
                        parser.content_type,
                        loaded,
                    ).schema,
                    model,
                    model_meta,
                    metadata,
                    controller_cls,
                    parser,
                    context,
                )
                for parser in sorted(
                    metadata.parsers.values(),
                    key=attrgetter('content_type'),
                )
                if isinstance(parser, SupportsFileParsing)
            },
            required=True,
            description=loaded.schema.description,
        )
        context.generators.schema.register(
            request_body,
            loaded,
            *conditional_schemas.values(),
        )
        return request_body


FileMetadata: TypeAlias = Annotated[
    _FileMetadataT,
    FileMetadataComponent(),
]
"""Annotated alias for parsing file metadata."""
