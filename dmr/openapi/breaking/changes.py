"""Changes that the detector reports."""

import dataclasses
import enum
from typing import Literal, TypeAlias, final

from dmr.types import Json

Direction: TypeAlias = Literal['request', 'response']
JsonObject: TypeAlias = dict[str, Json]


@final
@enum.unique
class Level(enum.StrEnum):
    """
    How certain it is that a change breaks old API clients.

    Attributes:
        breaking: The change breaks clients.
        unknown: The change is not proven compatible or breaking.

    .. versionadded:: 0.18.0

    """

    breaking = 'breaking'
    unknown = 'unknown'


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    """
    A change that old API clients might not survive.

    Attributes:
        level: Whether the change is proven to break clients.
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
