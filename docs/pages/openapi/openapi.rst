OpenAPI
=======

We support OpenAPI versions from ``3.1.0`` through ``3.2.0``,
including every object and field that these specifications define.

.. note::

  By default, we use OpenAPI ``3.1.0``, since tooling such as Swagger, Scalar,
  Redoc, and Stoplight does not yet fully support the latest specification.
  You can track the `current progress here <https://github.com/wemake-services/django-modern-rest/issues/519>`_.

.. important::

  OpenAPI ``3.0.x`` is not supported. It predates JSON Schema,
  while we generate all model schemas as JSON Schema with ``pydantic``
  or ``msgspec``. Passing it to :class:`dmr.openapi.OpenAPIConfig`
  raises a ``ValueError``.


Setting up OpenAPI views
------------------------

We support:

- `Swagger <https://github.com/swagger-api/swagger-ui>`_
  with :class:`~dmr.openapi.views.SwaggerView`
- `Redoc <https://github.com/Redocly/redoc>`_
  with :class:`~dmr.openapi.views.RedocView`
- `Scalar <https://github.com/scalar/scalar>`_
  with :class:`~dmr.openapi.views.ScalarView`
- `Stoplight Elements <https://github.com/stoplightio/elements>`_
  with :class:`~dmr.openapi.views.StoplightView`
- ``openapi.json`` with :class:`~dmr.openapi.views.OpenAPIJsonView`
- ``openapi.yaml`` with :class:`~dmr.openapi.views.yaml.OpenAPIYamlView`
  when ``[openapi]`` extra is installed

.. important::

  We recommend installing ``'django-modern-rest[openapi]'`` when working with
  OpenAPI. It enables schema validation, adds
  :class:`~dmr.openapi.views.yaml.OpenAPIYamlView`, and supports
  :ref:`automatic example generation <openapi-examples-generation>`.

Here's how it works:

.. literalinclude:: /examples/openapi/setting_up_schema.py
  :caption: urls.py
  :language: python
  :linenos:

And then visit http://localhost:8000/docs/swagger/ (or any other renderer)
for the interactive docs.

.. image:: /_static/images/swagger.png
   :alt: Swagger view
   :align: center

What happens in the example above?

1. We create / take an existing API :class:`dmr.routing.Router` instance
   and create an OpenAPI schema
   from it using :func:`~dmr.openapi.build_schema`
2. Next, we define regular Django views that will serve you the API renderers
3. You can modify these views
   to :func:`require auth / role / permissions / etc <django.contrib.auth.decorators.login_required>`
   as all other regular Django views

Caching schema responses
~~~~~~~~~~~~~~~~~~~~~~~~

The schema conversion result is cached after the first conversion.

For public JSON/YAML schema endpoints, you can also cache the serialized
response with Django's
`cache_page decorator in URLconf <https://docs.djangoproject.com/en/stable/topics/cache/#specifying-per-view-cache-in-the-urlconf>`_:

.. literalinclude:: /examples/openapi/caching.py
  :caption: urls.py
  :language: python
  :linenos:

Cache hits skip JSON/YAML serialization. This example uses the ``default``
Django cache; configure its backend through
`CACHES <https://docs.djangoproject.com/en/stable/topics/cache/#setting-up-the-cache>`_.

Requirements for OpenAPI UIs
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The HTML OpenAPI renderers
(:class:`~dmr.openapi.views.SwaggerView`,
:class:`~dmr.openapi.views.RedocView`,
:class:`~dmr.openapi.views.ScalarView`, and
:class:`~dmr.openapi.views.StoplightView`)
depend on both Django templates and static files.

To use the bundled UI pages:

- Add ``'dmr'`` to ``INSTALLED_APPS``, so Django can discover the bundled
  renderer templates
- If you serve bundled assets locally, add
  ``'django.contrib.staticfiles'`` to ``INSTALLED_APPS``
- Configure Django templates so app templates can be discovered, for example
  by enabling
  `APP_DIRS <https://docs.djangoproject.com/en/stable/ref/settings/#std-setting-TEMPLATES-APP_DIRS>`_
  in the Django template backend
- Set
  `STATIC_URL <https://docs.djangoproject.com/en/stable/ref/settings/#std-setting-STATIC_URL>`_
  so Django can generate URLs for bundled static assets

