import enum
import importlib
from collections.abc import Callable, Mapping, Sequence, Set
from functools import lru_cache
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final, final

from django.utils import module_loading
from typing_extensions import TypedDict

from dmr.envs import MAX_CACHE_SIZE
from dmr.internal.cache import clear_settings_cache as clear_settings_cache
from dmr.internal.types import EMPTY
from dmr.openapi.config import OpenAPIConfig

if TYPE_CHECKING:
    from dmr.exceptions import BaseHttpError
    from dmr.metadata import ResponseSpec, ResponseSpecProvider
    from dmr.openapi import OpenAPIConfig
    from dmr.parsers import Parser
    from dmr.renderers import Renderer
    from dmr.security import AsyncAuth, SyncAuth, SyncOrAsyncAuth
    from dmr.semantic_schema import SecurityProvider
    from dmr.throttling import AsyncThrottle, SyncOrAsyncThrottle, SyncThrottle

try:
    import msgspec  # noqa: F401  # pyright: ignore[reportUnusedImport]
except ImportError:  # pragma: no cover
    # We do that so `lint-imports` won't trigger :)
    default_parser: 'Parser' = importlib.import_module(
        'dmr.parsers',
    ).JsonParser()
    default_renderer: 'Renderer' = importlib.import_module(
        'dmr.renderers',
    ).JsonRenderer()
else:  # pragma: no cover
    # We do that so `lint-imports` won't trigger :)
    plugin = importlib.import_module('dmr.plugins.msgspec')
    MsgspecJsonParser = plugin.MsgspecJsonParser
    MsgspecJsonRenderer = plugin.MsgspecJsonRenderer
    del plugin  # noqa: WPS420

    default_parser = MsgspecJsonParser()
    default_renderer = MsgspecJsonRenderer()


# Settings with `settings.py`
# ---------------------------

#: Base name for `django-modern-rest` settings.
DMR_SETTINGS: Final = 'DMR_SETTINGS'


@final
@enum.unique
class Settings(enum.StrEnum):
    """Keys for all settings."""

    parsers = 'parsers'
    renderers = 'renderers'
    validate_negotiation = 'validate_negotiation'
    auth = 'auth'
    throttling = 'throttling'
    no_validate_http_spec = 'no_validate_http_spec'
    validate_responses = 'validate_responses'
    exclude_validate_responses = 'exclude_validate_responses'
    semantic_schema = 'semantic_schema'
    semantic_responses = 'semantic_responses'
    exclude_semantic_responses = 'exclude_semantic_responses'
    semantic_schema_providers = 'semantic_schema_providers'
    semantic_auth = 'semantic_auth'
    exclude_semantic_auth = 'exclude_semantic_auth'
    validate_events = 'validate_events'
    responses = 'responses'
    global_error_handler = 'global_error_handler'
    global_error_context = 'global_error_context'
    openapi_config = 'openapi_config'
    openapi_examples_seed = 'openapi_examples_seed'
    openapi_static_cdn = 'openapi_static_cdn'
    django_treat_as_post = 'django_treat_as_post'


@final
@enum.unique
class HttpSpec(enum.StrEnum):
    """
    Keys for our HTTP spec validation.

    All rules can be disabled per endpoint and per controller.
    You can disable any of the validation rules we have here globally by:

    .. code:: python

      >>> DMR_SETTINGS = {
      ...     Settings.no_validate_http_spec: {
      ...         HttpSpec.empty_response_body,
      ...     },
      ... }

    Attributes:
        empty_request_body: Disables validation that methods
            like ``GET`` and ``HEAD`` can't have request bodies.
        empty_response_body: Disables validation that some status codes
            like ``204`` must not have response bodies.
        header_name_server_managed: Disables validation that headers
            like ``Server``, ``Keep-Alive``, etc. can't be
            included in response headers.
        header_name_syntax: Disables validations that check
            name syntax to avoid headers like X Custom Name or @@@.
        cookie_name_syntax: Disables validation that check
            name syntax for cookie names to avoid disallowed
            characters.
        cookie_semantics: Disables validation that check if cookies
            semantix container proper values, like `max_age` must not be
            negative, or `samesite='none'` requires `secure=True`, etc
    """

    empty_request_body = 'empty_request_body'
    empty_response_body = 'empty_response_body'
    header_name_server_managed = 'header_name_server_managed'
    header_name_syntax = 'header_name_syntax'
    cookie_name_syntax = 'cookie_name_syntax'
    cookie_semantics = 'cookie_semantics'


