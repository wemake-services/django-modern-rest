"""Schemas that stayed as they were."""

from collections.abc import Iterable, Iterator

import jsonschema_rs

from dmr.openapi.breaking.documents import Node
from dmr.openapi.breaking.keywords import REFERENCE_KEYWORDS
from dmr.openapi.breaking.pointers import is_list, is_object


def is_unchanged(old: Node, new: Node) -> bool:
    """Equal schemas with equal reference targets accept the same values."""
    followed: set[str] = set()
    pending: list[tuple[object, object]] = [(old.spec, new.spec)]
    while pending:
        old_schema, new_schema = pending.pop()
        if not _is_same(old_schema, new_schema):
            return False
        for reference in set(_references(old_schema)) - followed:
            followed.add(reference)
            pending.append((_target(old, reference), _target(new, reference)))
    return True


def _is_same(old: object, new: object) -> bool:
    """Values are equal when their types are equal too."""
    if is_object(old) and is_object(new):
        return old.keys() == new.keys() and all(
            _is_same(old_nested, new[key]) for key, old_nested in old.items()
        )
    if is_list(old) and is_list(new):
        has_same_length = len(old) == len(new)
        return has_same_length and all(map(_is_same, old, new))
    return (old.__class__, old) == (new.__class__, new)


def _references(found: object) -> Iterator[str]:
    """Reference strings at any depth, those inside data keywords included."""
    nested: Iterable[object] = ()
    if is_object(found):
        yield from (
            reference
            for keyword, reference in found.items()
            if keyword in REFERENCE_KEYWORDS and isinstance(reference, str)
        )
        nested = found.values()
    elif is_list(found):
        nested = found
    for element in nested:
        yield from _references(element)


def _target(schema: Node, reference: str) -> object:
    """Nothing for a reference-like string that leads nowhere."""
    try:
        return schema.resolver.lookup(reference).contents
    except jsonschema_rs.ReferencingError:
        return None
