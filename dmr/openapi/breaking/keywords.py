"""OpenAPI and JSON Schema keywords that the detector reads."""

import re
from typing import Final

PATH_PARAMETER: Final = re.compile(r'\{([^}]+)\}')
REFERENCE: Final = '$ref'
REFERENCE_KEYWORDS: Final = frozenset((REFERENCE, '$dynamicRef'))
MEDIA_TYPES: Final = 'content'
SCHEMA_KEYWORDS: Final = ('schema', 'itemSchema')
PROPERTIES: Final = 'properties'
EACH_ITEM: Final = 'items'
ALTERNATIVES: Final = ('anyOf', 'oneOf')
ALL_OF: Final = 'allOf'
REQUIRED: Final = 'required'
ADDITIONAL_PROPERTIES: Final = 'additionalProperties'
ANNOTATIONS: Final = frozenset((
    'title',
    'description',
    'deprecated',
    'default',
    'examples',
    'readOnly',
    'writeOnly',
    'example',
    'discriminator',
    'externalDocs',
    'xml',
))
# Keywords of an object schema that can accept any undeclared property:
OWN_PROPERTIES: Final = frozenset((
    'type',
    PROPERTIES,
    REQUIRED,
    ADDITIONAL_PROPERTIES,
    'dependentRequired',
    'minProperties',
    'maxProperties',
))
