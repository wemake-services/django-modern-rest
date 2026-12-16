Configuration
=============

We use ``DMR_SETTINGS`` dictionary object to store all the configuration.
All keys are typed with :class:`~dmr.settings.Settings` enum keys
which can be used to both set and get settings.

.. note::

  Remember, that ``django-modern-rest`` settings
  are cached after the first access.
  If you need to modify settings dynamically
  in runtime use :func:`~dmr.settings.clear_settings_cache`.
  You can modify the size of cache with adjusting
  :envvar:`DMR_MAX_CACHE_SIZE` value.

Here are all keys and values that can be set.
As usual, all settings go to ``settings.py`` file in your Django project.

.. seealso::

  - Official Django settings docs:
    https://docs.djangoproject.com/en/5.2/topics/settings
  - ``django-split-settings`` configuration helper
    https://github.com/wemake-services/django-split-settings


We also validate defined settings in import time.
See :ref:`settings_validation` for more details.


.. _configuration-levels:

Configuration levels
--------------------

Most of the settings can be also configured on the controller level
with :class:`~dmr.controller.Controller` attributes
and on the endpoint level with :data:`~dmr.endpoint.modify`
and :data:`~dmr.endpoint.validate` parameters.

The most specific level always wins:

1. Endpoint values override controller values
2. Controller values override settings values

Values are never merged, they always redefine each other.

Every value on every level defaults to :data:`~dmr.types.EMPTY`,
which means "not set on this level, use the next one".
This is true for sequences, sets, booleans, and all other values.
``None`` is never a default: it is a real value that disables something,
like ``auth=None`` or ``tags=None``, and it is only allowed
where disabling makes sense.

Explicit empty values are real values as well, they are taken literally:
``auth=[]`` means "no auth on this level", it does not fall through
to the next level. So, ``auth=[]`` and ``auth=()`` work exactly
like ``auth=None`` does. The same is true for ``throttling``,
``security``, ``responses``, ``tags``, and all other sequences and sets.
Only :data:`~dmr.types.EMPTY` uses the next level.

Here's how one can use this system to achieve different strategies.
Let's use :doc:`authentication <auth/common>` as the example.

.. tabs::

  .. tab:: Override

    Overrides values from previous levels.

    .. literalinclude:: /examples/configuration/strategy_override.py
      :caption: views.py
      :linenos:
      :language: python

  .. tab:: Merge

    Merge values from previous levels.

    .. literalinclude:: /examples/configuration/strategy_merge.py
      :caption: views.py
      :linenos:
      :language: python

  .. tab:: Disable

    Disable values from previous levels.

    .. literalinclude:: /examples/configuration/strategy_disable.py
      :caption: views.py
      :linenos:
      :language: python

One can customize :attr:`~dmr.endpoint.Endpoint.metadata_merger_cls`
from the default :class:`~dmr.validation.metadata_merger.MetadataMerger`
to change how values are merged into the final metadata.
For example, it is possible to restore ``0.15.0`` behavior
and merge all sequences in a custom subclass, if it is needed.

.. versionchanged:: 0.16.0

  Values from different levels used to be merged.


Settings
--------

Class with all possible setting keys as enum:

To get settings use :func:`~dmr.settings.resolve_setting`
function together with ``Settings`` keys:

.. code:: python

  >>> from dmr.settings import Settings, resolve_setting

  >>> resolve_setting(Settings.responses)
  []

To set settings use:

.. code:: python

  >>> DMR_SETTINGS = {Settings.responses: []}

Class that can be used to properly type settings in user's code:
:class:`dmr.settings.SettingsDict`.


Content negotiation
-------------------

.. note::

  It is recommended to always install ``msgspec``
  with ``'django-modern-rest[msgspec]'`` extra for better performance.

.. data:: dmr.settings.Settings.parsers

  Default: :class:`dmr.parsers.JsonParser` or
  :class:`dmr.plugins.msgspec.MsgspecJsonParser` if installed.

  A list of instances of subtypes
  of :class:`~dmr.parsers.Parser`
  to serialize data from the requested text format,
  like json or xml, into python object.

  Custom configuration example, let's say you want to always use ``orjson``:

  .. code-block:: python
    :caption: settings.py

    import orjson
    from dmr.parsers import JsonParser
    DMR_SETTINGS = {Settings.parsers: [JsonParser(json_module=orjson)]}

  ``meteorjson`` is also supported with exactly the same API.

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.

