"""Schema comparison engine and its settings."""

from typing import Final

from dmr.openapi.breaking.changes import Direction
from dmr.openapi.breaking.documents import Node, uri
from dmr.openapi.breaking.keywords import REFERENCE
from dmr.openapi.mappers.schema_normalization import DumpedSchema

try:
    import jsonschema_rs
except ImportError:  # pragma: no cover
    print(  # noqa: WPS421
        'Looks like `jsonschema-rs` is not installed, '
        "consider using `pip install 'django-modern-rest[openapi]'`",
    )
    raise

OLD_URI: Final = 'urn:dmr:old'
NEW_URI: Final = 'urn:dmr:new'
DRAFT: Final = jsonschema_rs.Draft202012


def schema_registry(
    old: DumpedSchema,
    new: DumpedSchema,
) -> jsonschema_rs.Registry:
    """Both documents as resources that references can lead to."""
    return jsonschema_rs.Registry(
        [(OLD_URI, old), (NEW_URI, new)],
        draft=DRAFT,
    )


def is_covered(
    registry: jsonschema_rs.Registry,
    old: Node,
    new: Node,
    direction: Direction,
) -> bool | None:
    """Nothing when the schemas cannot be compared."""
    try:
        containment = _containment(registry, old, new, direction)
    except jsonschema_rs.canonical.CanonicalizationError:
        return None
    if containment == jsonschema_rs.canonical.Containment.YES:
        return True
    if containment == jsonschema_rs.canonical.Containment.NO:
        return False
    return None


def _containment(
    registry: jsonschema_rs.Registry,
    old: Node,
    new: Node,
    direction: Direction,
) -> (
    jsonschema_rs.canonical.Containment
    | jsonschema_rs.canonical.UnknownContainmentReason
):
    """Requests must stay accepted, responses must stay expected."""
    old_accepted = _canonicalize(registry, old)
    new_accepted = _canonicalize(registry, new)
    if direction == 'request':
        return new_accepted.covers(old_accepted)
    return old_accepted.covers(new_accepted)


def _canonicalize(
    registry: jsonschema_rs.Registry,
    schema: Node,
) -> jsonschema_rs.CanonicalSchema:
    return jsonschema_rs.canonicalize(
        {REFERENCE: uri(schema)},
        registry=registry,
        draft=DRAFT,
        validate_formats=True,
    )
