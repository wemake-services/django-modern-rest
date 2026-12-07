"""Changes in responses."""

from collections.abc import Iterator

from dmr.openapi.breaking.changes import JsonObject
from dmr.openapi.breaking.comparison import Schemas
from dmr.openapi.breaking.documents import Finding, Node, StatusPair
from dmr.openapi.breaking.keywords import (
    CONTENT_TYPE,
    DEFAULT_STATUS,
    EXTENSION_PREFIX,
    MEDIA_TYPES,
    STATUS_RANGE_SUFFIX,
)
from dmr.openapi.breaking.media_types import media_type_changes
from dmr.openapi.breaking.parameters import encoded_changes, is_required


def _statuses(responses: JsonObject) -> Iterator[str]:
    for status in responses:
        if not status.startswith(EXTENSION_PREFIX):
            yield status


def _documented_status(status: str, responses: JsonObject) -> str | None:
    """A status is also covered by its range or by the default."""
    status_class = status[:1]
    status_range = f'{status_class}{STATUS_RANGE_SUFFIX}'
    return next(
        (
            candidate
            for candidate in (status, status_range, DEFAULT_STATUS)
            if candidate in responses
        ),
        None,
    )


def status_pairs(
    old_responses: JsonObject,
    new_responses: JsonObject,
) -> Iterator[StatusPair]:
    """New status codes with the old ones that describe them."""
    for new_status in _statuses(new_responses):
        yield StatusPair(
            old=_documented_status(new_status, old_responses),
            new=new_status,
        )
    for old_status in _statuses(old_responses):
        if old_status in new_responses:
            continue
        covering_status = _documented_status(old_status, new_responses)
        if covering_status is not None:
            yield StatusPair(old=old_status, new=covering_status)


def added_status_message(status: str) -> str:
    """The message for a status code that the old document lacks."""
    if status == DEFAULT_STATUS:
        return 'undocumented status codes may now be returned'
    if status.endswith(STATUS_RANGE_SUFFIX):
        return f'status codes in the {status} range may now be returned'
    return f'status code {status} may now be returned'


def _header_key(name: str) -> str:
    """Header names are case-insensitive, names of cookies are not."""
    header, separator, cookie = name.partition(':')
    return f'{header.lower()}{separator}{cookie}'


def _compared_headers(headers: Node) -> Iterator[str]:
    """Media types of the response describe its content type."""
    for name in headers.spec:
        if _header_key(name) != CONTENT_TYPE:
            yield name


def _same_header(headers: Node, name: str) -> Node:
    return next(
        (
            headers.referenced(candidate)
            for candidate in headers.spec
            if _header_key(candidate) == _header_key(name)
        ),
        headers.child(name),
    )


def _header_changes(
    old: Node,
    new: Node,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    """Clients can only rely on required headers."""
    old_headers = old.child('headers')
    new_headers = new.child('headers')
    for name in _compared_headers(old_headers):
        old_header = old_headers.referenced(name)
        new_header = _same_header(new_headers, name)
        if not new_header.exists:
            if is_required(old_header):
                yield Finding(
                    location=old_header.pointer,
                    message=f'required response header "{name}" removed',
                )
            continue
        if is_required(old_header) and not is_required(new_header):
            yield Finding(
                location=new_header.pointer,
                message=f'response header "{name}" may now be missing',
            )
        yield from schemas.findings(old_header, new_header, 'response')
        yield from encoded_changes(old_header, new_header, 'response', schemas)


def response_changes(
    old: Node,
    new: Node,
    schemas: 'Schemas',
) -> Iterator[Finding]:
    """Changes in the media types and headers of a response."""
    yield from media_type_changes(
        old.child(MEDIA_TYPES),
        new.child(MEDIA_TYPES),
        'response',
        schemas,
    )
    yield from _header_changes(old, new, schemas)