.. data:: dmr.settings.Settings.renderers

  Default: :class:`dmr.renderers.JsonRenderer` or
  :class:`dmr.plugins.msgspec.MsgspecJsonRenderer` if installed.

  A list of instances of subtypes
  of :class:`~dmr.renderers.Renderer`
  to serialize python objects to the requested text format, like json or xml.

  Custom configuration example, let's say you want to always use ``orjson``:

  .. code-block:: python
    :caption: settings.py

    import orjson
    from dmr.renderers import JsonRenderer
    DMR_SETTINGS = {Settings.renderers: [JsonRenderer(json_module=orjson)]}

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.

.. data:: dmr.settings.Settings.validate_negotiation

  Default: ``EMPTY``

  Should we validate content negotiation?
  Meaning: ``django-modern-rest`` finds which parser and which renderer
  to use based on ``Content-Type`` and ``Accept`` headers.
  However, by mistake people can return responses with wrong ``Content-Type``
  if they construct responses manually.
  See :doc:`negotiation` for more info.

  Defaults to the value set in :data:`~dmr.settings.Settings.validate_responses`
  for convenience if this value is :data:`~dmr.types.EMPTY`.

  To disable the content negotiation validation globally, use:

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {
    ...     Settings.validate_negotiation: False,
    ... }


Response handling
-----------------

.. data:: dmr.settings.Settings.responses

  Default: ``[]``

  The list of global :class:`~dmr.metadata.ResponseSpec`
  object that will be added to endpoints' metadata
  as a possible response schema.

  Use it to set global responses' status codes like ``500``:

  .. code-block:: python
    :caption: settings.py

    >>> from http import HTTPStatus
    >>> from typing_extensions import TypedDict
    >>> from dmr import ResponseSpec

    >>> class Error(TypedDict):
    ...     detail: str

    >>> # If our API can always return a 500 response with `{"detail": str}`
    >>> # error message:
    >>> DMR_SETTINGS = {
    ...     Settings.responses: [
    ...         ResponseSpec(
    ...             Error,
    ...             status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
    ...         ),
    ...     ],
    ... }

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.

.. data:: dmr.settings.Settings.validate_responses

  Default: ``True``

  When some endpoint returns any data, we by default validate
  that this data matches the endpoint schema.

  So, this code will produce not only static typing error,
  but also a runtime error:

  .. code:: python

    >>> from dmr import Controller
    >>> from dmr.plugins.pydantic import PydanticFastSerializer

    >>> class MyController(Controller[PydanticFastSerializer]):
    ...     def get(self) -> list[str]:
    ...         return [1, 2]  # <- both static typing and runtime error

  But, there's a runtime cost to this. It is recommended to switch
  this validation off for production:

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {Settings.validate_responses: False}

  .. note::

    You can also switch off this validation per-controller
    with :attr:`~dmr.controller.Controller.validate_responses`
    and per-endpoint with ``validate_responses`` argument
    to :data:`~dmr.endpoint.modify`
    and :data:`~dmr.endpoint.validate`.

  We recommend setting this value to ``not DEBUG``.

.. data:: dmr.settings.Settings.exclude_validate_responses

  Default: ``frozenset()``

  Pass any status code that you don't want to be validated,
  even when :data:`~dmr.settings.Settings.validate_responses` is enabled.

  Unlike describing a response, this does not add anything
  to the OpenAPI schema: such responses are simply
  returned to the client as-is.
  See :ref:`error-responses-validation` for the details.

  .. code-block:: python
    :caption: settings.py

    >>> from http import HTTPStatus

    >>> DMR_SETTINGS = {
    ...     Settings.exclude_validate_responses: {
    ...         HTTPStatus.INTERNAL_SERVER_ERROR,
    ...     },
    ... }

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionadded:: 0.15.0

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.


Semantic schema generation
--------------------------

.. data:: dmr.settings.Settings.semantic_schema

  Default: ``True``

  When ``True``, parsers, renderers, and authentication classes
  automatically inject their semantic schema like response specs,
  security schemes, and security requirements into every endpoint's metadata.
  This data is then visible in the generated OpenAPI spec.

  Set to ``False`` to disable this auto-injection globally.
  User-defined schema (via ``@modify``, ``@validate``,
  controller ``responses``, ``Settings.responses``, or ``security``)
  are not affected by this flag.
  Runtime response validation still works as configured
  by ``Settings.validate_responses``.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {Settings.semantic_schema: False}

  .. versionadded:: 0.16.0

