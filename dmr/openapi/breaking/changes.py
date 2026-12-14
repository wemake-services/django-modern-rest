"""Changes that the detector reports."""

import dataclasses
from typing import TypeAlias, final

from dmr.types import Json

JsonObject: TypeAlias = dict[str, Json]


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    """
    A change that breaks old API clients.

    Attributes:
        location: ``#`` and a JSON pointer to the changed part of the new
            schema, or of the old one when the part is removed.
        message: What has changed.
        operations: Affected API operations.

    .. versionadded:: 0.18.0

    """

    location: str
    message: str
    operations: tuple[str, ...]
