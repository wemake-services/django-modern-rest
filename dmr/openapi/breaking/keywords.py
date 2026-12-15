"""OpenAPI and JSON Schema keywords that the detector reads."""

import re
from typing import Final

PATH_PARAMETER: Final = re.compile(r'\{([^}]+)\}')
REFERENCE: Final = '$ref'
