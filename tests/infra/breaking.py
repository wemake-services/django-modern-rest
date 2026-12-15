from dmr.negotiation import ContentType
from dmr.openapi.breaking import Change, Direction, Level
from dmr.openapi.mappers.schema_normalization import DumpedSchema


def media(schema: DumpedSchema) -> DumpedSchema:
    """Content with one media type."""
    return {'content': {ContentType.json: {'schema': schema}}}


def operation(*, body: DumpedSchema | None = None) -> DumpedSchema:
    """Operation object with a successful response."""
    operation: DumpedSchema = {'responses': {'200': {'description': 'ok'}}}
    if body is not None:
        operation['requestBody'] = {'required': True, **media(body)}
    return operation


def responding(schema: DumpedSchema, *, key: str = 'schema') -> DumpedSchema:
    """Operation object that returns the schema."""
    return {
        'responses': {
            '200': {
                'description': 'ok',
                'content': {ContentType.json: {key: schema}},
            },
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


def receiving(body: DumpedSchema, **schemas: DumpedSchema) -> DumpedSchema:
    """Document with one operation that accepts the schema."""
    return api(operation(body=body), schemas=schemas)


def returning(schema: DumpedSchema, **schemas: DumpedSchema) -> DumpedSchema:
    """Document with one operation that returns the schema."""
    return api(responding(schema), schemas=schemas)


def ref(section: str, name: str) -> DumpedSchema:
    """Reference to a component."""
    return {'$ref': f'#/components/{section}/{name}'}


def object_schema(**properties: DumpedSchema) -> DumpedSchema:
    """Object schema with the given properties."""
    return {'type': 'object', 'properties': properties}


def change(
    location: str,
    message: str,
    *,
    direction: Direction = 'request',
    level: Level = Level.breaking,
    operations: tuple[str, ...] = ('POST /users',),
) -> Change:
    """Change that affects the only operation unless others are given."""
    return Change(
        level=level,
        direction=direction,
        location=location,
        message=message,
        operations=operations,
    )