In development, this is usually enough when using Django's development server.

In production, make sure your static files setup is correct as described in the
`Django static files documentation <https://docs.djangoproject.com/en/stable/howto/static-files/>`_
and the
`staticfiles app reference <https://docs.djangoproject.com/en/stable/ref/contrib/staticfiles/>`_.

If you switch renderers to CDN assets via
:data:`dmr.settings.Settings.openapi_static_cdn`,
local static file serving is no longer required for those assets,
but adding ``'dmr'`` to the list of installed apps and template
discovery are **still required**.

.. note::

  By default, Swagger, Redoc, Stoplight, and Scalar use bundled static assets
  shipped with ``django-modern-rest`` and served by Django.
  To switch any renderer to a CDN, configure
  :data:`dmr.settings.Settings.openapi_static_cdn`.
  Only renderers listed in that mapping will use CDN;
  all others keep using local static files.
  Exact bundled versions and license texts are documented in ``licenses/``.

  You can also modify the exact versions that we use for each tool this way.

  Example:

  .. code-block:: python
    :caption: settings.py

    >>> from dmr.settings import Settings

    >>> DMR_SETTINGS = {
    ...     Settings.openapi_static_cdn: {
    ...         # or `@5.32.1`, or whatever other version:
    ...         'swagger': 'https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.32.0',
    ...     },
    ... }


Choosing a renderer and CSP
---------------------------

For the general ``Content-Security-Policy`` setup with Django, see
:ref:`content_security_policy`.

For OpenAPI specifically, the main thing to keep in mind is that final CSP
compatibility still depends on the upstream renderer bundle you choose.

In general:

- :class:`~dmr.openapi.views.SwaggerView` is usually the best default when
  you want interactive docs with "try it out" support.
- :class:`~dmr.openapi.views.RedocView` is a good fit for mostly read-only,
  reference-style documentation.
- :class:`~dmr.openapi.views.ScalarView` and
  :class:`~dmr.openapi.views.StoplightView` are worth considering when you
  prefer their UI, but they tend to be more opinionated frontends with more
  moving parts.

Known caveats:

- If you switch to CDN assets, your CSP must allow those remote origins too.
- In practice, Swagger and Redoc are usually easier starting points than more
  feature-heavy frontend bundles.


Exporting the schema
--------------------

.. note::

   To use this feature, you must add ``'dmr'`` to ``INSTALLED_APPS`` in your
   Django settings.

You can export the OpenAPI schema to stdout using the ``dmr_export_schema``
management command. This is useful for sharing the schema, committing it to
version control, or automating client generation.

.. code-block:: bash

  # Default JSON output:
  python manage.py dmr_export_schema myapp.urls:schema

  # Pretty-printed and sorted:
  python manage.py dmr_export_schema myapp.urls:schema --indent 2 --sort-keys

  # YAML output (requires 'django-modern-rest[openapi]' extra):
  python manage.py dmr_export_schema myapp.urls:schema --format yaml --indent 2 --sort-keys

The positional argument is the import path to your
:class:`~dmr.openapi.openapi.OpenAPI` instance,
using a colon to separate the module from the attribute name
(e.g. ``myapp.urls:schema``).

Available options:

- ``--format`` — ``json`` (default) or ``yaml``
- ``--indent`` — number of spaces, default: ``2``
- ``--sort-keys`` — sort keys alphabetically in the output
- ``--no-ensure-ascii`` — do not quote all non-ascii chars


Detecting breaking changes
--------------------------

.. note::

   This feature requires the ``'django-modern-rest[openapi]'`` extra.

The ``dmr_check_breaking`` management command compares your current schema
with an older exported one and reports the changes
that break existing API clients:

.. code-block:: bash

  # Save the schema of the released API:
  python manage.py dmr_export_schema myapp.urls:schema > schema.json

  # Later, compare the current schema with the saved one:
  python manage.py dmr_check_breaking myapp.urls:schema schema.json

The saved schema can be a JSON or a YAML file.
The command reports removed operations and changes
in the schemas of request and response bodies.

.. code-block:: text

  [breaking] request: some values are no longer accepted
    at #/paths/~1users/post/requestBody/content/application~1json/schema
    affects POST /users
  [unknown] response: schema changed, compatibility unknown
    at #/paths/~1login/post/responses/200/content/application~1json/schema
    affects POST /login
  CommandError: Found 1 breaking change and 1 change with unknown compatibility

