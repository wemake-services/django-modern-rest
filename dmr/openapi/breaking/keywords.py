"""OpenAPI and JSON Schema keywords that the detector reads."""

import re
from typing import Final

PATH_PARAMETER: Final = re.compile(r'\{([^}]+)\}')
REFERENCE: Final = '$ref'
REFERENCE_KEYWORDS: Final = frozenset((REFERENCE, '$dynamicRef'))
MEDIA_TYPES: Final = 'content'
SCHEMA_KEYWORDS: Final = ('schema', 'itemSchema')