.. data:: dmr.settings.Settings.semantic_responses

  Default: ``EMPTY``

  When ``True``, parsers, renderers, and authentication classes
  automatically inject their semantic responses spec
  (e.g. ``422 Unprocessable Entity``, ``406 Not Acceptable``)
  into every endpoint's metadata.
  These responses are then visible in the generated OpenAPI spec.

  Set to ``False`` to disable this auto-injection globally.
  User-defined responses (via ``@modify``, ``@validate``,
  controller ``responses``, or ``Settings.responses``)
  are not affected by this flag.
  Runtime response validation still works as configured
  by ``Settings.validate_responses``.

  Defaults to the value set in :data:`~dmr.settings.Settings.semantic_schema`
  for convenience if this value is :data:`~dmr.types.EMPTY`.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {Settings.semantic_responses: False}

.. data:: dmr.settings.Settings.exclude_semantic_responses

  Default: ``frozenset()``

  Pass any status code, that you wanna exclude from semantic responses.

  .. code-block:: python
    :caption: settings.py

    >>> from http import HTTPStatus

    >> DMR_SETTINGS = {
    ...    Settings.exclude_semantic_responses: {
    ...        HTTPStatus.CONFLICT,
    ...    },
    ... }

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.

.. data:: dmr.settings.Settings.semantic_auth

  Default: ``EMPTY``

  When ``True``,  authentication classes
  automatically inject their semantic security requirements and security schemes
  into the final OpenAPI spec.

  Set to ``False`` to disable this auto-injection globally.
  User-defined schemes and ``security`` field
  (via ``@modify``, ``@validate``, etc) are not affected by this flag.

  Defaults to the value set in :data:`~dmr.settings.Settings.semantic_schema`
  for convenience if this value is :data:`~dmr.types.EMPTY`.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {Settings.semantic_auth: False}

  .. versionadded:: 0.16.0

.. data:: dmr.settings.Settings.exclude_semantic_auth

  Default: ``frozenset()``

  Exclude specific semantic security schemes and security requirements
  that auth instances produce from the spec.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {Settings.exclude_semantic_auth: {'jwt'}}

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionadded:: 0.16.0

.. data:: dmr.settings.Settings.semantic_schema_providers

  Default: ``[ResponseValidationSpecProvider(), CSRFSemanticSchemaProvider()]``

  Sequence of default system-wide semantic schema providers.
  By default we use :class:`~dmr.semantic_schema.ResponseValidationSpecProvider`
  and :class:`~dmr.security.csrf.CSRFSemanticSchemaProvider` to provide common
  responses and auth specs that can happen with all endpoints.
  Each endpoint will have these parts of the semantic schema,
  if their conditions are met.

  For example, ``CSRFSemanticSchemaProvider`` will inject
  for controller that have ``csrf_exempt=False``:
  - ``403`` status code response spec
  - ``csrf`` security requirement to all auth instances
  - Global ``csrf`` security scheme component

  :data:`~dmr.settings.Settings.exclude_semantic_responses`
  and :data:`~dmr.settings.Settings.exclude_semantic_auth`
  are also respected.

  .. code-block:: python
    :caption: settings.py

    >>> from http import HTTPStatus
    >>> from dmr.security.csrf import CSRFSemanticSchemaProvider

    >> DMR_SETTINGS = {
    ...    Settings.semantic_schema_providers: [
    ...        CSRFSemanticSchemaProvider(description='CSRF error'),
    ...    ],
    ... }

  You can customize instances of the response spec providers or add new ones.

  .. versionadded:: 0.16.0


Error handling
--------------

.. data:: dmr.settings.Settings.global_error_handler

  Default: ``'dmr.errors.global_error_handler'``

  Globally handle all errors in the application.
  You can use real object or string path for the object to be imported.
  Here's our error handling hierarchy:

  1. Per-endpoint with
     :meth:`~dmr.endpoint.Endpoint.handle_error`
     and :meth:`~dmr.endpoint.Endpoint.handle_async_error`
  2. Per-controller with
     :meth:`~dmr.controller.Controller.handle_error`
     or :meth:`~dmr.controller.Controller.handle_async_error`
  3. If nothing helped, ``'global_error_handler'`` is called

  See :func:`~dmr.errors.global_error_handler`
  for the callback type.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {Settings.global_error_handler: 'path.to.your.handler'}