Each change has a level:

- ``breaking``: requests that were valid are now rejected,
  or responses can contain something that old clients do not expect
- ``unknown``: a body schema has changed
  and the change cannot be proven compatible or breaking

An optional property added to an object is not reported.

The command fails when it finds ``breaking`` changes.
Pass ``--strict`` to also fail on ``unknown`` ones.

The same check is available from Python
as :func:`~dmr.openapi.breaking.find_breaking_changes`.


Customizing OpenAPI config
--------------------------

We support customizing :class:`dmr.openapi.OpenAPIConfig`
that will be used for the final schema in two ways:

1. By defining :data:`dmr.settings.Settings.openapi_config` setting
   inside ``DMR_SETTINGS`` in your ``settings.py``
2. By passing ``OpenAPIConfig`` instance
   into :func:`~dmr.openapi.build_schema`

For example, this is how you can change some OpenAPI metadata,
including the spec version:

.. literalinclude:: /examples/openapi/custom_config.py
  :caption: urls.py
  :language: python
  :linenos:

You can also pass ``components`` and other parts of the OpenAPI spec
from some other source, like pre-existing schemas.

To learn more, see :doc:`../external-views` guide.


.. _customizing_openapi_context:

Customizing OpenAPI context
---------------------------

.. versionadded:: 0.16.0

To replace some internal logic, subclass :class:`~dmr.openapi.OpenAPIContext`
and set the corresponding ``*_cls`` attribute to your subclass.
Pass an instance of your context to :func:`~dmr.openapi.build_schema`.
Configuration values stay in :class:`~dmr.openapi.OpenAPIConfig`;
behavioral customizations belong in the generator, registries,
or merger subclasses.

For example, this context generates operation IDs without controller names:

.. literalinclude:: /examples/openapi/custom_context.py
   :language: python
   :linenos:

``POST /api/user/`` now has the operation ID ``postApiUser``.
Calling the base generator with an empty controller-name argument preserves
explicit endpoint ``operation_id`` values and duplicate detection.
If you replace the generation logic entirely, your implementation must
handle explicit IDs and register the final ID with
``self._context.registries.operation_id.register()`` to retain those guarantees.


Customizing OpenAPI generation
------------------------------

Customizing schema
~~~~~~~~~~~~~~~~~~

We delegate all schema generation to the model's library directly.
To do so, we use :class:`~dmr.serializer.BaseSchemaGenerator`
subclasses for different serializers.

To customize a schema, use the native methods.

.. tabs::

  .. tab:: msgspec

    Docs: https://msgspec.dev/jsonschema

    .. literalinclude:: /examples/openapi/msgspec_customization.py
      :caption: dtos.py
      :language: python
      :linenos:
      :no-imports-spoiler:

  .. tab:: pydantic

    Docs: https://docs.pydantic.dev/latest/concepts/json_schema

    .. literalinclude:: /examples/openapi/pydantic_customization.py
      :caption: dtos.py
      :language: python
      :linenos:
      :no-imports-spoiler:

    Common features:

    - You can completely redefine the schema generation with providing
      :class:`pydantic.json_schema.WithJsonSchema` annotation
      or by overriding ``__get_pydantic_json_schema__`` method
      on a pydantic model
    - You can change the ``title`` of generics pydantic models
      by redefining :meth:`pydantic.BaseModel.model_parametrized_name`

.. note::

  By default docstring or ``__doc__`` from the model is used as a description.

.. rubric:: Customizing schema generator

.. versionadded:: 0.16.0

You can also change the native tools schema generation behavior.

To do so, subclass the plugin's schema generator
and create your own serializer that uses it.

.. tabs::

  .. tab:: msgspec

    ``msgspec`` allows passing extra keyword arguments
    to :func:`!msgspec.json.schema`
    via :attr:`~dmr.plugins.msgspec.schema.MsgspecSchemaGenerator.json_schema_kwargs`.
    Note that ``ref_template`` and ``mode`` are always defined by us.

    Docs: https://msgspec.dev/jsonschema

  .. tab:: pydantic

    ``pydantic`` allows passing extra keyword arguments
    to :meth:`pydantic.TypeAdapter.json_schema`
    via :attr:`~dmr.plugins.pydantic.schema.PydanticSchemaGenerator.json_schema_kwargs`.
    Note that ``ref_template`` and ``mode`` are always defined by us.

    Docs: https://docs.pydantic.dev/latest/concepts/json_schema

