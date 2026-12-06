import dataclasses
from typing import Final, Literal, final

from dmr.openapi.breaking import Change
from dmr.openapi.mappers.schema_normalization import DumpedSchema

JSON: Final = 'application/json'


STRING: Final[DumpedSchema] = {'type': 'string'}
SHORT_STRING: Final[DumpedSchema] = {'type': 'string', 'maxLength': 5}
INTEGER: Final[DumpedSchema] = {'type': 'integer'}


ARRAY: Final[DumpedSchema] = {'type': 'array', 'items': STRING}
NOTHING: Final[DumpedSchema] = {'type': 'null'}


UNCOMPARABLE: Final[DumpedSchema] = {'type': 'string', 'pattern': r'a\Z'}
BODY_LOCATION: Final = (
    '#/paths/~1users/post/requestBody/content/application~1json/schema'
)


RESPONSE_LOCATION: Final = (
    '#/paths/~1users/post/responses/200/content/application~1json/schema'
)
PARAMETER_LOCATION: Final = '#/paths/~1users/post/parameters/0'
FEWER_VALUES: Final = 'some values are no longer accepted'
MORE_VALUES: Final = 'new values may now be returned'


def media(schema: DumpedSchema) -> DumpedSchema:
    """Content with one media type."""
    return {'content': {JSON: {'schema': schema}}}


def parameter(
    name: str,
    *,
    location: str = 'query',
    required: bool = False,
    schema: DumpedSchema = STRING,
) -> DumpedSchema:
    """Parameter object."""
    return {
        'name': name,
        'in': location,
        'required': required,
        'schema': schema,
    }


def operation(
    *,
    body: DumpedSchema | None = None,
    parameters: list[DumpedSchema] | None = None,  # noqa: WPS110
    security: list[DumpedSchema] | None = None,
) -> DumpedSchema:
    """Operation object with a successful response."""
    operation: DumpedSchema = {'responses': {'200': {'description': 'ok'}}}
    if security is not None:
        operation['security'] = security
    if body is not None:
        operation['requestBody'] = {'required': True, **media(body)}
    if parameters is not None:
        operation['parameters'] = parameters
    return operation


def responding(
    schema: DumpedSchema,
    *,
    key: str = 'schema',
) -> DumpedSchema:
    """Responses of an operation that returns the schema."""
    return {
        'responses': {
            '200': {'description': 'ok', 'content': {JSON: {key: schema}}},
        },
    }


def spec(paths: DumpedSchema, **components: DumpedSchema) -> DumpedSchema:
    """Document with the given paths and components."""
    return {
        'openapi': '3.1.0',
        'info': {'title': 'test', 'version': '1'},
        'paths': paths,
        'components': components,
    }


def api(operation: DumpedSchema, **components: DumpedSchema) -> DumpedSchema:
    """Document with one operation."""
    return spec({'/users': {'post': operation}}, **components)


def media_types(schemas: dict[str, DumpedSchema]) -> DumpedSchema:
    """Content with a schema per media type."""
    return {
        'content': {
            media_type: {'schema': schema}
            for media_type, schema in schemas.items()
        },
    }


def ref(section: str, name: str) -> DumpedSchema:
    """Reference to a component."""
    return {'$ref': f'#/components/{section}/{name}'}


def object_schema(**properties: DumpedSchema) -> DumpedSchema:
    """Object schema with the given properties."""
    return {'type': 'object', 'properties': properties}


def receiving(body: DumpedSchema, **schemas: DumpedSchema) -> DumpedSchema:
    """Document with one operation that accepts the schema."""
    return api(operation(body=body), schemas=schemas)


def returning(schema: DumpedSchema, **schemas: DumpedSchema) -> DumpedSchema:
    """Document with one operation that returns the schema."""
    return api(responding(schema), schemas=schemas)


def change(
    location: str,
    message: str,
    *,
    direction: Literal['request', 'response'] = 'request',
    level: Literal['breaking', 'unknown'] = 'breaking',
) -> Change:
    """Change that affects the only operation."""
    return Change(
        level=level,
        direction=direction,
        location=location,
        message=message,
        operations=('POST /users',),
    )


@final
@dataclasses.dataclass(frozen=True, slots=True)
class Described:
    """Schema with the components it refers to."""

    schema: DumpedSchema
    components: dict[str, DumpedSchema]


def described(schema: DumpedSchema, **components: DumpedSchema) -> Described:
    """Schema with the components it refers to."""
    return Described(schema=schema, components=components)


def narrowed(location: str, message: str = FEWER_VALUES) -> Change:
    """Breaking change of a request schema."""
    return change(location, message)


def widened(location: str, message: str = MORE_VALUES) -> Change:
    """Breaking change of a response schema."""
    return change(location, message, direction='response')


def unproven(
    location: str,
    *,
    direction: Literal['request', 'response'] = 'request',
) -> Change:
    """Schema change that is neither proven safe nor breaking."""
    return change(
        location,
        'schema changed, compatibility unknown',
        direction=direction,
        level='unknown',
    )
