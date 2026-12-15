"""Changes with the operations they affect."""

import dataclasses
from typing import final

from dmr.openapi.breaking.changes import Change, Direction, Level


@final
@dataclasses.dataclass(frozen=True, slots=True, kw_only=True)
class Finding:
    """A change before it is assigned to operations."""

    location: str
    message: str
    level: Level = Level.breaking


@final
class Report:
    """Changes with the operations they affect."""

    __slots__ = ('_operations',)

    def __init__(self) -> None:
        """Start with no changes."""
        self._operations: dict[Change, list[str]] = {}

    def add(
        self,
        finding: Finding,
        *,
        direction: Direction,
        operation: str,
    ) -> None:
        """Record the finding for the operation."""
        change = Change(
            level=finding.level,
            direction=direction,
            location=f'#{finding.location}',
            message=finding.message,
            operations=(),
        )
        self._operations.setdefault(change, []).append(operation)

    def changes(self) -> list[Change]:
        """Recorded changes, each with all operations it affects."""
        return [
            dataclasses.replace(
                change,
                operations=tuple(dict.fromkeys(operations)),
            )
            for change, operations in self._operations.items()
        ]
