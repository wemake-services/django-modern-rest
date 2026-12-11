"""Changes in media types."""

from collections.abc import Iterator

from django.http.request import MediaType

from dmr.openapi.breaking.changes import Direction
from dmr.openapi.breaking.comparison import Schemas
from dmr.openapi.breaking.documents import Finding, MediaTypePair, Node
from dmr.openapi.breaking.keywords import WILDCARD
from dmr.openapi.breaking.messages import (
    REMOVED_MEDIA_TYPE,
    Subject,
    listed_subject,
)


def _media_type_parts(media_type: str) -> tuple[str, str]:
    parsed = MediaType(media_type)
    return parsed.main_type, parsed.sub_type


def _covers(media_range: str, media_type: str) -> bool:
    return all(
        range_part in {WILDCARD, type_part}
        for range_part, type_part in zip(
            _media_type_parts(media_range),
            _media_type_parts(media_type),
            strict=True,
        )
    )


def _is_covered_by(
    media_type: str,
    candidate: str,
    direction: Direction,
) -> bool:
    """Requests can be accepted more widely, responses sent more narrowly."""
    if direction == 'request':
        return _covers(candidate, media_type)
    return _covers(media_type, candidate)


def _most_specific(described: Node, media_type: str) -> str | None:
    """The key that describes a media type when several keys cover it."""
    return min(
        (key for key in described.spec if _covers(key, media_type)),
        key=_wildcard_count,
        default=None,
    )


def _wildcard_count(media_range: str) -> int:
    return _media_type_parts(media_range).count(WILDCARD)


def _media_type_pairs(
    old_content: Node,
    new_content: Node,
) -> Iterator[MediaTypePair]:
    """Old and new keys that describe the same media type."""
    pairs: dict[MediaTypePair, None] = {}
    for media_type in (*old_content.spec, *new_content.spec):
        old_key = _most_specific(old_content, media_type)
        new_key = _most_specific(new_content, media_type)
        if old_key is not None and new_key is not None:
            pairs[MediaTypePair(old=old_key, new=new_key)] = None
    yield from pairs


def _uncovered_media_type(
    media_type: str,
    old_media: Node,
    new_content: Node,
    direction: Direction,
) -> Finding:
    """A range and the media types in it are covered in part."""
    partly_covered = [
        candidate
        for candidate in new_content.spec
        if _is_covered_by(candidate, media_type, direction)
    ]
    if not partly_covered:
        return Finding(
            location=old_media.pointer,
            message=REMOVED_MEDIA_TYPE[direction].format(media_type),
        )
    still_same = partly_covered if direction == 'request' else [media_type]
    listed = listed_subject(
        [f'"{same}"' for same in still_same],
        is_plural=True,
    )
    return Finding(
        location=new_content.referenced(partly_covered[0]).pointer,
        message=Subject(
            name=f'media types other than {listed.name}',
        ).message(direction),
    )


def media_type_changes(
    old_content: Node,
    new_content: Node,
    direction: Direction,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    """Changes in the media types and in their schemas."""
    for media_type in old_content.spec:
        if not any(
            _is_covered_by(media_type, candidate, direction)
            for candidate in new_content.spec
        ):
            yield _uncovered_media_type(
                media_type,
                old_content.referenced(media_type),
                new_content,
                direction,
            )
    for pair in _media_type_pairs(old_content, new_content):
        yield from schemas.findings(
            old_content.referenced(pair.old),
            new_content.referenced(pair.new),
            direction,
        )
