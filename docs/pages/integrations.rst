Integrations
============

- Big list of Django integrations: https://github.com/wsvincent/awesome-django
- Big list of ``django-modern-rest`` awesome things: https://github.com/kondratevdev/awesome-django-modern-rest

.. warning::

  In the future - some integrations from this list might be included
  into the core of ``django-modern-rest`` package. Or ship as plugins.

  If you are interested in something:
  `open an issue <https://github.com/wemake-services/django-modern-rest/issues>`_.


``django-modern-rest`` must be compatible with the most packages
from the ``django`` ecosystem. To do so, we support:

- All the regular ``View`` based APIs like mixins,
  since :class:`~dmr.controller.Controller` is a subclass of ``View``
- :doc:`Middlewares <middleware>` to wrap any existing middleware
- Decorators, thanks to :func:`~dmr.decorators.endpoint_decorator`
  and :func:`~dmr.decorators.dispatch_decorator`
- :doc:`external-views` to integrate any existing views
  into ``django-modern-rest``, including regular ``django``,
  ``django-rest-framework``, and ``django-ninja``


.. _controller-csrf:

CSRF
----

Django supports
`Cross Site Request Forgery <https://docs.djangoproject.com/en/stable/ref/csrf/>`_
protection.

We support both ways of enforcing CSRF checks:

- Via :class:`django.middleware.csrf.CsrfViewMiddleware` middleware
- Via :func:`django.views.decorators.csrf.csrf_protect` decorator

By default we exempt all controllers from CSRF checks, unless:

1. :attr:`~dmr.controller.Controller.csrf_exempt`
   is set to ``False`` for a specific controller
2. Endpoints protected by
   :class:`~dmr.security.django_session.auth.DjangoSessionSyncAuth`,
   :class:`~dmr.security.django_session.auth.DjangoSessionAsyncAuth`
   or :class:`~dmr.security.jwt.auth.CookieJWTSyncAuth`,
   :class:`~dmr.security.jwt.auth.CookieJWTAsyncAuth`
   will require CSRF as well. Because using cookies
   for auth with explicit CSRF is not secure

These two ways are completely different implementation wise:

1. The first option is handled by the Django,
   before we enter the controller / endpoint.
   The possible error will be handled by ``CSRF_FAILURE_VIEW``
2. Our own checks do run inside the endpoint and errors that we raise
   go through our regular :doc:`error-handling` route

.. note::

   Detailed CSRF failure reason on response content
   will be exposed only in debug mode for security reasons.

Here's an example of how you can re-enable CSRF for a specific controller:

.. literalinclude:: /examples/integrations/controller_csrf.py
  :caption: views.py
  :language: python
  :linenos:

Next: see `CSRF_FAILURE_VIEW <https://docs.djangoproject.com/en/stable/ref/settings/#csrf-failure-view>`_
Django setting value to configure how CSRF failure view will work.
To do so, we use :func:`~dmr.security.csrf.build_csrf_handler` function:

.. code-block:: python
  :caption: settings.py

  >>> from dmr.security.csrf import build_csrf_handler
  >>> from dmr.plugins.pydantic import PydanticSerializer

  >>> CSRF_FAILURE_VIEW = build_csrf_handler(
  ...     'api/',
  ...     serializer=PydanticSerializer,
  ... )

This configuration will work similarly
to :func:`~dmr.routing.build_404_handler`:

- It will check the request path, if it starts with ``'api/'``,
  we will negotiate the renderer and return
  the expected error in the default format
- If not, it will return the regular Django HTML page

We automatically inject CSRF response specs and security schemes
in endpoints for controllers with ``csrf_exempt = False``
and unsafe HTTP methods like ``POST``, etc.
We do so with the help
of :data:`~dmr.settings.Settings.semantic_schema_providers` setting
and :class:`~dmr.security.csrf.CSRFSemanticSchemaProvider`
response spec provider.

.. note::

  CSRF security requirement specs are injected with ``AND`` logic.
  In cookie mode (``CSRF_USE_SESSIONS = False``), both ``csrf`` (cookie)
  and ``csrf_header`` (header) are injected. In session mode
  (``CSRF_USE_SESSIONS = True``), only ``csrf_header`` (header) is injected.
  If you have existing auth instances, you will have to satisfy
  both auth and CSRF requirements. Just like in the runtime.

.. seealso::

  https://docs.djangoproject.com/en/6.1/howto/csrf

Customizing error model
~~~~~~~~~~~~~~~~~~~~~~~

Since we support full :ref:`error customization <customizing-error-messages>`
we also support this feature for CSRF responses.

To change the error message format you will need:

- Pass needed *format_error* callback parameter
  to :func:`~dmr.security.csrf.build_csrf_handler`
- Customize ``error_model`` parameter
  to :class:`~dmr.security.csrf.CSRFSemanticSchemaProvider`
  in :data:`~dmr.settings.Settings.semantic_schema_providers` setting

