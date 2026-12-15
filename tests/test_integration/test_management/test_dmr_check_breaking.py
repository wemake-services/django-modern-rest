import json
import pathlib
from io import StringIO
from typing import Any

import pytest
from django.conf import LazySettings
from django.core.management import CommandError, call_command


@pytest.fixture(autouse=True)
def _modify_integration_settings(settings: LazySettings) -> None:
    # The management command never reads `DEBUG`, so there is no value
    # in running all cases twice via the parent conftest parametrisation.
    settings.DEBUG = False


@pytest.fixture
def exported() -> dict[str, Any]:
    """Schema of the test application."""
    out = StringIO()
    call_command('dmr_export_schema', 'server.urls:schema', stdout=out)
    schema: dict[str, Any] = json.loads(out.getvalue())
    return schema


def _with_removed_operation(schema: dict[str, Any]) -> dict[str, Any]:
    operation = {'responses': {'200': {'description': 'ok'}}}
    return {
        **schema,
        'paths': {**schema['paths'], '/api/removed/': {'get': operation}},
    }


def _with_uncomparable_username(schema: dict[str, Any]) -> dict[str, Any]:
    schemas = schema['components']['schemas']
    user = schemas['_ConstrainedUserSchema']
    username = {**user['properties']['username'], 'pattern': r'a\Z'}
    return {
        **schema,
        'components': {
            **schema['components'],
            'schemas': {
                **schemas,
                '_ConstrainedUserSchema': {
                    **user,
                    'properties': {**user['properties'], 'username': username},
                },
            },
        },
    }


def _check(baseline: pathlib.Path, **options: Any) -> str:
    out = StringIO()
    call_command(
        'dmr_check_breaking',
        'server.urls:schema',
        str(baseline),
        stdout=out,
        **options,
    )
    return out.getvalue()


def test_same_schema(
    tmp_path: pathlib.Path,
    *,
    exported: dict[str, Any],
) -> None:
    """Ensures that a schema is compatible with itself."""
    baseline = tmp_path / 'schema.json'
    baseline.write_text(json.dumps(exported), encoding='utf-8')

    assert _check(baseline) == 'No breaking changes found\n'


@pytest.mark.parametrize('extension', ['yaml', 'yml'])
def test_yaml_baseline(
    tmp_path: pathlib.Path,
    *,
    exported: dict[str, Any],
    extension: str,
) -> None:
    """Ensures that a baseline can be a YAML file."""
    yaml = pytest.importorskip('yaml')
    baseline = tmp_path / f'schema.{extension}'
    baseline.write_text(yaml.safe_dump(exported), encoding='utf-8')

    assert _check(baseline) == 'No breaking changes found\n'


def test_breaking_change(
    tmp_path: pathlib.Path,
    *,
    exported: dict[str, Any],
) -> None:
    """Ensures that a breaking change fails the command."""
    baseline = tmp_path / 'schema.json'
    baseline.write_text(
        json.dumps(_with_removed_operation(exported)),
        encoding='utf-8',
    )
    out = StringIO()

    with pytest.raises(CommandError, match=r'^Found 1 breaking change$'):
        call_command(
            'dmr_check_breaking',
            'server.urls:schema',
            str(baseline),
            stdout=out,
        )

    assert out.getvalue() == (
        '[breaking] request: operation removed\n'
        '  at #/paths/~1api~1removed~1/get\n'
        '  affects GET /api/removed/\n'
    )


def test_unknown_change(
    tmp_path: pathlib.Path,
    *,
    exported: dict[str, Any],
) -> None:
    """Ensures that a change of unknown compatibility is only reported."""
    baseline = tmp_path / 'schema.json'
    baseline.write_text(
        json.dumps(_with_uncomparable_username(exported)),
        encoding='utf-8',
    )

    operation = '#/paths/~1api~1controllers~1constrained-user~1/post'
    assert _check(baseline) == (
        '[unknown] request: schema changed, compatibility unknown\n'
        f'  at {operation}/requestBody/content/application~1json/schema\n'
        '  affects POST /api/controllers/constrained-user/\n'
        '[unknown] response: schema changed, compatibility unknown\n'
        f'  at {operation}/responses/201/content/application~1json/schema\n'
        '  affects POST /api/controllers/constrained-user/\n'
        'Found 2 changes with unknown compatibility\n'
    )


def test_unknown_change_in_strict_mode(
    tmp_path: pathlib.Path,
    *,
    exported: dict[str, Any],
) -> None:
    """Ensures that ``--strict`` fails on changes of unknown compatibility."""
    baseline = tmp_path / 'schema.json'
    baseline.write_text(
        json.dumps(_with_uncomparable_username(exported)),
        encoding='utf-8',
    )

    with pytest.raises(
        CommandError,
        match=r'^Found 2 changes with unknown compatibility$',
    ):
        _check(baseline, strict=True)


def test_breaking_and_unknown_changes(
    tmp_path: pathlib.Path,
    *,
    exported: dict[str, Any],
) -> None:
    """Ensures that the summary counts both kinds of changes."""
    baseline = tmp_path / 'schema.json'
    baseline.write_text(
        json.dumps(
            _with_removed_operation(_with_uncomparable_username(exported)),
        ),
        encoding='utf-8',
    )

    with pytest.raises(
        CommandError,
        match=(
            r'^Found 1 breaking change '
            r'and 2 changes with unknown compatibility$'
        ),
    ):
        _check(baseline)


def test_missing_baseline(tmp_path: pathlib.Path) -> None:
    """Ensures that a missing baseline is reported."""
    baseline = tmp_path / 'missing.json'

    with pytest.raises(CommandError, match='does not exist'):
        _check(baseline)


def test_unsupported_baseline(tmp_path: pathlib.Path) -> None:
    """Ensures that a baseline of an unsupported version is reported."""
    baseline = tmp_path / 'schema.json'
    baseline.write_text(json.dumps({'openapi': '3.0.3'}), encoding='utf-8')

    with pytest.raises(CommandError, match=r'^Only OpenAPI 3\.1\+'):
        _check(baseline)