class SettingsDict(TypedDict, total=False):
    """Settings type that can be used for typing."""

    parsers: Sequence['Parser']
    renderers: Sequence['Renderer']
    validate_negotiation: bool | EMPTY
    auth: (
        Sequence['AsyncAuth | SyncOrAsyncAuth[Any, Any]']
        | Sequence['SyncAuth | SyncOrAsyncAuth[Any, Any]']
    )
    throttling: (
        Sequence['AsyncThrottle | SyncOrAsyncThrottle[Any, Any]']
        | Sequence['SyncThrottle | SyncOrAsyncThrottle[Any, Any]']
    )
    no_validate_http_spec: Set[HttpSpec]
    validate_responses: bool
    exclude_validate_responses: Set[HTTPStatus]
    semantic_schema: bool
    semantic_responses: bool | EMPTY
    exclude_semantic_responses: Set[HTTPStatus]
    semantic_schema_providers: Sequence[
        'ResponseSpecProvider | SecurityProvider'
    ]
    semantic_auth: bool | EMPTY
    exclude_semantic_auth: Set[str]
    validate_events: bool | EMPTY
    responses: Sequence['ResponseSpec']
    global_error_handler: Callable[[Any, Any, Any], Any] | str
    global_error_context: Mapping[type['BaseHttpError'], type['BaseHttpError']]
    openapi_config: OpenAPIConfig
    openapi_examples_seed: int | EMPTY
    openapi_static_cdn: Mapping[str, str]
    django_treat_as_post: Set[str]


assert SettingsDict.__optional_keys__ == set(Settings), (  # noqa: S101
    'Settings enum and its type SettingsDict have different keys'
)


#: Default settings for `django-modern-rest`.
_DEFAULTS: Final[Mapping[str, Any]] = {  # noqa: WPS407
    Settings.parsers: [default_parser],
    Settings.renderers: [default_renderer],
    # Defaults to the `validate_responses` setting if `EMPTY`:
    Settings.validate_negotiation: EMPTY,
    Settings.auth: [],
    Settings.throttling: [],
    # OpenAPI settings:
    Settings.openapi_config: OpenAPIConfig(
        title='Your Awesome Project',
        version='0.1.0',
    ),
    Settings.openapi_examples_seed: EMPTY,  # turned off by default
    # OpenAPI static CDN configuration:
    Settings.openapi_static_cdn: {},
    # We validate some HTTP spec things by default to be strict,
    # can be disabled:
    Settings.no_validate_http_spec: frozenset(),
    # Semantic schema generation:
    Settings.validate_responses: True,
    Settings.semantic_schema: True,
    Settings.exclude_validate_responses: frozenset(),
    Settings.semantic_responses: EMPTY,
    Settings.exclude_semantic_responses: frozenset(),
    Settings.semantic_auth: EMPTY,
    Settings.exclude_semantic_auth: frozenset(),
    Settings.semantic_schema_providers: [  # Fooling `importlinter`:
        # Optional response validation:
        module_loading.import_string(
            'dmr.semantic_schema.ResponseValidationSpecProvider',
        )(),
        # CSRF:
        module_loading.import_string(
            'dmr.security.csrf.CSRFSemanticSchemaProvider',
        )(),
    ],
    # Defaults to the `validate_responses` setting if `EMPTY`:
    Settings.validate_events: EMPTY,
    Settings.responses: [],  # global responses, for response validation
    Settings.global_error_handler: 'dmr.errors.global_error_handler',
    Settings.global_error_context: {},
    # Settings for middleware:
    Settings.django_treat_as_post: frozenset(('PUT', 'PATCH')),
}

assert all(setting_key in _DEFAULTS for setting_key in Settings), (  # noqa: S101
    'Some Settings keys do not have default values'
)


@lru_cache(maxsize=MAX_CACHE_SIZE)
def _resolve_defaults() -> Mapping[str, Any]:
    """
    Resolve all ``django-modern-rest`` settings with defaults.

    The result is cached using ``@lru_cache`` for performance.
    When testing with custom settings, you *must* call
    :func:`clear_settings_cache` before and after modifying
    Django settings to ensure the cache is invalidated properly.
    """
    from django.conf import settings  # noqa: PLC0415

    return getattr(settings, DMR_SETTINGS, _DEFAULTS)


@lru_cache(maxsize=MAX_CACHE_SIZE)
def resolve_setting(
    setting_name: Settings,
    *,
    import_string: bool = False,
) -> Any:
    """
    Resolves setting by *setting_name*.

    The result is cached using ``@lru_cache`` for performance.
    When testing with custom settings, you *must* call
    :func:`clear_settings_cache` before and after modifying
    Django settings to ensure the cache is invalidated properly.
    """
    setting = _resolve_defaults().get(
        setting_name,
        _DEFAULTS[setting_name],
    )
    if import_string and isinstance(setting, str):
        return module_loading.import_string(setting)
    return setting  # pyright: ignore[reportUnknownVariableType]
