"""Schema comparison engine and its settings."""

from typing import Final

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
