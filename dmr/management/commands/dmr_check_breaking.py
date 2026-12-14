import json
import pathlib
from typing import Any, Final, final

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils.module_loading import import_string
from typing_extensions import override

from dmr.openapi.breaking import Change, find_breaking_changes
from dmr.openapi.mappers.schema_normalization import DumpedSchema

_YAML_SUFFIXES: Final = frozenset(('.yaml', '.yml'))


@final
class Command(BaseCommand):
    """
    Management command to find changes that break clients of an older schema.

    .. versionadded:: 0.18.0

    """

    help = 'Find OpenAPI schema changes that break existing API clients.'

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        """Add schema and baseline arguments."""
        parser.add_argument(
            'schema',
            help='Import path to the OpenAPI schema.',
        )
        parser.add_argument(
            'baseline',
            type=pathlib.Path,
            help='Path to the older schema exported as JSON or YAML.',
        )

    @override
    def handle(self, *args: Any, **options: Any) -> None:  # noqa: WPS110
        """Compare the baseline with the schema and report what breaks."""
        current = import_string(options['schema'].replace(':', '.')).convert()
        try:
            changes = find_breaking_changes(
                _load(options['baseline']),
                current,
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        for change in changes:
            self.stdout.write(_described(change))
        if changes:
            plural = '' if len(changes) == 1 else 's'
            raise CommandError(f'Found {len(changes)} breaking change{plural}')
        self.stdout.write('No breaking changes found')


def _load(baseline: pathlib.Path) -> DumpedSchema:
    if not baseline.is_file():
        raise CommandError(f'Baseline schema "{baseline}" does not exist')
    text = baseline.read_text(encoding='utf-8')
    if baseline.suffix not in _YAML_SUFFIXES:
        return json.loads(text)  # type: ignore[no-any-return]
    try:
        import yaml  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover
        raise CommandError(
            'Looks like `pyyaml` is not installed, consider using '
            "`pip install 'django-modern-rest[openapi]'`",
        ) from exc
    return yaml.safe_load(text)  # type: ignore[no-any-return]


def _described(change: Change) -> str:
    operations = ', '.join(change.operations)
    return f'{change.message}\n  at {change.location}\n  affects {operations}'
