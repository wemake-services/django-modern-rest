from typing import Any, Final, TypeAlias

from pytest_codspeed import BenchmarkFixture

from dmr.openapi.breaking import find_breaking_changes

_Schema: TypeAlias = dict[str, Any]

_OPERATIONS: Final = 200
_STRING: Final[_Schema] = {'type': 'string'}
_INTEGER: Final[_Schema] = {'type': 'integer'}


def _reference(name: str) -> _Schema:
    return {'$ref': f'#/components/schemas/{name}'}


def _object(**properties: _Schema) -> _Schema:
    return {'type': 'object', 'properties': properties}


def _document(bodies: list[_Schema], components: _Schema) -> _Schema:
    """Each body is both sent to and returned by its own operation."""
    paths = {}
    for index, body in enumerate(bodies):
        content = {'content': {'application/json': {'schema': body}}}
        paths[f'/users/{index}'] = {
            'post': {
                'requestBody': content,
                'responses': {'200': {'description': 'OK', **content}},
            },
        }
    return {
        'openapi': '3.1.0',
        'info': {'title': 'Users', 'version': '1.0.0'},
        'paths': paths,
        'components': {'schemas': components},
    }


def _with_own_schemas(**properties: _Schema) -> _Schema:
    return _document(
        [_reference(f'User{index}') for index in range(_OPERATIONS)],
        {f'User{index}': _object(**properties) for index in range(_OPERATIONS)},
    )


def _with_shared_schema(**properties: _Schema) -> _Schema:
    return _document(
        [_reference('User')] * _OPERATIONS,
        {'User': _object(**properties)},
    )


def _with_combined_schemas(**address: _Schema) -> _Schema:
    operations = _OPERATIONS // 4
    components = {}
    for index in range(operations):
        components.update({
            f'Address{index}': _object(**address),
            f'Owner{index}': _object(address=_reference(f'Address{index}')),
            f'Pet{index}': _object(owner=_reference(f'Owner{index}')),
            f'Tagged{index}': _object(tag=_STRING),
            f'TaggedPet{index}': {
                'allOf': [
                    _reference(f'Pet{index}'),
                    _reference(f'Tagged{index}'),
                ],
            },
            f'Visit{index}': _object(pet=_reference(f'TaggedPet{index}')),
        })
    return _document(
        [
            {'anyOf': [_reference(f'Visit{index}'), {'type': 'null'}]}
            for index in range(operations)
        ],
        components,
    )


def test_unchanged_documents(benchmark: BenchmarkFixture) -> None:
    old = _with_own_schemas(name=_STRING)
    new = _with_own_schemas(name=_STRING)

    benchmark(find_breaking_changes, old, new)


def test_optional_property_added_to_each_schema(
    benchmark: BenchmarkFixture,
) -> None:
    old = _with_own_schemas(name=_STRING)
    new = _with_own_schemas(name=_STRING, age=_INTEGER)

    benchmark(find_breaking_changes, old, new)


def test_optional_property_added_to_shared_schema(
    benchmark: BenchmarkFixture,
) -> None:
    old = _with_shared_schema(name=_STRING)
    new = _with_shared_schema(name=_STRING, age=_INTEGER)

    benchmark(find_breaking_changes, old, new)


def test_property_narrowed_in_each_schema(benchmark: BenchmarkFixture) -> None:
    old = _with_own_schemas(name=_STRING)
    new = _with_own_schemas(name=_INTEGER)

    benchmark(find_breaking_changes, old, new)


def test_optional_property_added_deep_in_combined_schemas(
    benchmark: BenchmarkFixture,
) -> None:
    old = _with_combined_schemas(city=_STRING)
    new = _with_combined_schemas(city=_STRING, zip=_STRING)

    benchmark(find_breaking_changes, old, new)
