"""Changes that the detector reports."""

import dataclasses
from typing import Literal, TypeAlias, final

from dmr.types import Json

Direction: TypeAlias = Literal['request', 'response']
Level: TypeAlias = Literal['breaking', 'unknown']
JsonObject: TypeAlias = dict[str, Json]
ParameterKey: TypeAlias = tuple[str, str | int]


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    """
    A change that old API clients might not survive.

    Attributes:
        level: ``'breaking'`` when the change is proven to break clients,
            ``'unknown'`` when it can't be proven either way.
        direction: Whether requests or responses are affected.
        location: ``#`` and a JSON pointer to the changed part of the new
            schema, or of the old one when the part is removed.
        message: What has changed.
        operations: Affected API operations.

    .. versionadded:: 0.18.0

    """

    level: Level
    direction: Direction
    location: str
    message: str
    operations: tuple[str, ...]
