from typing import Any, Final, TypeAlias

import pytest
from django.conf import LazySettings

from dmr import Controller
from dmr.exceptions import EndpointMetadataError, RequestError
from dmr.plugins.pydantic import PydanticFastSerializer, PydanticSerializer
from dmr.serializer import BaseSerializer
from dmr.types import EMPTY
from dmr.validation import SettingsValidator

_Serializes: TypeAlias = list[type[BaseSerializer]]
serializers: Final[_Serializes] = [
    PydanticSerializer,
    PydanticFastSerializer,
]

try:
    from dmr.plugins.msgspec import MsgspecSerializer
except ImportError:  # pragma: no cover
    pass  # noqa: WPS420
else:  # pragma: no cover
    serializers.append(MsgspecSerializer)


@pytest.fixture(autouse=True)
def _reset_settings_validation(
    dmr_clean_settings: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Restore the original state after the test, so it does not leak:
    monkeypatch.setattr(SettingsValidator, 'is_validated', False)


@pytest.mark.parametrize(
    'dmr_settings',
    [
        # Structure:
        {'validate_responses': None},
        {'responses': {}},
        # Instances:
        {'parsers': [1]},
        {'renderers': [None]},
        {'validate_negotiation': 'true'},
        {'validate_events': 1},
        {'semantic_responses': 'yes'},
        {'semantic_schema': EMPTY},
        {'semantic_auth': None},
        {'exclude_semantic_auth': frozenset((1, 2))},
        {'openapi_examples_seed': 'abc'},
        {'openapi_examples_seed': None},
        {'auth': 1},
        {'auth': ['auth']},
        {'throttling': ['throttling']},
        {'responses': [{}]},
        {'semantic_schema_providers': [None]},
        {'openapi_config': []},
        {'global_error_handler': None},
        {'global_error_context': []},
        {'global_error_context': {ValueError: RequestError}},
        {'global_error_context': {RequestError: ValueError}},
        {'exclude_semantic_responses': 1},
        {'exclude_validate_responses': 1},
    ],
)
@pytest.mark.parametrize('serializer', serializers)
def test_wrong_settings_validation(
    settings: LazySettings,
    *,
    dmr_settings: dict[str, Any],
    serializer: type[BaseSerializer],
) -> None:
    """Ensures invalid settings raise an error."""
    settings.DMR_SETTINGS = dmr_settings

    with pytest.raises(EndpointMetadataError, match='Settings'):

        class _InvalidController(
            Controller[serializer],  # type: ignore[valid-type]
        ):
            def post(self) -> int:
                raise NotImplementedError


@pytest.mark.parametrize(
    'dmr_settings',
    [
        # Extras:
        {},
        {'extra': True},
        # Values:
        {'no_validate_http_spec': set()},
        {'no_validate_http_spec': frozenset()},
        {'exclude_semantic_responses': set()},
        {'exclude_semantic_responses': frozenset()},
        {'exclude_validate_responses': set()},
        {'exclude_validate_responses': frozenset()},
        {'exclude_semantic_auth': set()},
        {'exclude_semantic_auth': frozenset()},
        {'global_error_context': {}},
        {'global_error_context': {RequestError: RequestError}},
    ],
)
@pytest.mark.parametrize('serializer', serializers)
def test_correct_settings_validation(
    settings: LazySettings,
    *,
    dmr_settings: dict[str, Any],
    serializer: type[BaseSerializer],
) -> None:
    """Ensures correct settings passes."""
    settings.DMR_SETTINGS = dmr_settings

    class _ValidController(Controller[serializer]):  # type: ignore[valid-type]
        def post(self) -> int:
            raise NotImplementedError


@pytest.mark.parametrize('serializer', serializers)
def test_default_settings_validation(
    settings: LazySettings,
    *,
    serializer: type[BaseSerializer],
) -> None:
    """Ensures default settings passes."""
    del settings.DMR_SETTINGS  # noqa: WPS420

    class _ValidController(Controller[serializer]):  # type: ignore[valid-type]
        def post(self) -> int:
            raise NotImplementedError
