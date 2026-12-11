"""JSON pointers and JSON value checks."""

from collections.abc import Set
from urllib.parse import unquote

from typing_extensions import TypeIs

from dmr.openapi.breaking.changes import JsonObject
from dmr.types import Json


def is_within(pointer: str, schemas: Set[str]) -> bool:
    """Whether the pointer leads to one of the schemas or into it."""
    return any(
        pointer == schema or pointer.startswith(f'{schema}/')
        for schema in schemas
    )


def reference_pointer(reference: str) -> str:
    """The JSON pointer that the reference carries."""
    return unquote(reference.partition('#')[2])


def unescape(key: str) -> str:
    """The key that the JSON pointer token stands for."""
    return key.replace('~1', '/').replace('~0', '~')


def element_at(found: Json, key: str) -> Json:
    """The value under the object key or the list index."""
    if is_list(found):
        is_index = key.isdecimal() and int(key) < len(found)
        return found[int(key)] if is_index else None
    return as_object(found).get(key)


def is_object(found: object) -> TypeIs[JsonObject]:
    """Whether the value is a JSON object."""
    return isinstance(found, dict)


def is_list(found: object) -> TypeIs[list[Json]]:
    """Whether the value is a JSON array."""
    return isinstance(found, list)


def as_list(found: Json) -> list[Json]:
    """The value if it is a JSON array, an empty list otherwise."""
    return found if isinstance(found, list) else []


def as_object(found: object) -> JsonObject:
    """The value if it is a JSON object, an empty one otherwise."""
    return found if is_object(found) else {}


def _escape(key: str | int) -> str:
    return str(key).replace('~', '~0').replace('/', '~1')


def join(pointer: str, *keys: str | int) -> str:
    """The JSON pointer extended with the keys."""
    return '/'.join((pointer, *map(_escape, keys)))