Customizing path items
~~~~~~~~~~~~~~~~~~~~~~

:class:`~dmr.controller.Controller` allows customizing some metadata
for :class:`~dmr.openapi.objects.PathItem`:

.. literalinclude:: /examples/openapi/path_item_customization.py
  :caption: views.py
  :language: python
  :linenos:

.. note::

  By default docstring or ``__doc__`` from the controller
  is used to generate summary and description
  for the :class:`~dmr.openapi.objects.PathItem`:
  its first paragraph becomes the summary
  and everything after it becomes the description.
  Set :attr:`~dmr.controller.Controller.summary`
  or :attr:`~dmr.controller.Controller.description`
  to ``None`` to leave them out of the schema.

``tags``, ``security``, ``servers``, ``deprecated``, ``external_docs``,
and ``callbacks`` are operation fields,
but they can also be set on the controller level
as defaults for all its operations. As everywhere in ``django-modern-rest``,
the first explicitly defined level wins: endpoint, then controller,
then router for ``tags`` and ``deprecated``,
or :class:`~dmr.openapi.OpenAPIConfig` for ``security``.
Set ``servers``, ``external_docs``, or ``callbacks`` to ``None``
on an endpoint to remove the controller value from that operation.

.. versionchanged:: 0.16.0
  Controller docstrings are now used as the default
  summary and description of a path item.
  Added ``deprecated``, ``external_docs``, and ``callbacks``
  controller attributes. ``servers`` is now dumped
  on every operation instead of the path item.

Customizing operation
~~~~~~~~~~~~~~~~~~~~~

:data:`~dmr.endpoint.modify` and :data:`~dmr.endpoint.validate`
can be used to customize the resulting :class:`~dmr.openapi.objects.Operation`
metadata.

.. literalinclude:: /examples/openapi/operation_customization.py
  :caption: views.py
  :language: python
  :linenos:

.. note::

  By default docstring or ``__doc__`` from endpoint's function definition
  is used to generate summary and description
  for the :class:`~dmr.openapi.objects.Operation`,
  by the same rules that a controller uses for its path item:
  its first paragraph becomes the summary
  and everything after it becomes the description.
  Pass ``summary=None`` or ``description=None``
  to leave them out of the schema.

.. versionchanged:: 0.16.0
  ``summary`` and ``description`` are now resolved one at a time.
  Passing only one of them used to drop the docstring entirely.

.. _customizing_security_openapi:

Customizing security
~~~~~~~~~~~~~~~~~~~~

.. versionadded:: 0.16.0

Regular authentication is documented automatically:
each :class:`dmr.security.SyncAuth` and :class:`dmr.security.AsyncAuth`
instance from ``auth`` contributes its
:class:`~dmr.openapi.objects.SecurityScheme` objects —
possibly none, possibly several —
and needed security requirements for the operation.

Some security mechanisms, however, are not part of your Django app at all.
For example, an API gateway that checks a header before the request
reaches you, or mTLS between the services in your cluster.
Use ``security`` to document them, it accepts any sequence of
:class:`~dmr.openapi.objects.SecurityRequirement` objects.

.. warning::

  ``security`` only documents a mechanism in the schema,
  it is never enforced at runtime. Use ``auth`` to actually
  protect your endpoints, see :doc:`/pages/auth/common`.

.. literalinclude:: /examples/openapi/security_requirements.py
  :caption: urls.py
  :language: python
  :linenos:

Security requirements can be defined on three levels,
just like ``auth`` is defined:

1. In settings with ``security`` of :class:`~dmr.openapi.OpenAPIConfig`,
   it applies to all endpoints of your app
   and it is also used as the document-level ``security``
2. On a controller with
   the :attr:`~dmr.controller.Controller.security` attribute,
   it applies to all endpoints of this controller
3. On an endpoint with ``security`` of
   :deco:`~dmr.endpoint.modify` and :deco:`~dmr.endpoint.validate`

These rules define how the final list is built:

- Levels are not merged together, the first explicitly defined level wins:
  endpoint, then controller, then settings.
  This is how all other metadata is resolved as well
