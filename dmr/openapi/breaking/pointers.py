"""JSON pointers and JSON value checks."""

from typing_extensions import TypeIs

from dmr.openapi.breaking.changes import JsonObject
from dmr.types import Json


def found_at(document: Json, pointer: str) -> Json:
    """Nothing when the pointer leads nowhere."""
    found = document
    for escaped in pointer.split('/')[1:]:
        key = escaped.replace('~1', '/').replace('~0', '~')
        if is_list(found):
            is_index = key.isdecimal() and int(key) < len(found)
            found = found[int(key)] if is_index else None
        else:
            found = as_object(found).get(key)
    return found


def is_object(found: object) -> TypeIs[JsonObject]:
    """Whether the value is a JSON object."""
    return isinstance(found, dict)


def is_list(found: object) -> TypeIs[list[Json]]:
    """Whether the value is a JSON array."""
    return isinstance(found, list)


def as_object(found: object) -> JsonObject:
    """The value if it is a JSON object, an empty one otherwise."""
    return found if is_object(found) else {}


def as_list(found: object) -> list[Json]:
    """The value if it is a JSON array, an empty one otherwise."""
    return found if is_list(found) else []


def join(pointer: str, key: str | int) -> str:
    """The JSON pointer extended with the key."""
    escaped = str(key)
    if '~' in escaped or '/' in escaped:
        escaped = escaped.replace('~', '~0').replace('/', '~1')
    return f'{pointer}/{escaped}'
