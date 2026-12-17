"""Schema comparison engine and its settings."""

from typing import Final, final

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


@final
class Engine:
    """Compares schemas of two documents held by one registry."""

    __slots__ = ('_canonical', '_registry')

    def __init__(self, registry: jsonschema_rs.Registry) -> None:
        """Nothing is compared yet."""
        self._registry = registry
        # Canonical forms by the absolute reference to the schema:
        self._canonical: dict[str, jsonschema_rs.CanonicalSchema] = {}

    def is_covered(
        self,
        old: Node,
        new: Node,
        direction: Direction,
    ) -> bool | None:
        """Nothing when the schemas cannot be compared."""
        try:
            containment = self._containment(old, new, direction)
        except jsonschema_rs.canonical.CanonicalizationError:
            return None
        if containment == jsonschema_rs.canonical.Containment.YES:
            return True
        if containment == jsonschema_rs.canonical.Containment.NO:
            return False
        return None

    def _containment(
        self,
        old: Node,
        new: Node,
        direction: Direction,
    ) -> (
        jsonschema_rs.canonical.Containment
        | jsonschema_rs.canonical.UnknownContainmentReason
    ):
        """Requests must stay accepted, responses must stay expected."""
        old_accepted = self._canonicalize(old)
        new_accepted = self._canonicalize(new)
        if direction == 'request':
            return new_accepted.covers(old_accepted)
        return old_accepted.covers(new_accepted)

    def _canonicalize(self, schema: Node) -> jsonschema_rs.CanonicalSchema:
        reference = uri(schema)
        canonical = self._canonical.get(reference)
        if canonical is None:
            canonical = jsonschema_rs.canonicalize(
                {REFERENCE: reference},
                registry=self._registry,
                draft=DRAFT,
                validate_formats=True,
            )
            self._canonical[reference] = canonical
        return canonical
