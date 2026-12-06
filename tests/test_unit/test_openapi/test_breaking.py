import itertools
from typing import Final, Literal

import pytest

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema

_JSON: Final = 'application/json'
_STRING: Final[DumpedSchema] = {'type': 'string'}
_INTEGER: Final[DumpedSchema] = {'type': 'integer'}
_ARRAY: Final[DumpedSchema] = {'type': 'array', 'items': _STRING}
_NOTHING: Final[DumpedSchema] = {'type': 'null'}
_VERY_DEEP: Final = 520
_UNCOMPARABLE: Final[DumpedSchema] = {'type': 'string', 'pattern': r'a\Z'}
_TOKEN: Final[DumpedSchema] = {
    'type': 'apiKey',
    'name': 'X-Token',
    'in': 'header',
}
_BEARER: Final[DumpedSchema] = {'type': 'http', 'scheme': 'Bearer'}
_OAUTH: Final[DumpedSchema] = {'type': 'oauth2', 'flows': {}}
_SECURITY_LOCATION: Final = '#/paths/~1users/post/security'
_BODY_LOCATION: Final = (
    '#/paths/~1users/post/requestBody/content/application~1json/schema'
)
_USER_LOCATION: Final = '#/components/schemas/User'
_RESPONSE_LOCATION: Final = (
    '#/paths/~1users/post/responses/200/content/application~1json/schema'
)
_PARAMETER_LOCATION: Final = '#/paths/~1users/post/parameters/0'
_TOTAL: Final = 'X-Total'
_HEADERS_LOCATION: Final = '#/paths/~1users/post/responses/200/headers'


def _media(schema: DumpedSchema, media_type: str = _JSON) -> DumpedSchema:
    return {'content': {media_type: {'schema': schema}}}


def _parameter(
    name: str,
    *,
    location: str = 'query',
    required: bool = False,
    schema: DumpedSchema = _STRING,
) -> DumpedSchema:
    return {
        'name': name,
        'in': location,
        'required': required,
        'schema': schema,
    }


def _operation(
    *,
    body: DumpedSchema | None = None,
    parameters: list[DumpedSchema] | None = None,  # noqa: WPS110
    security: list[DumpedSchema] | None = None,
) -> DumpedSchema:
    operation: DumpedSchema = {'responses': {'200': {'description': 'ok'}}}
    if security is not None:
        operation['security'] = security
    if body is not None:
        operation['requestBody'] = {'required': True, **_media(body)}
    if parameters is not None:
        operation['parameters'] = parameters
    return operation


def _responding(
    schema: DumpedSchema,
    *,
    key: str = 'schema',
) -> DumpedSchema:
    return {
        'responses': {
            '200': {'description': 'ok', 'content': {_JSON: {key: schema}}},
        },
    }


def _spec(paths: DumpedSchema, **components: DumpedSchema) -> DumpedSchema:
    return {
        'openapi': '3.1.0',
        'info': {'title': 'test', 'version': '1'},
        'paths': paths,
        'components': components,
    }


def _secured(
    *security: DumpedSchema,
    **schemes: DumpedSchema,
) -> DumpedSchema:
    return _spec(
        {'/users': {'post': _operation(security=list(security))}},
        securitySchemes=schemes,
    )


_ROOT_SECURED: Final[DumpedSchema] = {
    **_spec(
        {'/users': {'post': _operation()}},
        securitySchemes={'token': _TOKEN},
    ),
    'security': [{'token': []}],
}


def _ref(section: str, name: str) -> DumpedSchema:
    return {'$ref': f'#/components/{section}/{name}'}


def _node() -> DumpedSchema:
    return {'type': 'object', 'properties': {'next': _ref('schemas', 'Node')}}


def _dynamic_ref(name: str) -> DumpedSchema:
    return {'$dynamicRef': f'#/components/schemas/{name}'}


def _beside_node(properties: DumpedSchema, **keywords: object) -> DumpedSchema:
    return {
        'type': 'object',
        'properties': {**properties, 'node': _ref('schemas', 'Node')},
        **keywords,
    }


def _annotations() -> dict[str, object]:
    return {
        'title': 'User',
        'description': 'A user',
        'deprecated': True,
        'default': {},
        'examples': [{}],
    }


def _matching(pattern: str) -> DumpedSchema:
    return {'type': 'string', 'pattern': pattern}


def _listing(name: str) -> DumpedSchema:
    return {'type': 'array', 'items': _ref('schemas', name)}


def _object(**properties: DumpedSchema) -> DumpedSchema:
    return {'type': 'object', 'properties': properties}


def _header(
    *,
    required: bool = True,
    schema: DumpedSchema = _STRING,
) -> DumpedSchema:
    return {'required': required, 'schema': schema}


def _serialized(
    *,
    location: str = 'query',
    schema: DumpedSchema = _ARRAY,
    **fields: str | bool,
) -> DumpedSchema:
    described = {**_parameter('q', location=location, schema=schema), **fields}
    return _spec({'/users': {'post': _operation(parameters=[described])}})


def _receiving(body: DumpedSchema, **schemas: DumpedSchema) -> DumpedSchema:
    return _spec({'/users': {'post': _operation(body=body)}}, schemas=schemas)


def _nested(schema: DumpedSchema, depth: int = 10) -> dict[str, DumpedSchema]:
    names = [f'Level{level}' for level in range(depth)]
    levels = {
        name: {'type': 'array', 'items': _ref('schemas', target)}
        for target, name in itertools.pairwise(names)
    }
    return {'Level0': schema, **levels}


def _top(depth: int) -> str:
    last = depth - 1
    return f'Level{last}'


def _receiving_nested(schema: DumpedSchema, *, depth: int) -> DumpedSchema:
    return _receiving(
        _ref('schemas', _top(depth)),
        **_nested(schema, depth=depth),
    )


def _user(tags: DumpedSchema) -> DumpedSchema:
    return {
        'type': 'object',
        'properties': {
            'friend': _ref('schemas', 'User'),
            'parent': {
                'anyOf': [_ref('schemas', 'User'), _ref('schemas', 'Nothing')],
            },
            'parents': {
                'type': 'array',
                'prefixItems': [
                    _ref('schemas', 'User'),
                    _ref('schemas', 'Nothing'),
                ],
            },
            'tags': tags,
        },
    }