- Setting ``security=None`` or ``security=[]``
  on an endpoint or a controller disables
  all less specific levels, exactly like ``auth=None`` does.
  Without ``auth`` such an operation gets ``security: []``,
  which opts out of the document-level requirements
  instead of inheriting them
- The resolved requirements are merged with the requirements
  generated from ``auth`` by
  :attr:`~dmr.openapi.generators.SecuritySchemeGenerator.security_merger`.
  By default, they are added as-is *after* the ``auth`` ones,
  each requirement is an alternative: a client can satisfy any of them
- The default merger raises :class:`~dmr.exceptions.EndpointMetadataError`
  during the schema generation when the same requirement is present twice,
  for example, when ``security`` repeats what ``auth`` already generates
- Security schemes used in ``security`` are **not** registered automatically,
  declare them in ``components`` of :class:`~dmr.openapi.OpenAPIConfig`.
  Schemes that ``auth`` registers can be reused in ``security``

To change how ``auth`` and ``security`` are merged, for example,
to require both of them at once with ``AND`` logic,
subclass :class:`~dmr.semantic_schema.SecurityRequirementMerger`
and set its instance as ``security_merger`` of your
:class:`~dmr.openapi.generators.SecuritySchemeGenerator` subclass.
Then use this generator in your OpenAPI context,
see :ref:`customizing_openapi_context`.

.. note::

  Do not use ``security`` to change the schema that was generated by ``auth``.
  Subclass the auth class you need and override
  :meth:`dmr.security.SyncAuth.security_schemes`
  or :meth:`dmr.security.SyncAuth.security_requirements` instead.

.. danger::

  Setting ``security`` only modifies the OpenAPI spec,
  not the runtime enforcing of the security.
  Only use it to describe the schema.

  Prefer ``auth`` whenever possible.

Customizing router-level metadata
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

:class:`~dmr.routing.Router` supports ``tags`` and ``deprecated`` parameters
to apply OpenAPI metadata to all operations in the router:

.. literalinclude:: /examples/openapi/router_metadata.py
  :caption: urls.py
  :language: python
  :linenos:

- ``tags``: List of strings to group operations in OpenAPI documentation
- ``deprecated``: Boolean flag to mark all operations in this router as deprecated

Router tags are used for operations without controller-level
or endpoint-level tags, and deprecated is set to ``True``
if either the router or endpoint has it enabled.

You can also set ``tags`` and ``deprecated`` at the individual endpoint level
via :data:`~dmr.endpoint.modify` to override router-level settings.

.. _customizing_tags_openapi:

Customizing tags
~~~~~~~~~~~~~~~~

Tags can be defined on three levels:

1. On a router with the ``tags`` parameter
2. On a controller with
   the :attr:`~dmr.controller.Controller.tags` attribute,
   it applies to all endpoints of this controller
3. On an endpoint with the ``tags`` parameter
   of :data:`~dmr.endpoint.modify` or :data:`~dmr.endpoint.validate`

The most specific level wins, tags are not merged:
endpoint tags override controller tags,
controller tags override router tags.
Set ``tags=None`` to have no tags at all.
To merge tags from different levels, do it explicitly:

.. literalinclude:: /examples/openapi/controller_tags.py
  :caption: views.py
  :language: python
  :linenos:

.. versionadded:: 0.16.0
  Controller-level ``tags``.

.. versionchanged:: 0.16.0
  Tags from different levels used to be merged.

.. _customizing_parameter_openapi:

Customizing parameter
~~~~~~~~~~~~~~~~~~~~~

There are different styles and other features
that :class:`~dmr.openapi.objects.Parameter` supports
in `OpenAPI Parameters <https://learn.openapis.org/specification/parameters.html>`_.

For example, if you want to change how :data:`~dmr.components.Query`
parameter is documented with the help
of :class:`dmr.openapi.objects.ParameterMetadata` annotation:

.. literalinclude:: /examples/openapi/parameter_customization.py
  :caption: views.py
  :language: python
  :linenos:

.. _customizing_body_openapi:

Customizing media types
~~~~~~~~~~~~~~~~~~~~~~~

There are different metadata fields, like ``examples`` and ``encoding``,
that :class:`~dmr.openapi.objects.MediaType` supports
in `OpenAPI MediaType <https://spec.openapis.org/oas/latest#media-type-object>`_.

