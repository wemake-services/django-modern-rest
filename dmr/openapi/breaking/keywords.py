"""OpenAPI and JSON Schema keywords that the detector reads."""

import re
from typing import Final

from dmr.openapi.objects.parameter import ParameterLocation

PATH_PARAMETER: Final = re.compile(r'\{([^}]+)\}')
EXTENSION_PREFIX: Final = 'x-'
DEFAULT_STATUS: Final = 'default'
STATUS_RANGE_SUFFIX: Final = 'XX'
WILDCARD: Final = '*'
SECURITY: Final = 'security'
PROPERTIES: Final = 'properties'
PATTERN_PROPERTIES: Final = 'patternProperties'
PREFIX_ITEMS: Final = 'prefixItems'
EACH_ITEM: Final = 'items'
ANY_OF: Final = 'anyOf'
ONE_OF: Final = 'oneOf'
REFERENCE: Final = '$ref'
REQUIRED: Final = 'required'
ALL_OF: Final = 'allOf'
ADDITIONAL_PROPERTIES: Final = 'additionalProperties'
REFERENCE_KEYWORDS: Final = frozenset((REFERENCE, '$dynamicRef'))
SCALAR_TYPES: Final = frozenset((
    'string',
    'number',
    'integer',
    'boolean',
    'null',
))
# The "simple" style serializes arrays the same way with any "explode":
SCALAR_OR_ARRAY_TYPES: Final = SCALAR_TYPES | {'array'}
# A change is located through at most this many pairs of schemas:
MAX_COMPARED: Final = 64
# Values of these keywords are data, not schemas:
DATA_KEYWORDS: Final = frozenset((
    'const',
    'enum',
    'default',
    'example',
    'examples',
))
# Values of these keywords are schemas by name:
NAMED_SCHEMAS: Final = frozenset((PROPERTIES, 'dependentSchemas'))
ANNOTATIONS: Final = frozenset((
    'title',
    'description',
    'deprecated',
    'default',
    'examples',
    'readOnly',
    'writeOnly',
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
FORM_LOCATIONS: Final[frozenset[ParameterLocation]] = frozenset((
    'query',
    'cookie',
))
PREFIXED_STYLES: Final = frozenset(('label', 'matrix'))
EXPLODED_STYLES: Final = frozenset(('form', 'cookie'))
CONTENT_TYPE: Final = 'content-type'
SCHEMA: Final = 'schema'
ANCHOR: Final = '$anchor'
IDENTIFIER: Final = '$id'
MEDIA_TYPES: Final = 'content'
SCHEMA_KEYWORDS: Final = (SCHEMA, 'itemSchema')
DESCRIBED_BY: Final = frozenset((*SCHEMA_KEYWORDS, MEDIA_TYPES))
