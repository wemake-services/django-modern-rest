from dmr.openapi.breaking import Change
from dmr.openapi.mappers.schema_normalization import DumpedSchema


def operation() -> DumpedSchema:
    """Operation object with a successful response."""
    return {'responses': {'200': {'description': 'ok'}}}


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


def ref(section: str, name: str) -> DumpedSchema:
    """Reference to a component."""
    return {'$ref': f'#/components/{section}/{name}'}


def change(location: str, message: str) -> Change:
    """Change that affects the only operation."""
    return Change(
        location=location,
        message=message,
        operations=('POST /users',),
    )