.. data:: dmr.settings.Settings.global_error_context

  Default: ``{}``

  Allows customizing all the details of all internal exceptions.
  For example, one can change status codes that are produced
  by both the metadata and runtime behavior.

  See :func:`~dmr.errors.global_resolve_error`
  and :func:`~dmr.errors.maybe_replace_error_from_context` for more info.

  .. code-block:: python
    :caption: settings.py

    >>> from http import HTTPStatus
    >>> from dmr.exceptions import NotAuthenticatedError

    >>> class ForbiddenError(NotAuthenticatedError):
    ...      status_code = HTTPStatus.FORBIDDEN

    >>> DMR_SETTINGS = {
    ...     Settings.global_error_context: {
    ...          NotAuthenticatedError: ForbiddenError,
    ...     }
    ... }

  See :ref:`error-context` for more information and examples.

  .. versionadded:: 0.18.0


Authentication
--------------

.. data:: dmr.settings.Settings.auth

  Default: ``[]``

  Configure authentication rules for the whole API.

  To enable auth for all endpoints you can use:

  .. code-block:: python
    :caption: settings.py

    >>> from dmr.security.django_session import DjangoSessionSyncAuth

    >>> DMR_SETTINGS = {
    ...     Settings.auth: [
    ...         DjangoSessionSyncAuth(),
    ...     ],
    ... }

  If you use both sync and async controllers in your app,
  consider using :class:`~dmr.security.SyncOrAsyncAuth` for settings.
  All auth types must be importable in settings.

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.


Throttling
----------

.. data:: dmr.settings.Settings.throttling

  Default: ``[]``

  Configure throttling rules for the whole API.

  To enable throttling for all endpoints you can use:

  .. code-block:: python
    :caption: settings.py

    >>> from dmr.settings import Settings
    >>> from dmr.throttling import SyncThrottle, Rate

    >>> DMR_SETTINGS = {
    ...     Settings.throttling: [SyncThrottle(10, Rate.second)],
    ... }

  If you use both sync and async controllers in your app,
  consider using :class:`~dmr.throttling.SyncOrAsyncThrottle` for settings.
  All throttle types must be importable in settings.

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.


HTTP Spec validation
--------------------

.. data:: dmr.settings.Settings.no_validate_http_spec

  Default: ``frozenset()``

  A set of unique :class:`~dmr.settings.HttpSpec` codes
  to be globally disabled.

  We don't recommend disabling any of these checks globally.

  .. code-block:: python
    :caption: settings.py

    >>> from dmr.settings import HttpSpec

    >>> DMR_SETTINGS = {
    ...     Settings.no_validate_http_spec: {
    ...         HttpSpec.empty_request_body,
    ...     },
    ... }

  See :ref:`configuration-levels` on how
  to merge / override / disable this setting on multiple levels.

  .. versionchanged:: 0.16.0
    Controller and endpoint values are not merged anymore.


See :class:`dmr.settings.HttpSpec` for the available keys.


Streaming
---------

.. data:: dmr.settings.Settings.validate_events

  Default: ``EMPTY``

  Should we validate the events in all streams?
  Defaults to the value set in :data:`~dmr.settings.Settings.validate_responses`
  for convenience if this value is :data:`~dmr.types.EMPTY`.

  To disable the event validation globally, use:

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {
    ...     Settings.validate_events: False,
    ... }


OpenAPI
-------

.. data:: dmr.settings.Settings.openapi_config

  Default: ``OpenAPIConfig(title='Your Awesome Project', version='0.1.0')``

  Metadata to be used in the OpenAPI schema.

  See :class:`~dmr.openapi.OpenAPIConfig`
  for the available fields and their description.
  It can also be used to change the default OpenAPI spec version.
  Its ``security`` field is also the settings level of ``security``
  for all controllers and endpoints,
  see :ref:`customizing_security_openapi`.

  .. code-block:: python
    :caption: settings.py

    >>> from dmr.openapi.config import OpenAPIConfig

    >>> DMR_SETTINGS = {
    ...     Settings.openapi_config: OpenAPIConfig(
    ...         title='My Amazing App',
    ...         version='13.22.3',
    ...         openapi_version='3.2.0',
    ...     ),
    ... }

