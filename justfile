set shell := ["bash", "-eu", "-o", "pipefail", "-c"]
set dotenv-load := false

# Do not update the env, when running
export UV_NO_SYNC := '1'

# List all available recipes
_default:
    @just --list --unsorted --list-submodules

# Benchmarks module
mod bench 'benchmarks/justfile'

# Docs module
mod _docs 'docs/justfile'

# Install dependencies
[group('dev')]
install *args='':
    uv sync --all-groups --all-extras --no-group integration-drivers {{args}}

# Install dependencies
[group('dev')]
install-integration:
    uv sync --all-groups --all-extras

# Format code with ruff
[group('dev')]
format:
    uv run python -m ruff format
    uv run python -m ruff check

# Run all linters
[group('dev')]
lint:
    uv run python -m ruff check --exit-non-zero-on-fix
    uv run python -m ruff format --check --diff
    uv run python -m flake8 .
    uv run python -m slotscheck -v -m dmr
    uv run import-linter lint
    just skills

# Validate agent skills against https://agentskills.io/specification
[group('dev')]
skills:
    #!/usr/bin/env bash
    set -euo pipefail
    for skill in dmr/.agents/skills/*/; do
      uv run agentskills validate "$skill"
    done

# Run all checks (with sqlite as db)
[group('dev')]
test *args='': lint type-check example benchmarks-type-check package (smoke 'jwt' 'allauth' 'msgspec' 'pydantic') translations (unit args)

# Run full test suite with MySQL database
[group('dev')]
[env('TEST_DATABASE_URL', 'mysql://root:dmr_test@127.0.0.1:10000/root')]
test_mysql *args='': (integration_db_start 'mysql')
  # We need to execute commands explicitly, because
  # just doesn't export environment variables to dependent recipes,
  # so `uv` doesn't see `TEST_DATABASE_URL`.
  just install-integration
  just test {{args}}

# Run full test suite with PostgreSQL database
[group('dev')]
[env('TEST_DATABASE_URL', 'postgres://dmr_test:dmr_test@localhost:10001/dmr_test')]
test_postgres *args='': (integration_db_start 'postgres')
  # We need to execute commands explicitly, because
  # just doesn't export environment variables to dependent recipes,
  # so `uv` doesn't see `TEST_DATABASE_URL`.
  just install-integration
  just test {{args}}

# Run all type checkers
[group('type-check')]
type-check:
    uv run python -m mypy .
    uv run python -m pyright
    uv run python -m pyrefly check --remove-unused-ignores
    uv run python -m ty check --error=all

# Run unit tests
[group('testing')]
unit *args='':
    uv run python -m pytest -n auto --max-worker-restart=1 \
      --inline-snapshot=disable {{ args }}
    uv run strict-no-cover

# Check package imports without django.setup();
# extras are optional, e.g. `just smoke jwt msgspec`
[group('testing')]
smoke *extras='':
    uv run python -c 'from dmr import Controller'
    # Checks that renderers and parsers can be imported
    # from settings without `.setup()` call:
    uv run python -c 'from dmr.renderers import *'
    uv run python -c 'from dmr.parsers import *'
    # Checks that auth can be imported from settings without `.setup()` call:
    uv run python -c 'from dmr.security import *'
    uv run python -c 'from dmr.security.django_session import *'
    uv run python -c 'from dmr.security.token import *'
    uv run python -c 'from dmr.security.csrf import *'
    uv run python -c 'from dmr.semantic_schema import *'
    uv run python -c 'from dmr.throttling import *'
    uv run python -c 'from dmr.throttling.backends import *'
    uv run python -c 'from dmr.throttling.algorithms import *'
    uv run python -c 'from dmr.throttling.cache_keys import *'
    uv run python -c 'from dmr.openapi.config import *'
    uv run python -c 'from dmr.openapi.objects import *'
    # Settings itself can be imported with `.setup()`:
    uv run python -c 'from dmr import settings'
    # Requires extras:
    for extra in {{ extras }}; do \
      case "$extra" in \
        jwt) uv run python -c 'from dmr.security.jwt import *' ;; \
        allauth) uv run python -c 'from dmr.security.allauth import *' ;; \
        msgspec) uv run python -c 'from dmr.plugins.msgspec import *' ;; \
        pydantic) uv run python -c 'from dmr.plugins.pydantic import *' ;; \
      esac; \
    done

# Run QA tools on example code
[group('testing')]
example:
    cd django_test_app \
      && uv run python -m mypy --config-file mypy.ini \
      && uv run python manage.py makemigrations --dry-run --check \
      && uv run python manage.py collectstatic --no-input --dry-run
    PYTHONPATH='docs/' uv run python -m pytest -o addopts='' \
      docs/examples/testing/polyfactory_usage.py \
      docs/examples/testing/django_request_factory.py \
      docs/examples/testing/dmr_request_factory.py \
      docs/examples/testing/pytest_request_factory.py \
      docs/examples/testing/django_test_client.py \
      docs/examples/testing/dmr_test_client.py \
      docs/examples/testing/pytest_test_client.py \
      docs/examples/testing/inline_snapshot_usage.py \
      docs/examples/testing/dirty_equals_usage.py \
      docs/examples/testing/combined_assertion_usage.py \
      docs/examples/testing/throttling_unittest.py \
      docs/examples/testing/throttling_pytest.py \
      docs/examples/testing/test_view_with_auth.py \
      docs/examples/testing/test_view_disabled_auth.py

# Start Django + DRM example app
[group('testing')]
[working-directory('django_test_app')]
example-run:
    uv run python manage.py runserver

# Start Django + DRM example app under granian (RSGI)
[group('testing')]
[env('DJANGO_SETTINGS_MODULE', 'server.settings')]
[working-directory('django_test_app')]
example-rsgi:
    uv run granian --interface rsgi server.rsgi:application

# Validate package dependencies and run security audit
[group('testing')]
package:
    # Validates `uv.lock` against `pyproject.toml`. Never silence this one,
    # it does not look at the environment and so `orjson` cannot affect it.
    uv lock --check
    # Validates the environment against `uv.lock`.
    # TODO: remove `-` once we can support `orjson` in `pyproject.toml`,
    # until then we install it on top of the lock and this always differs.
    -uv sync --all-groups --all-extras --locked --check --no-group integration-drivers
    uv pip check
    uv --preview-features audit audit

[group('testing')]
integration_db_start *containers:
  docker compose up --wait {{containers}}

# Type-check benchmark code
[group('benchmarks')]
[working-directory('benchmarks')]
benchmarks-type-check:
    uv run python -m mypy tests/

# Compile with mypyc then run feature benchmarks in the same setup every time
[group('benchmarks')]
[env('PYTHONHASHSEED', '0')]
benchmarks *args='benchmarks/tests': mypyc
    uv run python -m pytest -p no:randomly -o 'addopts="--codspeed"' {{args}}

# Compile code with mypyc
[group('build')]
mypyc: clean
    HATCH_BUILD_HOOKS_ENABLE=1 uv build --wheel

# Remove build artifacts and compiled .so files
[group('build')]
clean:
    rm -rf build/ dist/
    find dmr/_compiled -type f -name '*.so' | xargs rm -rf

# Build docs
[group('docs')]
docs +targets='clean html': (_docs::build targets)

# Add new translation strings
[group('i18n')]
[working-directory('dmr')]
makemessages:
    #!/usr/bin/env bash
    for target in $(find locale -mindepth 1 -maxdepth 1 -type d); do
      uv run django-admin makemessages -l "$(basename "$target")" \
        --add-location never
    done

# Run translation QA
[group('i18n')]
translations:
    uv run dennis-cmd lint dmr/locale
    uv run django-admin compilemessages --ignore dmr || true
    uv run django-admin compilemessages

# Check that committed `.mo` files match their `.po` files
[group('i18n')]
[working-directory('dmr')]
translations-check:
    # `compilemessages` skips `.po` files that are not newer than their `.mo`:
    find locale -name '*.po' -exec touch {} +
    uv run django-admin compilemessages
    if [ -n "$(git status --porcelain -- locale)" ]; then \
      git status --short -- locale; \
      echo 'Compiled translations are out of date, run `just translations` and commit `.mo` files'; \
      exit 1; \
    fi