For example, if you want to change how :data:`~dmr.components.Body`
provides examples,
you can use :class:`dmr.openapi.objects.MediaTypeMetadata` annotation:

.. literalinclude:: /examples/openapi/request_body_customization.py
  :caption: views.py
  :language: python
  :linenos:

We also support the same way for conditional types:

.. literalinclude:: /examples/openapi/request_conditional_body_customization.py
  :caption: views.py
  :language: python
  :linenos:

And for :data:`~dmr.components.FileMetadata`:

.. literalinclude:: /examples/openapi/request_files_customization.py
  :caption: views.py
  :language: python
  :linenos:

Customizing response
~~~~~~~~~~~~~~~~~~~~

:class:`~dmr.metadata.ResponseSpec` supports all the metadata fields
that :class:`~dmr.openapi.objects.Response` has.

Providing an explicit :class:`~dmr.openapi.objects.Link` for ``schemathesis``
`stateful API testing <https://schemathesis.readthedocs.io/en/stable/explanations/stateful>`_
would look like so:

.. literalinclude:: /examples/openapi/response_customization.py
  :caption: views.py
  :language: python
  :linenos:

Specification extensions
~~~~~~~~~~~~~~~~~~~~~~~~

`Specification extensions <https://spec.openapis.org/oas/v3.1.0#specification-extensions>`_
are custom keys that start with ``x-``,
OpenAPI allows them on almost every object.
All objects in ``dmr.openapi.objects`` that support them
have the ``x_extensions`` field, its keys are dumped
next to the object's own keys.
Only :class:`~dmr.openapi.objects.Reference`
and :data:`~dmr.openapi.objects.SecurityRequirement`
cannot be extended, as the spec requires.

Extensions can also be set without building the objects by hand,
each setting describes exactly one object:

- :attr:`~dmr.openapi.OpenAPIConfig.x_extensions`
  for the root :class:`~dmr.openapi.openapi.OpenAPI` document
- :attr:`~dmr.controller.Controller.x_extensions`
  for the :class:`~dmr.openapi.objects.PathItem` of the controller
- ``x_extensions`` of :data:`~dmr.endpoint.modify`
  and :data:`~dmr.endpoint.validate`
  for the :class:`~dmr.openapi.objects.Operation` of the endpoint
- :class:`~dmr.openapi.objects.ParameterMetadata` for parameters
- :class:`~dmr.openapi.objects.MediaTypeMetadata` for request body media types
- :class:`~dmr.metadata.ResponseSpec` for responses

.. important::

  ``x_extensions`` is unique among our settings:
  it is never inherited from a less specific level
  and never merged across levels.
  Other settings, like ``tags`` or ``servers``, configure
  a single operation field, so a controller value is a sensible
  default for all its operations.
  Extensions belong to every OpenAPI object separately:
  a path item and its operations are different objects
  with different extensions, so a controller value describes
  the path item only, and an endpoint value describes
  the operation only. Inheriting or merging them would put
  path item extensions on objects they were never meant for.

.. literalinclude:: /examples/openapi/x_extensions.py
  :caption: views.py
  :language: python
  :linenos:

Keys must start with ``x-``.
We validate ``x_extensions`` of :data:`~dmr.endpoint.modify`
and :data:`~dmr.endpoint.validate` at import time
and let ``openapi-spec-validator`` report invalid ones elsewhere.
:func:`~dmr.openapi.load_schema` keeps extensions
of external schemas as well.

.. versionadded:: 0.16.0


.. _openapi-examples-generation:

Examples generation
-------------------

If you installed ``'django-modern-rest[openapi]'`` extra
and enabled :data:`~dmr.settings.Settings.openapi_examples_seed` setting,
we will generate missing examples in your OpenAPI schemas using
`polyfactory <https://github.com/litestar-org/polyfactory>`_.

They will not have the best data quality, since
they are clearly autogenerated from fake data,
but sometimes it is better than nothing.

.. literalinclude:: /examples/openapi/example_generation.py
  :caption: views.py
  :language: python
  :linenos:

.. important::

  However, we recommend adding semantic named examples by hand.

.. note::

  Generated examples are written to the JSON Schema ``examples`` list,
  not to the OAS ``example`` keyword, which OpenAPI 3.2 deprecates
  inside Schema Objects. Examples that you write by hand
  are never rewritten.