def _sending(headers: DumpedSchema, **components: DumpedSchema) -> DumpedSchema:
    response = {'description': 'ok', 'headers': headers}
    return _spec(
        {'/users': {'post': {'responses': {'200': response}}}},
        headers=components,
    )


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        pytest.param(
            _spec({'/users': {'get': _operation()}}),
            _spec({'/users': {'get': _operation(), 'post': _operation()}}),
            id='operation-added',
        ),
        pytest.param(
            _spec({'/users': {'summary': 'Users', 'get': _operation()}}),
            _spec({'/users': {'get': _operation()}}),
            id='non-operation-key-removed',
        ),
        pytest.param(
            _spec({
                '/users/{id}': {
                    'get': _operation(
                        parameters=[
                            {
                                'name': 'id',
                                'in': 'path',
                                'required': True,
                                'schema': _INTEGER,
                            },
                        ],
                    ),
                },
            }),
            _spec({
                '/users/{user_id}': {
                    'get': _operation(
                        parameters=[
                            {
                                'name': 'user_id',
                                'in': 'path',
                                'required': True,
                                'schema': _INTEGER,
                            },
                        ],
                    ),
                },
            }),
            id='path-parameter-renamed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {
                        'requestBody': _media(_STRING),
                        'responses': {'200': _media(_STRING)},
                    },
                },
            }),
            _spec({
                '/users': {
                    'post': {
                        'requestBody': {
                            'content': {
                                _JSON: {'schema': _STRING},
                                'application/xml': {'schema': _INTEGER},
                            },
                        },
                        'responses': {
                            '200': {
                                'content': {
                                    _JSON: {'schema': _STRING},
                                    'application/xml': {'schema': _INTEGER},
                                },
                            },
                        },
                    },
                },
            }),
            id='media-type-added',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': {
                        'responses': {
                            '200': _media(_STRING),
                            '404': _media(_STRING),
                        },
                    },
                },
            }),
            _spec({
                '/users': {'get': {'responses': {'200': _media(_STRING)}}},
            }),
            id='documented-status-removed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': {
                        'responses': {
                            '4XX': _media(_STRING),
                            'default': _media(_INTEGER),
                        },
                    },
                },
            }),
            _spec({
                '/users': {
                    'get': {
                        'responses': {
                            '404': _media(_STRING),
                            '500': _media(_INTEGER),
                        },
                    },
                },
            }),
            id='status-covered-by-range-or-default',
        ),
        pytest.param(
            _spec({'/users': {'get': {'responses': {'200': _media(_STRING)}}}}),
            _spec({
                '/users': {
                    'get': {
                        'responses': {
                            '200': _media(_STRING),
                            'x-internal': {'owner': 'team'},
                        },
                    },
                },
            }),
            id='responses-extension-added',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {
                        'requestBody': {
                            'content': {
                                _JSON: {'schema': _STRING},
                                'text/plain': {'schema': _STRING},
                            },
                        },
                        'responses': {},
                    },
                },
            }),
            _spec({
                '/users': {
                    'post': {
                        'requestBody': {
                            'content': {
                                'application/*': {'schema': _STRING},
                                '*/*': {'schema': _STRING},
                            },
                        },
                        'responses': {},
                    },
                },
            }),
            id='request-media-type-covered-by-range',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {
                        'requestBody': _media(_STRING),
                        'responses': {'200': _media(_STRING)},
                    },
                },
            }),
            _spec({
                '/users': {
                    'post': {
                        'requestBody': _media(
                            _STRING,
                            'Application/JSON; charset=utf-8',
                        ),
                        'responses': {
                            '200': _media(
                                _STRING,
                                'Application/JSON; charset=utf-8',
                            ),
                        },
                    },
                },
            }),
            id='media-type-written-differently',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': {
                        'responses': {
                            '200': {
                                'content': {
                                    'application/*': {'schema': _STRING},
                                    '*/*': {'schema': _STRING},
                                },
                            },
                        },
                    },
                },
            }),
            _spec({'/users': {'get': {'responses': {'200': _media(_STRING)}}}}),
            id='response-media-type-range-narrowed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': {
                        'responses': {
                            'default': _media(_STRING),
                            'x-internal': _media(_STRING, 'application/xml'),
                        },
                    },
                },
            }),
            _spec({
                '/users': {'get': {'responses': {'default': _media(_STRING)}}},
            }),
            id='responses-extension-removed',
        ),
        pytest.param(
            _spec({'/users': {'get': _operation()}}),
            _spec({
                '/users': {'get': _operation(parameters=[_parameter('q')])},
            }),
            id='optional-parameter-added',
        ),
        pytest.param(
            _spec(
                {'/users': {'get': _operation(parameters=[_parameter('q')])}},
            ),
            _spec(
                {
                    '/users': {
                        'get': _operation(parameters=[_ref('parameters', 'Q')]),
                    },
                },
                parameters={
                    'Q': _ref('parameters', 'Shared'),
                    'Shared': _parameter('q'),
                },
            ),
            id='parameter-moved-to-components',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': _operation(
                        parameters=[_parameter('q', required=True)],
                    ),
                },
            }),
            _spec({
                '/users': {
                    'parameters': [_parameter('q')],
                    'get': _operation(),
                },
            }),
            id='parameter-became-optional',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': _operation(
                        parameters=[
                            _parameter(
                                'X-Token',
                                location='header',
                                required=True,
                            ),
                        ],
                    ),
                },
            }),
            _spec({
                '/users': {
                    'get': _operation(
                        parameters=[
                            _parameter(
                                'x-token',
                                location='header',
                                required=True,
                            ),
                        ],
                    ),
                },
            }),
            id='header-parameter-case-changed',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation(body=_STRING)}}),
            _spec({
                '/users': {
                    'post': _operation(body={'type': ['string', 'integer']}),
                },
            }),
            id='request-schema-widened',
        ),
        pytest.param(
            _spec({
                '/users': {'get': _responding({'type': ['string', 'null']})},
            }),
            _spec({'/users': {'get': _responding(_STRING)}}),
            id='response-schema-narrowed',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation(body=_STRING)}}),
            _spec({
                '/users': {'post': _operation(body={'anyOf': [_STRING]})},
            }),
            id='schema-written-differently',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'get': _operation(
                        parameters=[_parameter('q', schema={'enum': ['a']})],
                    ),
                },
            }),
            _spec({
                '/users': {'get': _operation(parameters=[_parameter('q')])},
            }),
            id='parameter-schema-widened',
        ),
        pytest.param(
            _spec({'/users': {'get': _responding(_STRING)}}),
            _spec({'/users': {'get': _responding(_STRING, key='itemSchema')}}),
            id='response-schema-became-item-schema',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured(token=_TOKEN),
            id='security-removed',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured({'token': []}, {'jwt': []}, token=_TOKEN, jwt=_BEARER),
            id='security-alternative-added',
        ),
        pytest.param(
            _secured({'token': []}, {'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured(
                {'api_key': []},
                {'bearer': []},
                api_key={**_TOKEN, 'name': 'x-token', 'description': 'Key'},
                bearer={**_BEARER, 'scheme': 'bearer'},
            ),
            id='security-scheme-renamed',
        ),
        pytest.param(
            _secured({'oauth': ['read', 'write']}, oauth=_OAUTH),
            _secured({'oauth': ['read']}, oauth=_OAUTH),
            id='security-scope-removed',
        ),
        pytest.param(
            _ROOT_SECURED,
            _secured({'token': []}, token=_TOKEN),
            id='security-moved-to-operation',
        ),
        pytest.param(
            _secured({'token': [], 'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured({'token': []}, token=_TOKEN, jwt=_BEARER),
            id='security-scheme-removed-from-requirement',
        ),
        pytest.param(
            _secured(
                {'first': ['admin'], 'second': []},
                first=_BEARER,
                second=_BEARER,
            ),
            _secured({'first': ['admin']}, first=_BEARER),
            id='security-same-credential-twice',
        ),
        pytest.param(
            _sending({}),
            _sending({_TOTAL: _header()}),
            id='response-header-added',
        ),
        pytest.param(
            _sending({_TOTAL: _header(required=False)}),
            _sending({}),
            id='optional-response-header-removed',
        ),
        pytest.param(
            _sending({_TOTAL: _header(required=False)}),
            _sending({_TOTAL: _header()}),
            id='response-header-became-required',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({'x-total': _header()}),
            id='response-header-name-case-changed',
        ),
        pytest.param(
            _sending({_TOTAL: _header(schema={'type': ['string', 'null']})}),
            _sending({_TOTAL: _header()}),
            id='response-header-schema-narrowed',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({_TOTAL: _ref('headers', 'Total')}, Total=_header()),
            id='response-header-moved-to-components',
        ),
        pytest.param(
            _sending({'Set-Cookie: token': _header()}),
            _sending({'set-cookie: token': _header()}),
            id='response-cookie-header-name-case-changed',
        ),
        pytest.param(
            _sending({'Content-Type': _header()}),
            _sending({}),
            id='response-content-type-header-removed',
        ),
        pytest.param(
            _serialized(),
            _serialized(style='form', explode=True),
            id='parameter-default-serialization-written',
        ),
        pytest.param(
            _serialized(location='header'),
            _serialized(location='header', style='simple', explode=False),
            id='header-parameter-default-serialization-written',
        ),
        pytest.param(
            _serialized(style='pipeDelimited'),
            _serialized(style='pipeDelimited', explode=False),
            id='parameter-default-explode-follows-style',
        ),
        pytest.param(
            _serialized(),
            _serialized(allowReserved=True, allowEmptyValue=True),
            id='parameter-serialization-relaxed',
        ),
        pytest.param(
            _serialized(location='cookie'),
            _serialized(location='cookie', style='form', explode=True),
            id='cookie-parameter-default-serialization-written',
        ),
        pytest.param(
            _serialized(location='cookie', style='cookie'),
            _serialized(location='cookie', style='cookie', explode=True),
            id='parameter-default-explode-follows-cookie-style',
        ),
        pytest.param(
            _serialized(schema=_STRING),
            _serialized(schema=_STRING, style='pipeDelimited'),
            id='scalar-parameter-style-changed',
        ),
        pytest.param(
            _serialized(schema=_STRING),
            _serialized(schema=_STRING, explode=False),
            id='scalar-parameter-explode-changed',
        ),
        pytest.param(
            _receiving(_UNCOMPARABLE),
            _receiving(_UNCOMPARABLE),
            id='uncomparable-schema-unchanged',
        ),
        pytest.param(
            _receiving(_ref('schemas', 'Tag'), Tag=_UNCOMPARABLE),
            _receiving(_ref('schemas', 'Tag'), Tag=_UNCOMPARABLE),
            id='uncomparable-reference-target-unchanged',
        ),
    ],
)
def test_compatible(*, old: DumpedSchema, new: DumpedSchema) -> None:
    """Ensures that compatible changes are not reported."""
    assert find_breaking_changes(old, new) == []


def _change(
    location: str,
    message: str,
    *,
    direction: Literal['request', 'response'] = 'request',
    level: Literal['breaking', 'unknown'] = 'breaking',
) -> Change:
    return Change(
        level=level,
        direction=direction,
        location=location,
        message=message,
        operations=('POST /users',),
    )


@pytest.mark.parametrize(
    ('old', 'new', 'expected'),
    [
        pytest.param(
            _spec({'/users': {'get': _operation(), 'post': _operation()}}),
            _spec({'/users': {'get': _operation()}}),
            [_change('#/paths/~1users/post', 'operation removed')],
            id='one-operation-removed',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation()}}),
            _spec({}),
            [_change('#/paths/~1users/post', 'operation removed')],
            id='path-removed',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation()}}),
            _spec({'/users': {'post': _operation(body=_STRING)}}),
            [
                _change(
                    '#/paths/~1users/post/requestBody',
                    'required request body added',
                ),
            ],
            id='required-request-body-added',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {'requestBody': _media(_STRING), 'responses': {}},
                },
            }),
            _spec({
                '/users': {
                    'post': {
                        'requestBody': {'required': True, **_media(_STRING)},
                        'responses': {},
                    },
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/requestBody',
                    'request body became required',
                ),
            ],
            id='request-body-became-required',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation(body=_STRING)}}),
            _spec({'/users': {'post': _operation()}}),
            [
                _change(
                    '#/paths/~1users/post/requestBody',
                    'request body removed',
                ),
            ],
            id='request-body-removed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {'requestBody': _media(_STRING), 'responses': {}},
                },
            }),
            _spec({
                '/users': {
                    'post': {
                        'requestBody': _media(_STRING, 'application/xml'),
                        'responses': {},
                    },
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/requestBody/content/application~1json',
                    'media type removed',
                ),
            ],
            id='request-media-type-removed',
        ),
        pytest.param(
            _spec({
                '/users': {'post': {'responses': {'200': _media(_STRING)}}},
            }),
            _spec({
                '/users': {'post': {'responses': {'201': _media(_STRING)}}},
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/201',
                    'status code added',
                    direction='response',
                ),
            ],
            id='status-code-added',
        ),
        pytest.param(
            _spec({
                '/users': {'post': {'responses': {'200': _media(_STRING)}}},
            }),
            _spec({
                '/users': {
                    'post': {
                        'responses': {
                            '200': _media(_STRING, 'application/xml'),
                        },
                    },
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/200/content/application~1json',
                    'media type removed',
                    direction='response',
                ),
            ],
            id='response-media-type-removed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {
                        'responses': {
                            '400': _media(_STRING),
                            '404': _media(_STRING),
                        },
                    },
                },
            }),
            _spec({
                '/users': {'post': {'responses': {'4XX': _media(_STRING)}}},
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/4XX',
                    'status code range added',
                    direction='response',
                ),
            ],
            id='status-code-range-added',
        ),
        pytest.param(
            _spec({
                '/users': {'post': {'responses': {'200': _media(_STRING)}}},
            }),
            _spec({
                '/users': {
                    'post': {
                        'responses': {
                            '200': _media(_STRING),
                            'default': _media(_STRING),
                        },
                    },
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/default',
                    'default response added',
                    direction='response',
                ),
            ],
            id='default-response-added',
        ),
        pytest.param(
            _spec({
                '/users': {'post': {'responses': {'200': _media(_STRING)}}},
            }),
            _spec({
                '/users': {
                    'post': {'responses': {'200': _media(_STRING, '*/*')}},
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/200/content/application~1json',
                    'media type removed',
                    direction='response',
                ),
            ],
            id='response-media-type-replaced-by-range',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': {
                        'responses': {
                            '404': _media(_STRING),
                            '4XX': _media(_STRING, 'application/xml'),
                        },
                    },
                },
            }),
            _spec({
                '/users': {
                    'post': {
                        'responses': {
                            '4XX': _media(_STRING, 'application/xml'),
                        },
                    },
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/404/content/application~1json',
                    'media type removed',
                    direction='response',
                ),
            ],
            id='status-code-replaced-by-range',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation()}}),
            _spec({
                '/users': {
                    'post': _operation(
                        parameters=[_parameter('q', required=True)],
                    ),
                },
            }),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'required query parameter "q" added',
                ),
            ],
            id='required-parameter-added',
        ),
        pytest.param(
            _spec({
                '/users': {'post': _operation(parameters=[_parameter('q')])},
            }),
            _spec({
                '/users': {
                    'post': _operation(
                        parameters=[_parameter('q', required=True)],
                    ),
                },
            }),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'query parameter "q" became required',
                ),
            ],
            id='parameter-became-required',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'parameters': [_parameter('q')],
                    'post': _operation(),
                },
            }),
            _spec({'/users': {'post': _operation()}}),
            [
                _change(
                    '#/paths/~1users/parameters/0',
                    'query parameter "q" removed',
                ),
            ],
            id='parameter-removed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'parameters': [_parameter('q')],
                    'post': _operation(),
                },
            }),
            _spec({
                '/users': {
                    'parameters': [_parameter('q')],
                    'post': _operation(
                        parameters=[_parameter('q', required=True)],
                    ),
                },
            }),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'query parameter "q" became required',
                ),
            ],
            id='operation-parameter-overrides-path-item',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation(body=_STRING)}}),
            _spec({'/users': {'post': _operation(body=_INTEGER)}}),
            [
                _change(
                    _BODY_LOCATION,
                    'schema accepts fewer values',
                ),
            ],
            id='request-schema-narrowed',
        ),
        pytest.param(
            _spec({'/users': {'post': _responding(_STRING)}}),
            _spec({
                '/users': {'post': _responding({'type': ['string', 'null']})},
            }),
            [
                _change(
                    _RESPONSE_LOCATION,
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='response-schema-widened',
        ),
        pytest.param(
            _spec({
                '/users': {'post': _operation(parameters=[_parameter('q')])},
            }),
            _spec({
                '/users': {
                    'post': _operation(
                        parameters=[_parameter('q', schema={'enum': ['a']})],
                    ),
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/parameters/0/schema',
                    'schema accepts fewer values',
                ),
            ],
            id='parameter-schema-narrowed',
        ),
        pytest.param(
            _spec(
                {
                    '/users/{user_id}': {
                        'post': _operation(
                            body={'$ref': '#/components/schemas/User'},
                        ),
                    },
                },
                schemas={'User': {'type': 'object'}},
            ),
            _spec(
                {
                    '/users/{user_id}': {
                        'post': _operation(
                            body={'$ref': '#/components/schemas/User'},
                        ),
                    },
                },
                schemas={'User': {'type': 'object', 'required': ['name']}},
            ),
            [
                Change(
                    level='breaking',
                    direction='request',
                    location=_USER_LOCATION,
                    message='schema accepts fewer values',
                    operations=('POST /users/{user_id}',),
                ),
            ],
            id='referenced-schema-narrowed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': _operation(
                        body={'type': 'string', 'pattern': '^a+$'},
                    ),
                },
            }),
            _spec({
                '/users': {
                    'post': _operation(
                        body={'type': 'string', 'pattern': '^(a|b)+$'},
                    ),
                },
            }),
            [
                _change(
                    _BODY_LOCATION,
                    'schema changed',
                    level='unknown',
                ),
            ],
            id='schema-change-not-proven',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': _operation(
                        body=_UNCOMPARABLE,
                    ),
                },
            }),
            _spec({
                '/users': {
                    'post': _operation(
                        body={'type': 'string', 'pattern': r'ab\Z'},
                    ),
                },
            }),
            [
                _change(
                    _BODY_LOCATION,
                    'schema changed',
                    level='unknown',
                ),
            ],
            id='pattern-not-supported',
        ),
        pytest.param(
            _spec({'/users': {'post': _responding(_STRING, key='itemSchema')}}),
            _spec({
                '/users': {
                    'post': _responding(
                        {'type': ['string', 'null']},
                        key='itemSchema',
                    ),
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/responses/200/content/application~1json/itemSchema',
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='response-item-schema-widened',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation(body=_STRING)}}),
            _spec({
                '/users': {
                    'post': {
                        **_operation(),
                        'requestBody': {
                            'required': True,
                            **_media(_INTEGER, '*/*'),
                        },
                    },
                },
            }),
            [
                _change(
                    '#/paths/~1users/post/requestBody/content/*~1*/schema',
                    'schema accepts fewer values',
                ),
            ],
            id='request-schema-narrowed-under-range',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        'post': _operation(
                            parameters=[_ref('parameters', 'Q')],
                        ),
                    },
                },
                parameters={'Q': _parameter('q')},
            ),
            _spec(
                {
                    '/users': {
                        'post': _operation(
                            parameters=[_ref('parameters', 'Q')],
                        ),
                    },
                },
                parameters={'Q': _parameter('q', required=True)},
            ),
            [
                _change(
                    '#/components/parameters/Q',
                    'query parameter "q" became required',
                ),
            ],
            id='referenced-parameter-became-required',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        'post': {
                            **_operation(),
                            'requestBody': _ref('requestBodies', 'User'),
                        },
                    },
                },
                requestBodies={'User': _media(_STRING)},
            ),
            _spec(
                {
                    '/users': {
                        'post': {
                            **_operation(),
                            'requestBody': _ref('requestBodies', 'User'),
                        },
                    },
                },
                requestBodies={'User': _media(_INTEGER)},
            ),
            [
                _change(
                    '#/components/requestBodies/User/content/application~1json/schema',
                    'schema accepts fewer values',
                ),
            ],
            id='referenced-request-body-schema-narrowed',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        'post': {'responses': {'200': _ref('responses', 'Ok')}},
                    },
                },
                responses={'Ok': {'description': 'ok', **_media(_STRING)}},
            ),
            _spec(
                {
                    '/users': {
                        'post': {'responses': {'200': _ref('responses', 'Ok')}},
                    },
                },
                responses={
                    'Ok': {
                        'description': 'ok',
                        'content': {_JSON: _ref('mediaTypes', 'Text')},
                    },
                },
                mediaTypes={'Text': {'schema': _INTEGER}},
            ),
            [
                _change(
                    '#/components/mediaTypes/Text/schema',
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='referenced-response-schema-widened',
        ),
        pytest.param(
            _spec(
                {'/users': _ref('pathItems', 'Users')},
                pathItems={
                    'Users': {'get': _operation(), 'post': _operation()},
                },
            ),
            _spec(
                {'/users': _ref('pathItems', 'Users')},
                pathItems={'Users': {'get': _operation()}},
            ),
            [
                _change(
                    '#/components/pathItems/Users/post',
                    'operation removed',
                ),
            ],
            id='referenced-path-item-operation-removed',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        **_ref('pathItems', 'Users'),
                        'post': _operation(),
                    },
                },
                pathItems={'Users': {'get': _operation()}},
            ),
            _spec(
                {'/users': _ref('pathItems', 'Users')},
                pathItems={'Users': {'get': _operation()}},
            ),
            [_change('#/paths/~1users/post', 'operation removed')],
            id='operation-next-to-path-item-reference-removed',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        **_ref('pathItems', 'Users'),
                        'parameters': [_parameter('q')],
                    },
                },
                pathItems={'Users': {'post': _operation()}},
            ),
            _spec(
                {
                    '/users': {
                        **_ref('pathItems', 'Users'),
                        'parameters': [_parameter('q', required=True)],
                    },
                },
                pathItems={'Users': {'post': _operation()}},
            ),
            [
                _change(
                    '#/paths/~1users/parameters/0',
                    'query parameter "q" became required',
                ),
            ],
            id='parameter-next-to-path-item-reference-became-required',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation()}}),
            _secured({'token': []}, token=_TOKEN),
            [_change(_SECURITY_LOCATION, 'authentication became required')],
            id='security-added',
        ),
        pytest.param(
            _secured({'token': []}, {'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured({'jwt': []}, token=_TOKEN, jwt=_BEARER),
            [
                _change(
                    _SECURITY_LOCATION,
                    'authentication with "token" is no longer accepted',
                ),
            ],
            id='security-alternative-removed',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured({'token': [], 'jwt': []}, token=_TOKEN, jwt=_BEARER),
            [
                _change(
                    _SECURITY_LOCATION,
                    'authentication with "token" is no longer accepted',
                ),
            ],
            id='security-scheme-added-to-requirement',
        ),
        pytest.param(
            _secured({'token': []}, token=_TOKEN),
            _secured({'token': []}, token={**_TOKEN, 'name': 'X-Key'}),
            [
                _change(
                    _SECURITY_LOCATION,
                    'authentication with "token" is no longer accepted',
                ),
            ],
            id='security-scheme-changed',
        ),
        pytest.param(
            _secured({'token': []}, token={**_TOKEN, 'in': 'cookie'}),
            _secured(
                {'token': []},
                token={**_TOKEN, 'in': 'cookie', 'name': 'x-token'},
            ),
            [
                _change(
                    _SECURITY_LOCATION,
                    'authentication with "token" is no longer accepted',
                ),
            ],
            id='security-cookie-name-case-changed',
        ),
        pytest.param(
            _secured({'oauth': ['read']}, oauth=_OAUTH),
            _secured({'oauth': ['read', 'write']}, oauth=_OAUTH),
            [
                _change(
                    _SECURITY_LOCATION,
                    'authentication with "oauth" is no longer accepted',
                ),
            ],
            id='security-scope-added',
        ),
        pytest.param(
            _spec({'/users': {'post': _operation()}}),
            _ROOT_SECURED,
            [_change('#/security', 'authentication became required')],
            id='root-security-added',
        ),
        pytest.param(
            _secured({}, {'token': []}, token=_TOKEN),
            _secured({'token': []}, token=_TOKEN),
            [_change(_SECURITY_LOCATION, 'authentication became required')],
            id='security-anonymous-alternative-removed',
        ),
        pytest.param(
            _secured({'token': [], 'jwt': []}, token=_TOKEN, jwt=_BEARER),
            _secured(
                {'token': [], 'oauth': []},
                token=_TOKEN,
                jwt=_BEARER,
                oauth=_OAUTH,
            ),
            [
                _change(
                    _SECURITY_LOCATION,
                    'authentication with "token" and "jwt" '
                    'is no longer accepted',
                ),
            ],
            id='security-scheme-replaced-in-requirement',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({}),
            [
                _change(
                    f'{_HEADERS_LOCATION}/X-Total',
                    'required response header "X-Total" removed',
                    direction='response',
                ),
            ],
            id='required-response-header-removed',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({_TOTAL: _header(required=False)}),
            [
                _change(
                    f'{_HEADERS_LOCATION}/X-Total',
                    'response header "X-Total" became optional',
                    direction='response',
                ),
            ],
            id='response-header-became-optional',
        ),
        pytest.param(
            _sending({_TOTAL: _header()}),
            _sending({_TOTAL: _header(schema={'type': ['string', 'null']})}),
            [
                _change(
                    f'{_HEADERS_LOCATION}/X-Total/schema',
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='response-header-schema-widened',
        ),
        pytest.param(
            _sending({_TOTAL: _ref('headers', 'Total')}, Total=_header()),
            _sending(
                {_TOTAL: _ref('headers', 'Total')},
                Total=_header(required=False),
            ),
            [
                _change(
                    '#/components/headers/Total',
                    'response header "X-Total" became optional',
                    direction='response',
                ),
            ],
            id='response-header-behind-reference-became-optional',
        ),
        pytest.param(
            _sending({'Set-Cookie: Token': _header()}),
            _sending({'Set-Cookie: token': _header()}),
            [
                _change(
                    f'{_HEADERS_LOCATION}/Set-Cookie: Token',
                    'required response header "Set-Cookie: Token" removed',
                    direction='response',
                ),
            ],
            id='response-cookie-name-case-changed',
        ),
        pytest.param(
            _serialized(),
            _serialized(style='pipeDelimited'),
            [_change(_PARAMETER_LOCATION, 'query parameter "q" style changed')],
            id='parameter-style-changed',
        ),
        pytest.param(
            _serialized(),
            _serialized(explode=False),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'query parameter "q" explode changed',
                ),
            ],
            id='parameter-explode-changed',
        ),
        pytest.param(
            _serialized(allowReserved=True),
            _serialized(),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'query parameter "q" no longer allows reserved characters',
                ),
            ],
            id='parameter-reserved-characters-disallowed',
        ),
        pytest.param(
            _serialized(allowEmptyValue=True),
            _serialized(allowEmptyValue=False),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'query parameter "q" no longer allows empty values',
                ),
            ],
            id='parameter-empty-value-disallowed',
        ),
        pytest.param(
            _serialized(location='path', schema=_STRING),
            _serialized(location='path', schema=_STRING, style='label'),
            [_change(_PARAMETER_LOCATION, 'path parameter "q" style changed')],
            id='scalar-path-parameter-style-changed',
        ),
        pytest.param(
            _serialized(schema=_UNCOMPARABLE),
            _serialized(schema=_UNCOMPARABLE, explode=False),
            [
                _change(
                    _PARAMETER_LOCATION,
                    'query parameter "q" explode changed',
                ),
            ],
            id='parameter-with-uncomparable-schema-explode-changed',
        ),
        pytest.param(
            _serialized(schema=_STRING, explode=False),
            _serialized(),
            [
                _change(
                    f'{_PARAMETER_LOCATION}/schema',
                    'schema accepts fewer values',
                ),
            ],
            id='scalar-parameter-became-array',
        ),
        pytest.param(
            _receiving({'type': 'object', 'properties': {'name': _STRING}}),
            _receiving({
                'type': 'object',
                'properties': {'name': {**_STRING, 'maxLength': 5}},
            }),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/name',
                    'schema accepts fewer values',
                ),
            ],
            id='property-schema-narrowed',
        ),
        pytest.param(
            _receiving(_ARRAY),
            _receiving({'type': 'array', 'items': {**_STRING, 'maxLength': 5}}),
            [
                _change(
                    f'{_BODY_LOCATION}/items',
                    'schema accepts fewer values',
                ),
            ],
            id='array-items-schema-narrowed',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        'post': _operation(body=_ref('schemas', 'User')),
                        'put': _operation(body=_ref('schemas', 'User')),
                    },
                },
                schemas={'User': {'type': 'object', 'properties': {}}},
            ),
            _spec(
                {
                    '/users': {
                        'post': _operation(body=_ref('schemas', 'User')),
                        'put': _operation(body=_ref('schemas', 'User')),
                    },
                },
                schemas={'User': {'type': 'object', 'required': ['name']}},
            ),
            [
                Change(
                    level='breaking',
                    direction='request',
                    location=_USER_LOCATION,
                    message='schema accepts fewer values',
                    operations=('POST /users', 'PUT /users'),
                ),
            ],
            id='shared-schema-narrowed',
        ),
        pytest.param(
            _receiving({'type': 'object', 'additionalProperties': _STRING}),
            _receiving({
                'type': 'object',
                'additionalProperties': {**_STRING, 'maxLength': 5},
            }),
            [
                _change(
                    f'{_BODY_LOCATION}/additionalProperties',
                    'schema accepts fewer values',
                ),
            ],
            id='additional-properties-schema-narrowed',
        ),
        pytest.param(
            _receiving(_ref('schemas', 'Tags'), Tags=_ARRAY),
            _receiving({**_ref('schemas', 'Tags'), 'minItems': 1}, Tags=_ARRAY),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='keyword-added-next-to-reference',
        ),
        pytest.param(
            _receiving(
                {
                    'type': 'object',
                    'properties': {'tags': _ref('schemas', 'Tags')},
                },
                Tags=_ARRAY,
                Tag={**_ARRAY, 'maxItems': 1},
            ),
            _receiving(
                {
                    'type': 'object',
                    'properties': {'tags': _ref('schemas', 'Tag')},
                },
                Tags=_ARRAY,
                Tag={**_ARRAY, 'maxItems': 1},
            ),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/tags',
                    'schema accepts fewer values',
                ),
            ],
            id='property-reference-replaced',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        'post': {
                            **_operation(body=_ref('schemas', 'User')),
                            **_responding(_ref('schemas', 'User')),
                        },
                    },
                },
                schemas={
                    'User': {
                        'type': 'object',
                        'properties': {
                            'name': _STRING,
                            'tags': {**_ARRAY, 'minItems': 1},
                        },
                        'required': ['name'],
                    },
                },
            ),
            _spec(
                {
                    '/users': {
                        'post': {
                            **_operation(body=_ref('schemas', 'User')),
                            **_responding(_ref('schemas', 'User')),
                        },
                    },
                },
                schemas={
                    'User': {
                        'type': 'object',
                        'properties': {
                            'name': {**_STRING, 'maxLength': 5},
                            'tags': _ARRAY,
                        },
                        'required': ['name', 'tags'],
                    },
                },
            ),
            [
                _change(_USER_LOCATION, 'schema accepts fewer values'),
                _change(
                    f'{_USER_LOCATION}/properties/tags',
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='schema-narrowed-for-requests-and-widened-for-responses',
        ),
        pytest.param(
            _spec(
                {
                    '/users': {
                        'post': {
                            **_operation(body=_ref('schemas', 'User')),
                            **_responding(_ref('schemas', 'User')),
                        },
                    },
                },
                schemas={
                    'User': {
                        'type': 'object',
                        'properties': {
                            'name': _STRING,
                            'tags': {**_ARRAY, 'minItems': 1},
                        },
                    },
                },
            ),
            _spec(
                {
                    '/users': {
                        'post': {
                            **_operation(body=_ref('schemas', 'User')),
                            **_responding(_ref('schemas', 'User')),
                        },
                    },
                },
                schemas={
                    'User': {
                        'type': 'object',
                        'properties': {
                            'name': {**_STRING, 'maxLength': 5},
                            'tags': _ARRAY,
                        },
                    },
                },
            ),
            [
                _change(
                    f'{_USER_LOCATION}/properties/name',
                    'schema accepts fewer values',
                ),
                _change(
                    f'{_USER_LOCATION}/properties/tags',
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='properties-narrowed-for-requests-and-widened-for-responses',
        ),
        *[
            pytest.param(
                _receiving({
                    **_object(name=_STRING),
                    'patternProperties': {'^x': reference_like},
                    'minProperties': 1,
                }),
                _receiving({
                    **_object(name={**_STRING, 'maxLength': 5}),
                    'patternProperties': {'^x': reference_like},
                }),
                [
                    _change(
                        f'{_BODY_LOCATION}/properties/name',
                        'schema accepts fewer values',
                    ),
                ],
                id=f'property-narrowed-next-to-reference-like-{keyword}',
            )
            for keyword, reference_like in (
                ('const', {'const': _ref('schemas', 'Missing')}),
                ('enum', {'enum': [_ref('schemas', 'Missing')]}),
            )
        ],
        pytest.param(
            _receiving(
                _beside_node({'name': _INTEGER}, allOf=[_dynamic_ref('Limit')]),
                Node=_node(),
                Limit={'maxProperties': 5},
            ),
            _receiving(
                _beside_node({'name': _STRING}, allOf=[_dynamic_ref('Limit')]),
                Node=_node(),
                Limit={'maxProperties': 1},
            ),
            [_change(_BODY_LOCATION, 'schema changed', level='unknown')],
            id='property-and-dynamic-reference-target-changed',
        ),
        pytest.param(
            _receiving_nested(_STRING, depth=_VERY_DEEP),
            _receiving_nested({**_STRING, 'maxLength': 5}, depth=_VERY_DEEP),
            [
                _change(
                    '#/components/schemas/Level455',
                    'schema changed',
                    level='unknown',
                ),
            ],
            id='very-deeply-nested-reference-target-narrowed',
        ),
        pytest.param(
            _receiving(
                {
                    'type': 'object',
                    'properties': {
                        'name': _STRING,
                        'tags': {
                            'type': 'array',
                            'prefixItems': [
                                _ref('schemas', 'Tag'),
                                _ref('schemas', 'Tag'),
                            ],
                        },
                    },
                    'patternProperties': {
                        '^tag': _ref('schemas', 'Tag'),
                        '^label': _ref('schemas', 'Tag'),
                        '^node': _ref('schemas', 'Node'),
                    },
                },
                Tag=_STRING,
                Node={'type': 'array', 'items': _ref('schemas', 'Node')},
            ),
            _receiving(
                {
                    'type': 'object',
                    'properties': {
                        'name': {**_STRING, 'maxLength': 5},
                        'tags': {
                            'type': 'array',
                            'prefixItems': [
                                _ref('schemas', 'Tag'),
                                _ref('schemas', 'Tag'),
                            ],
                        },
                    },
                    'patternProperties': {
                        '^tag': _ref('schemas', 'Tag'),
                        '^label': _ref('schemas', 'Tag'),
                        '^node': _ref('schemas', 'Node'),
                    },
                },
                Tag=_STRING,
                Node={'type': 'array', 'items': _ref('schemas', 'Node')},
            ),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/name',
                    'schema changed',
                    level='unknown',
                ),
            ],
            id='property-narrowed-next-to-references',
        ),
        pytest.param(
            _receiving(
                {
                    'type': 'object',
                    'properties': {'name': _STRING},
                    'allOf': [_ref('schemas', 'Tag')],
                    'required': ['name'],
                },
                Tag={'type': 'object'},
            ),
            _receiving(
                {
                    'type': 'object',
                    'properties': {'name': {**_STRING, 'maxLength': 5}},
                    'allOf': [_ref('schemas', 'Tag')],
                },
                Tag={'type': 'object'},
            ),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/name',
                    'schema accepts fewer values',
                ),
            ],
            id='property-narrowed-and-became-optional-next-to-reference',
        ),
        pytest.param(
            _receiving(
                {
                    **_object(name=_STRING),
                    'dependentSchemas': {'const': _ref('schemas', 'Tag')},
                    'required': ['name'],
                },
                Tag=_STRING,
            ),
            _receiving(
                {
                    **_object(name={**_STRING, 'maxLength': 5}),
                    'dependentSchemas': {'const': _ref('schemas', 'Tag')},
                },
                Tag=_STRING,
            ),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/name',
                    'schema accepts fewer values',
                ),
            ],
            id='property-narrowed-next-to-dependency-named-as-keyword',
        ),
        pytest.param(
            _receiving(
                _object(name=_STRING, const=_ref('schemas', 'Tag')),
                Tag=_STRING,
            ),
            _receiving(
                _object(name={**_STRING, 'maxLength': 5}),
                Tag=_STRING,
            ),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/name',
                    'schema accepts fewer values',
                ),
            ],
            id='property-narrowed-and-property-named-as-keyword-removed',
        ),
        *[
            pytest.param(
                _receiving(
                    {**_ref('schemas', 'User'), keyword: annotation},
                    User=_object(name=_STRING),
                ),
                _receiving(
                    {**_ref('schemas', 'User'), keyword: annotation},
                    User=_object(name={**_STRING, 'maxLength': 5}),
                ),
                [
                    _change(
                        f'{_USER_LOCATION}/properties/name',
                        'schema accepts fewer values',
                    ),
                ],
                id=f'reference-target-narrowed-next-to-{keyword}',
            )
            for keyword, annotation in _annotations().items()
        ],
        pytest.param(
            _receiving(
                {
                    'type': 'object',
                    'properties': {
                        'tags': {'anyOf': [_ref('schemas', 'Tags'), _NOTHING]},
                    },
                },
                Tags=_ARRAY,
            ),
            _receiving(
                {
                    'type': 'object',
                    'properties': {
                        'tags': {'anyOf': [_NOTHING, _ref('schemas', 'Tags')]},
                    },
                },
                Tags={**_ARRAY, 'minItems': 1},
            ),
            [
                _change(
                    '#/components/schemas/Tags',
                    'schema accepts fewer values',
                ),
            ],
            id='optional-reference-target-narrowed',
        ),
        pytest.param(
            _receiving({
                'anyOf': [{**_STRING, 'minLength': 1}, _NOTHING],
                'maxLength': 5,
            }),
            _receiving({'anyOf': [_STRING, _NOTHING], 'maxLength': 3}),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='keyword-next-to-optional-schema-narrowed',
        ),
        pytest.param(
            _receiving({'anyOf': [_STRING, _INTEGER, _NOTHING]}),
            _receiving({
                'anyOf': [_STRING, {**_INTEGER, 'minimum': 0}, _NOTHING],
            }),
            [
                _change(
                    f'{_BODY_LOCATION}/anyOf/1',
                    'schema accepts fewer values',
                ),
            ],
            id='one-of-several-alternatives-narrowed',
        ),
        pytest.param(
            _spec(
                {'/users': {'post': _responding(_ref('schemas', 'User'))}},
                schemas={'User': _user(_ARRAY), 'Nothing': _NOTHING},
            ),
            _spec(
                {'/users': {'post': _responding(_ref('schemas', 'User'))}},
                schemas={
                    'User': _user({**_ARRAY, 'minItems': 1}),
                    'Nothing': _NOTHING,
                },
            ),
            [
                _change(
                    '#/components/schemas/User',
                    'schema changed',
                    direction='response',
                    level='unknown',
                ),
            ],
            id='recursive-response-schema-narrowed',
        ),
        pytest.param(
            _receiving(
                {'anyOf': [_ref('schemas', 'User'), _INTEGER]},
                User=_object(name=_ref('schemas', 'Name')),
                Name=_matching('^[a-z]+$'),
            ),
            _receiving(
                {'anyOf': [_ref('schemas', 'User'), {'type': 'number'}]},
                User=_object(name=_ref('schemas', 'Name')),
                Name=_matching('^[a-c]+$'),
            ),
            [_change(_BODY_LOCATION, 'schema changed', level='unknown')],
            id='alternative-widened-and-nested-reference-target-narrowed',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': _responding({
                        'anyOf': [_matching('^[a-c]+$'), _NOTHING],
                    }),
                },
            }),
            _spec({
                '/users': {
                    'post': _responding({
                        'anyOf': [
                            {**_matching('^[a-c]+$'), 'minLength': 1},
                            _NOTHING,
                            _matching('^[a-z]+$'),
                        ],
                    }),
                },
            }),
            [
                _change(
                    _RESPONSE_LOCATION,
                    'schema changed',
                    direction='response',
                    level='unknown',
                ),
            ],
            id='alternative-narrowed-and-another-added',
        ),
        pytest.param(
            _receiving({
                'anyOf': [
                    _matching('^[a-c]+$'),
                    _matching('^[a-z]+$'),
                    _NOTHING,
                ],
            }),
            _receiving({
                'anyOf': [{**_matching('^[a-c]+$'), 'title': 'Name'}, _NOTHING],
            }),
            [_change(_BODY_LOCATION, 'schema changed', level='unknown')],
            id='alternative-annotated-and-another-removed',
        ),
        pytest.param(
            _receiving(
                _object(
                    owner=_ref('schemas', 'User'),
                    members=_listing('User'),
                ),
                User=_object(age=_INTEGER),
            ),
            _receiving(
                _object(
                    owner=_ref('schemas', 'User'),
                    members=_listing('User'),
                ),
                User=_object(age={**_INTEGER, 'minimum': 0}),
            ),
            [
                _change(
                    f'{_USER_LOCATION}/properties/age',
                    'schema accepts fewer values',
                ),
            ],
            id='component-changed-behind-property-and-array',
        ),
        pytest.param(
            _receiving(_object(flag={'const': 1}, name=_STRING)),
            _receiving(_object(flag={'const': True}, name=_STRING)),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/flag',
                    'schema accepts fewer values',
                ),
            ],
            id='property-number-replaced-with-equal-boolean',
        ),
        pytest.param(
            _receiving({
                'type': 'array',
                'prefixItems': [_STRING],
                'items': {},
            }),
            _receiving(_ARRAY),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='first-item-schema-moved-to-items',
        ),
        pytest.param(
            _receiving({**_object(name=_STRING), 'additionalProperties': {}}),
            _receiving({'type': 'object', 'additionalProperties': _STRING}),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='property-schema-moved-to-additional-properties',
        ),
        pytest.param(
            _receiving({
                'type': 'object',
                'patternProperties': {'^name': _STRING},
                'additionalProperties': {},
            }),
            _receiving({'type': 'object', 'additionalProperties': _STRING}),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='pattern-property-schema-moved-to-additional-properties',
        ),
        pytest.param(
            _receiving({'type': 'object', 'additionalProperties': True}),
            _receiving({'type': 'object', 'additionalProperties': _STRING}),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='additional-properties-flag-replaced-with-schema',
        ),
        pytest.param(
            _spec({
                '/users': {
                    'post': _responding(_object(name=_STRING, age=_INTEGER)),
                },
            }),
            _spec({'/users': {'post': _responding(_object(age=_INTEGER))}}),
            [
                _change(
                    _RESPONSE_LOCATION,
                    'schema allows more values',
                    direction='response',
                ),
            ],
            id='response-property-removed-next-to-unchanged',
        ),
        pytest.param(
            _receiving(
                _object(
                    name={'anyOf': [{**_STRING, 'maxLength': 5}, _STRING]},
                    age=_INTEGER,
                ),
            ),
            _receiving(
                _object(
                    name={'anyOf': [{**_STRING, 'maxLength': 3}, _STRING]},
                    age={**_INTEGER, 'minimum': 0},
                ),
            ),
            [
                _change(
                    f'{_BODY_LOCATION}/properties/age',
                    'schema accepts fewer values',
                ),
            ],
            id='property-narrowed-next-to-alternative-narrowed-within-wider',
        ),
        pytest.param(
            _receiving(
                _object(node={'anyOf': [_ref('schemas', 'Node'), _NOTHING]}),
                Node=_node(),
            ),
            _receiving(
                _object(node={'anyOf': [_ref('schemas', 'Node'), _NOTHING]}),
                Node={'anyOf': [_node()]},
            ),
            [_change(_BODY_LOCATION, 'schema changed', level='unknown')],
            id='optional-recursive-reference-target-became-only-alternative',
        ),
        pytest.param(
            _receiving(_object(name=_STRING, age=_INTEGER)),
            _receiving(
                _object(
                    name={**_STRING, 'maxLength': 5},
                    age={**_INTEGER, 'minimum': 0},
                ),
            ),
            [_change(_BODY_LOCATION, 'schema accepts fewer values')],
            id='several-properties-narrowed',
        ),
    ],
)
def test_breaking(
    *,
    old: DumpedSchema,
    new: DumpedSchema,
    expected: list[Change],
) -> None:
    """Ensures that breaking changes are reported where they happen."""
    assert find_breaking_changes(old, new) == expected


@pytest.mark.parametrize('version', ['3.0.3', '2.0', None])
def test_unsupported_version(*, version: str | None) -> None:
    """Ensures that only OpenAPI 3.1+ is supported."""
    with pytest.raises(ValueError, match=r'3\.1'):
        find_breaking_changes({'openapi': version}, _spec({}))