.. data:: dmr.settings.Settings.openapi_examples_seed

  Default: ``EMPTY``

  Random seed to use when generating missing examples in the OpenAPI spec.

  If set to :data:`~dmr.types.EMPTY`, no examples are generated.
  Existing examples won't be overridden.

  It only works if ``'django-modern-rest[openapi]'`` extra is installed.
  If `polyfactory <https://github.com/litestar-org/polyfactory>`_
  package is missing, no examples are generated.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {
    ...     Settings.openapi_examples_seed: 10,
    ... }

  .. note::

    This is a global setting, it cannot be changed
    per controller or per endpoint.
    Generated examples are stored on shared ``components/schemas`` entries,
    which several endpoints and controllers can reference at once,
    so there's no single endpoint to read a local seed from.
    See :ref:`openapi-examples-generation`.

  .. note::

    ``FutureDate`` and ``FutureDatetime`` examples still change with time:
    they have to be after now, so they cannot use fixed bounds.

.. data:: dmr.settings.Settings.openapi_static_cdn

  Default: ``{}``

  Optional mapping to switch OpenAPI renderers to CDN resources.
  Only renderers explicitly listed in this mapping will use CDN,
  the rest will use local bundled static files served by Django.

  Supported keys are:

  - ``swagger``: base URL to ``swagger-ui-dist`` (without file name)
  - ``redoc3``: full URL to the Redoc 3 standalone ES module (default version)
  - ``redoc``: full URL to the Redoc 2 standalone script (``version=2``)
  - ``scalar``: full URL to ``@scalar/api-reference`` standalone bundle
  - ``stoplight``: base URL to ``@stoplight/elements`` (without file name)

  .. versionchanged:: 0.18.0
    Redoc 3 is now the default. Each CDN key stays tied to its Redoc
    major version. If you only configured ``redoc``, the default view
    loads the bundled Redoc 3 module. Add ``redoc3`` to serve it from a CDN,
    or use ``RedocView.as_view(schema, version=2)`` to keep using Redoc 2
    with your existing CDN URL.

  You can also modify the exact versions that we use for each tool this way.

  .. code-block:: python
    :caption: settings.py

    >>> DMR_SETTINGS = {
    ...     Settings.openapi_static_cdn: {
    ...         'swagger': 'https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.32.1',
    ...         'redoc': 'https://cdn.redoc.ly/redoc/2.5.2/bundles/redoc.standalone.js',
    ...         'redoc3': 'https://unpkg.com/redoc@3.3.0/bundles/redoc.standalone.js',
    ...         'scalar': 'https://cdn.jsdelivr.net/npm/@scalar/api-reference@1.49.2/dist/browser/standalone.js',
    ...         'stoplight': 'https://unpkg.com/@stoplight/elements@9.0.16',
    ...     },
    ... }


Hacks
-----

.. data:: dmr.settings.Settings.django_treat_as_post

  Default: ``frozenset({'PUT', 'PATCH'})``

  By default Django only populates
  :attr:`django.http.HttpRequest.POST`
  and :attr:`django.http.HttpRequest.FILES`
  for ``POST`` requests.

  Some parsers like :class:`~dmr.parsers.MultiPartParser`
  require ``.POST`` and ``.FILES`` to be set to work with
  :data:`~dmr.components.Body`
  and :data:`~dmr.components.FileMetadata`.

  However, we build REST APIs where more methods are in use, not just ``POST``.
  So, we use this setting to populate ``.POST`` and ``.FILES``
  when parser is a subtype of either
  :class:`~dmr.parsers.SupportsFileParsing`
  or :class:`~dmr.parsers.SupportsDjangoDefaultParsing`
  and we work with components that require request body.

  .. note::

    This is a really advanced setting. If you are not creating
    your own components or your own parsers - do not change it.


Environment variables
---------------------

.. envvar:: DMR_MAX_CACHE_SIZE

  Default: ``1024``

  We use :func:`functools.lru_cache` in many places internally.
  For example:

  - To create json encoders and decoders only once
  - To create type validation objects
    in :class:`~dmr.serializer.BaseEndpointOptimizer`
  - To remember which parser and renderer were negotiated
    for a given ``Content-Type`` / ``Accept`` header value
    in :class:`~dmr.negotiation.RequestNegotiator`
    and :class:`~dmr.negotiation.ResponseNegotiator`

  You can control the size / memory usage with this setting.

  Increase if you have a lot of different return types
  or if your clients send a lot of distinct ``Accept`` headers.

.. envvar:: DMR_USE_COMPILED

  Default: ``1``

  We compile some modules to C-extensions with :ref:`mypyc`.
  If you want to disable the extensions and fallback to pure Python
  implementation, set this variable to ``0``.

  It is only recommended for debugging.
  It should be set to ``1`` in production for maximum speed.

See :doc:`API reference </pages/api-reference/configuration>`.