.. note::

  The seed is a global setting, it cannot be changed
  per controller or per endpoint.
  Generated examples are stored on shared ``components/schemas`` entries,
  which several endpoints and controllers can reference at once.
  See :data:`~dmr.settings.Settings.openapi_examples_seed` for the reasoning.


Custom example providers
~~~~~~~~~~~~~~~~~~~~~~~~

A serializer can provide its own example providers for types
the example factory cannot generate on its own
(for example, your own classes or types from optional dependencies),
or when you want specific example values instead of random ones.
Set :attr:`dmr.serializer.BaseSerializer.examples_hook` on your serializer:
it receives the example factory class (see :class:`dmr.serializer.ExampleFactory`)
and returns a mapping of types to no-argument callables
that generate example values of these types.
The factory class also exposes the seeded ``__faker__`` and ``__random__``
instances, so providers that use them stay reproducible
with the same seed.

.. literalinclude:: /examples/openapi/example_custom_providers.py
  :caption: views.py
  :language: python
  :linenos:


Top level API
-------------

This is how OpenAPI spec is generated, top level overview:

.. mermaid::
  :caption: OpenAPI spec generation
  :config: {"theme": "forest"}

  graph
      Start[build_schema] --> OpenAPIContext[OpenAPIContext];
      Start[build_schema] --> Router[Router];
      OpenAPIContext --> OpenAPIConfig[OpenAPIConfig];
      Router -->|for each controller| Controller[Controller.get_schema];
      Router -->|for each defined auth| SecurityScheme[Auth.security_scheme];
      Controller -->|for each endpoint| Endpoint[Endpoint.get_schema];
      Endpoint -->|for each component| ComponentParser[ComponentParser.get_schema]
      Endpoint -->|for each response| ResponseSpec[ResponseSpec.get_schema];
      Endpoint -->|for each used auth| SecurityRequirements[Auth.security_requirements];
      ComponentParser -->|for each schema| Schema[serializer.schema_generator.get_schema];
      ResponseSpec -->|for each schema| Schema[serializer.schema_generator.get_schema];

We have several major design principles that define our API:

1. Regular user-facing objects must know how to build the OpenAPI schema.
   For example: :class:`~dmr.endpoint.Endpoint`,
   :class:`~dmr.controller.Controller`, and :class:`~dmr.routing.Router`
   all know how to build the spec for themselves.
   Since they are user-facing, it is easy to modify
   how the schema generation works if needed
2. All model schemas must be directly generated by their libraries.
   We don't do anything with the JSON Schema that is generated
   by ``pydantic`` or ``msgspec``. They can do a better job than we do.
   However, their schemas still can be customized.
   See :class:`~dmr.plugins.pydantic.schema.PydanticSchemaGenerator`
   and :class:`~dmr.plugins.msgspec.schema.MsgspecSchemaGenerator`

APIs for schema overrides
~~~~~~~~~~~~~~~~~~~~~~~~~

Useful APIs for users to override:

- :func:`dmr.openapi.build_schema` to change
  how :class:`~dmr.openapi.OpenAPIConfig`
  and :class:`~dmr.openapi.OpenAPIContext` are generated
- :meth:`dmr.routing.Router.get_schema` to change
  how :class:`~dmr.openapi.openapi.OpenAPI`
  and :class:`~dmr.openapi.objects.Components` are generated
- :meth:`dmr.controller.Controller.get_schema` to change how
  :class:`~dmr.openapi.objects.PathItem` objects are generated
- :meth:`dmr.endpoint.Endpoint.get_schema` to change how
  :class:`~dmr.openapi.objects.Operation` is generated
- :meth:`dmr.components.ComponentParser.get_schema` to change how
  :class:`~dmr.openapi.objects.Parameter` objects are generated
- :meth:`dmr.metadata.ResponseSpec.get_schema` to change how
  :class:`~dmr.openapi.objects.Response` objects are generated
- :meth:`dmr.security.SyncAuth.security_schemes`
  and :meth:`dmr.security.SyncAuth.security_requirements` to change how
  :class:`~dmr.openapi.objects.SecurityScheme` and requirements are generated

See :doc:`API reference </pages/api-reference/openapi/index>`.