Customizing error class
~~~~~~~~~~~~~~~~~~~~~~~

CSRF checks also support :ref:`error-context` customization,
like all other features.

When customizing status code of :exc:`dmr.exceptions.CSRFError`,
make sure that it is aligned with ``status_code`` parameter
of :func:`~dmr.security.csrf.build_csrf_handler`.


.. _bring-your-own-di:

Bring your own DI
-----------------

We don't have any opinions about any DI that you can potentially use.
Because ``django-modern-rest`` is compatible with any of the existing ones.

Use any DI that you already have or want to use with ``django``.

Try any of these officially recommended tools:

- https://github.com/maksimzayats/diwire
  with the official
  `django-modern-rest how-to <https://docs.diwire.dev/howto/web/django-modern-rest.html>`_
- https://github.com/reagento/dishka with the help of https://github.com/arturboyun/dmr-dishka plugin
- https://github.com/bobthemighty/punq

Or any other one that suits your needs :)


Typing
------

Django does not have type annotations, by default,
so ``mypy`` won't type check Django apps by default.
But, when `django-stubs <https://github.com/typeddjango/django-stubs>`_
is installed, type checking starts to shine.

So, when you use ``mypy``, you will need
to install ``django-stubs`` together with ``django-modern-rest``
to have the best type checking experience.

This package is included in ``pyright`` by default. No actions are required.

We check ``django-modern-rest`` code with ``mypy`` and ``pyright``
strict modes in CI, so be sure to have the best typing possible.

See our
`project template <https://github.com/wemake-services/wemake-django-template>`_
to learn how typing works, how ``mypy`` is configured,
how ``django-stubs`` is used.


Pagination
----------

See :doc:`pagination` —
we support both limit/offset
and cursor-based pagination out of the box.


Filters
-------

No special integration with
`django-filter <https://github.com/carltongibson/django-filter>`_
is required.

Everything just works:

.. literalinclude:: /examples/integrations/filters.py
  :caption: views.py
  :language: python
  :linenos:


Health Checks
-------------

We recommend using
`django-health-check <https://github.com/codingjoe/django-health-check>`_
for monitoring your application's health.

No special integration is required — the package works out-of-the-box with
``django-modern-rest``. Simply install it, include its URLs in your main
urlconf, and add the desired check apps to ``INSTALLED_APPS``.

For advanced configuration, please refer to the
`django-health-check documentation <https://codingjoe.dev/django-health-check>`_.


CORS Headers
------------

No special integration with
`django-cors-headers <https://github.com/adamchainz/django-cors-headers>`_
is required.

Everything just works.


.. _content_security_policy:

Content Security Policy (CSP)
-----------------------------

No special integration with
`django-csp <https://github.com/mozilla/django-csp>`_
is required.

Everything just works, but there is one important nuance:
``django-modern-rest`` itself only controls Django templates and local
initialization files. If you use OpenAPI UI renderers, final CSP compatibility
still depends on the upstream frontend bundle you choose.

The OpenAPI UI templates shipped by ``django-modern-rest`` avoid inline
``<script>`` blocks and pass schema data via Django's
:func:`django.utils.html.json_script`, so DMR's own templates work well with
stricter CSP setups.

Known caveats:

- Some upstream OpenAPI bundles inject styles at runtime, so a very strict
  policy can still break the page.
- When CSP is a hard requirement, start with local bundled assets and test
  the exact renderer and version you plan to deploy.

Example ``django-csp`` setup can be found in
`wemake-django-template <https://github.com/wemake-services/wemake-django-template/blob/master/%7B%7Bcookiecutter.project_name%7D%7D/server/settings/components/csp.py>`_.

If you use OpenAPI UIs, see :doc:`openapi/openapi`
for renderer-specific guidance.


.. _conditional-requests:

Conditional requests (ETag)
---------------------------

Django has built-in support for conditional request processing
(``If-None-Match``, ``If-Modified-Since``, ``304 Not Modified``):

With ``django-modern-rest`` you can integrate it via
:func:`~dmr.decorators.wrap_middleware`
and :func:`django.views.decorators.http.condition`.


.. literalinclude:: ../../django_test_app/server/apps/etag/views.py
  :caption: etag.py
  :language: python
  :linenos:

.. seealso::

    https://docs.djangoproject.com/en/stable/topics/conditional-view-processing


HTMX
----

Works with `django-htmx <https://github.com/adamchainz/django-htmx>`_
out of the box.


dj-rest-auth
------------

.. versionadded:: 0.15.0

We support ``dj-rest-auth`` in two different ways:

1. By using it directly and integrating into :func:`~dmr.routing.external_path`
   as DRF views
2. By using ``django-allauth`` with headless mode
   and :func:`~dmr.routing.external_path`

We also have a skill for the migration from ``dj-rest-auth``: :doc:`ai/dmr-from-dj-rest-auth`.
