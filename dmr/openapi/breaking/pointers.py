"""JSON pointers and JSON value checks."""

from typing_extensions import TypeIs

from dmr.openapi.breaking.changes import JsonObject
from dmr.types import Json


def is_object(found: object) -> TypeIs[JsonObject]:
    """Whether the value is a JSON object."""
    return isinstance(found, dict)


def is_list(found: object) -> TypeIs[list[Json]]:
    """Whether the value is a JSON array."""
    return isinstance(found, list)


def as_object(found: object) -> JsonObject:
    """The value if it is a JSON object, an empty one otherwise."""
    return found if is_object(found) else {}


def _escape(key: str | int) -> str:
    return str(key).replace('~', '~0').replace('/', '~1')


def join(pointer: str, *keys: str | int) -> str:
    """The JSON pointer extended with the keys."""
    return '/'.join((pointer, *map(_escape, keys)))
