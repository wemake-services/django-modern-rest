Error handling
==============

``django-modern-rest`` has 3 layers where errors might be handled.
It provides flexible error handling logic
on :class:`~dmr.endpoint.Endpoint`,
:class:`~dmr.controller.Controller`,
and :func:`global <dmr.errors.global_error_handler>` levels.

All error handling functions always accept 3 arguments:

1. :class:`~dmr.endpoint.Endpoint` where error happened
2. :class:`~dmr.controller.Controller` where error happened
3. Exception that happened

Here's how it works:

1. We first try to call ``error_handler`` that was passed into the endpoint
   definition via :data:`~dmr.endpoint.modify`
   or :data:`~dmr.endpoint.validate`
2. If it returns :class:`django.http.HttpResponse`, return it to the user
3. If it raises an error, call
   :meth:`~dmr.controller.Controller.handle_error` for sync
   controllers
   and :meth:`~dmr.controller.Controller.handle_async_error`
   for async controllers with this raised error
4. If controller's handler returns :class:`~django.http.HttpResponse`,
   return it to the user
5. If it raises an error, call configured global error handler
   with this raised error, by default
   it is :func:`~dmr.errors.global_error_handler` (it is always sync)

.. warning::

  There are two things to keep in mind:

  1. Async endpoints will require async ``error_handler`` parameter,
     Sync endpoints will require sync ``error_handler`` parameter.
     This is validated on endpoint creation
  2. We don't allow to define sync ``handle_error`` handlers
     for async controllers.
     We also don't allow async ``handle_async_error`` handlers
     for sync controllers.

.. note::

  :exc:`~dmr.response.APIError` does not follow any of these
  rules and has a default handler, which will convert an instance
  of ``APIError`` to :class:`~django.http.HttpResponse` via
  :meth:`~dmr.controller.Controller.to_error` call.

  You don't need to catch ``APIError`` in any way,
  unless you know what you are doing.

You can change the error instance that is handled during
the error handling pipeline. For example:

- Some ``YourCustomError`` happens in your endpoint
- It is handled in a custom endpoint-level handler,
  which raises ``YourIntermediateError`` instead
- Custom controller-level handler catches it and raises
  :exc:`~dmr.exceptions.ResponseError` instead
- ``ResponseError`` is handled by the default
  :func:`~dmr.errors.global_error_handler` and returns an expected response


Customizing endpoint error handler
----------------------------------

Let's pass custom error handling to a single endpoint:

.. literalinclude:: /examples/error_handling/endpoint.py
  :caption: views.py
  :language: python
  :linenos:

In this example we add error handling defined as ``division_error``
to ``patch`` endpoint, while keeping ``post`` endpoint
without a custom error handler.
So, the same request to ``post`` results in a default ``500`` response.

Per-endpoint's error handling has a priority
over per-controller and global handlers.

You can also define endpoint error handlers as controller methods
and pass them wrapped with :func:`~dmr.errors.wrap_handler`
as handlers. Like so:

.. literalinclude:: /examples/error_handling/wrap_endpoint.py
  :caption: views.py
  :language: python
  :linenos:

Customizing controller error handler
------------------------------------

Let's create custom error handling for the whole controller:

.. literalinclude:: /examples/error_handling/controller.py
  :caption: views.py
  :language: python
  :linenos:

In this example we are using `zapros <https://github.com/kap-sh/zapros>`_
HTTP client to proxy an HTTP ``GET`` and ``POST``
requests to some other API service.
If we fail to send a request and raise a specific HTTP client error,
we return an error with ``424`` error code.


.. _error-logging:

Logging errors
--------------

``django-modern-rest`` does not log anything by itself.
It is up to you to decide what should be logged and where.
We recommend using the regular Django logging
via the :mod:`logging` module and the ``LOGGING`` setting.
See `Django's logging docs <https://docs.djangoproject.com/en/stable/topics/logging/>`_.

First, let's see what Django already logs for you:

- Every response with a ``4xx`` or ``5xx`` status code is logged
  by Django to the ``django.request`` logger
  as a single line, like ``Service Unavailable: /reports/``.
  This includes responses that are returned by our error handlers
- When an exception is not handled by any of our handlers,
  it is reraised and Django logs it to ``django.request``
  as an error, with the full traceback

What is missing: when one of our handlers turns an exception
into a response, the original exception and its traceback are not logged.
This is the place where you might want to add logging.
Do not log errors that you reraise, or they will be logged twice.

Logging in a controller
~~~~~~~~~~~~~~~~~~~~~~~

Log the error in
:meth:`~dmr.controller.Controller.handle_error`
or :meth:`~dmr.controller.Controller.handle_async_error`
right before returning the response:

.. literalinclude:: /examples/error_handling/logging_controller.py
  :caption: views.py
  :language: python
  :linenos:

Pass the exception as ``exc_info`` to keep its traceback.
The same works for endpoint-level handlers.

Logging in the global handler
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To log all errors that are turned into responses in one place,
wrap :func:`~dmr.errors.global_error_handler`:

.. literalinclude:: /examples/error_handling/logging_global.py
  :caption: errors.py
  :language: python
  :linenos:

And then set it as your global handler:

.. code-block:: python
  :caption: settings.py

  >>> from dmr.settings import Settings

  >>> DMR_SETTINGS = {
  ...     Settings.global_error_handler: 'myapp.errors.logging_error_handler',
  ... }

This handler uses the same levels as Django:
``5xx`` responses are logged as errors and ``4xx`` as warnings.
Errors that cannot be handled are reraised, so Django logs them as usual.

Both examples use a regular module logger, ``logging.getLogger(__name__)``.
Add it to the ``LOGGING`` setting to choose handlers and levels.
If you want to see these messages together with Django's own request logs,
use the ``'django.request'`` logger name instead.

.. warning::

  Never log request bodies, headers, or full exception messages
  that can contain passwords, tokens or other sensitive user data.


Going further
-------------

Now you can understand how you can create:

- Endpoints with custom error handlers
- Controllers with custom error handlers
- :class:`~dmr.metadata.ResponseSpec` objects
  for new error response schemas

You can dive even deeper and:

- Subclass :attr:`~dmr.controller.Controller`
  and provide default error handling for this specific subclass
- Redefine :attr:`~dmr.controller.Controller.endpoint_cls`
  and change how one specific endpoint behaves on a deep level,
  see :meth:`~dmr.endpoint.Endpoint.handle_error`
  and :meth:`~dmr.endpoint.Endpoint.handle_async_error`


Error handling diagram
----------------------

The same error handling logic can be represented as a diagram:

.. mermaid::
  :caption: Error handling logic
  :config: {"theme": "forest"}

  graph TB
      Start[Request] --> Error{Error?};
      Error -->|Yes| ErrorContext[Do we need to change the error type?]
      ErrorContext --> Endpoint[Endpoint-level handler];
      Endpoint --> EndpointHandler{Raises or returns response?};
      EndpointHandler -->|response| Failure[Error response];
      EndpointHandler -->|raises| Controller[Controller-level handler];
      Controller --> ControllerHandler{Raises or returns response?};
      ControllerHandler -->|response| Failure[Error response];
      ControllerHandler -->|raises| Global[Global handler];
      Global --> GlobalHandler{Raises or returns response?};
      GlobalHandler -->|response| Failure[Error response];
      GlobalHandler -->|raises| Reraises[Reraises error];
      Error ---->|No| Success[Successful response];

.. note::

  If :ref:`handler500` is configured, it will catch all unhandled errors
  in the provided scope and return ``500`` errors with the correct payload.

See :ref:`error-context` to learn more how
to change the error type declaretively.


.. _error-responses-validation:

Validating error responses
--------------------------

Error responses are validated like any other response.
With :data:`~dmr.settings.Settings.validate_responses` enabled,
only the status codes that you describe are allowed to be returned.

This matters the most for ``500``: we raise
:exc:`~dmr.exceptions.InternalServerError` ourselves in several places,
and your own code can raise it as well.
An undescribed ``500`` will not reach the client, response validation
will replace it with ``422 Returned status code 500 is not specified``.

Pick the way that matches how much you promise to your clients:

.. tabs::

  .. tab:: Describe it

    The strictest option: ``500`` becomes a part of your public contract.

    It is listed in the OpenAPI schema, so clients can generate code
    for it and handle it in a typed way. Its body is still validated,
    so you cannot accidentally return something
    that does not match the schema.

    .. literalinclude:: /examples/error_handling/server_error_described.py
      :caption: views.py
      :language: python
      :linenos:
      :emphasize-lines: 16-20

    Use :data:`~dmr.settings.Settings.responses`
    to do the same for the whole API at once:

    .. code-block:: python
      :caption: settings.py

      >>> from http import HTTPStatus

      >>> from dmr import ResponseSpec
      >>> from dmr.errors import ErrorModel
      >>> from dmr.settings import Settings

      >>> DMR_SETTINGS = {
      ...     Settings.responses: [
      ...         ResponseSpec(
      ...             ErrorModel,
      ...             status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
      ...         ),
      ...     ],
      ... }

  .. tab:: Test it, disable validation

    Here ``500`` is a bug and not a feature, so we don't promise it
    to anyone. Instead, we cover the endpoint with tests to be sure
    that regular requests never produce it:

    .. literalinclude:: /examples/error_handling/server_error_undocumented.py
      :caption: views.py
      :language: python
      :linenos:

    .. literalinclude:: /examples/error_handling/server_error_test.py
      :caption: tests.py
      :language: python
      :linenos:

    And then we turn the validation off in production,
    where it costs performance anyway, see :ref:`response_validation`:

    .. code-block:: python
      :caption: settings.py

      >>> DMR_SETTINGS = {Settings.validate_responses: False}

    In development the validation is still on, so an unexpected ``500``
    shows up as a ``422`` telling you that this status code
    is not described. Which is exactly what it is: an undescribed response.

  .. tab:: Exclude it

    The simplest option: keep the validation on,
    but tell us not to validate this status code
    with :data:`~dmr.settings.Settings.exclude_validate_responses`.

    ``500`` does not get into the OpenAPI schema
    and reaches the client as-is:

    .. literalinclude:: /examples/error_handling/server_error_excluded.py
      :caption: views.py
      :language: python
      :linenos:
      :emphasize-lines: 15-16

    All other status codes are still validated.
    The same can be set globally
    and per-endpoint, see :ref:`exclude-validate-responses-levels`.

.. versionadded:: 0.15.0

  :data:`~dmr.settings.Settings.exclude_validate_responses`


.. _customizing-error-messages:

Customizing error messages
--------------------------

All error messages, including pre-defined ones, can be easily customized
on a per-controller basis.

To do so, you would need to change:

1. :attr:`~dmr.controller.Controller.error_model` attribute for
   all controllers that will be using this error message schema
2. :meth:`~dmr.controller.Controller.format_error` method
   to provide custom runtime error formatting

.. literalinclude:: /examples/error_handling/custom_error_messages.py
  :caption: views.py
  :language: python
  :linenos:

This will also change the OpenAPI schema for the affected controller.

See :class:`~dmr.errors.ErrorModel`
for the default error model schema.
And :func:`~dmr.errors.format_error`
for the default error formatting.

See :ref:`content negotiation <error-model-negotiation>`
docs about how to use different error models
for different content types.

But, there are more places that can have their own error schemas:

1. :func:`~dmr.security.csrf.build_csrf_handler`
   and :class:`~dmr.security.csrf.CSRFSemanticSchemaProvider`
   if you are using CSRF controllers
2. :func:`~dmr.routing.build_404_handler` for default ``404`` responses
3. :func:`~dmr.routing.build_500_handler` for default ``500`` responses

Customizing error headers and cookies
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Let's say you want to customize how all errors responses behave
and add a header, for example, ``X-Error-Id`` from your error tracking system.

How this can be done?

.. literalinclude:: /examples/error_handling/custom_error_headers.py
  :caption: views.py
  :language: python
  :linenos:

To attach response headers or cookies to the error model
we use :class:`~dmr.metadata.ResponseSpecMetadata`
inside :data:`typing.Annotated` type.

We also have to redefine :meth:`~dmr.controller.Controller.to_error`
to add missing ``X-Error-Id`` headers for your error responses.

You can do the same for all responses, not just failing ones.
For this, override :meth:`~dmr.controller.Controller.to_response`.

This can also be used to attach ``RateLimit`` headers
and other :doc:`throttling` information.

.. _union-response-metadata:

Headers and cookies of union responses
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A single response can be a union of several models,
and :class:`~dmr.metadata.ResponseSpecMetadata` can be placed
on the union or on any of its members. Where you put it changes
what you promise:

.. literalinclude:: /examples/error_handling/union_response_headers.py
  :caption: views.py
  :language: python
  :linenos:
  :emphasize-lines: 23-28

Here only ``User`` responses carry ``X-User-Id``,
a ``str`` response is returned without it. Since one response
has one set of specs, we document ``X-User-Id`` as
``required=False``: it can be missing, so we don't validate
that it is always there.

Annotate the whole union instead when every response has the header:

.. code-block:: python

  >>> from typing import Annotated

  >>> from dmr import HeaderSpec
  >>> from dmr.metadata import ResponseSpecMetadata

  >>> AlwaysIdentified = Annotated[
  ...     str | int,
  ...     ResponseSpecMetadata(headers={'X-User-Id': HeaderSpec()}),
  ... ]

Now ``X-User-Id`` is required for both ``str`` and ``int`` responses,
and a response without it fails validation.

The same rule applies when several members are annotated:
a header is required only when every member of the union declares it
as required. Specs of all members end up in the documentation either way.

.. warning::

  Do not design new APIs this way.

  One response with one status code should always have the same set of
  required headers and cookies. When it does not, every client has to
  inspect the body first to learn which headers it is allowed to read,
  and the OpenAPI schema cannot express that dependency at all: it only
  says the header is optional.

  We support per-member metadata for legacy code and migrations, where
  a response already behaves like this and the behaviour cannot be changed
  yet. For new endpoints, annotate the whole union, or split the response
  into separate status codes.

.. versionchanged:: 0.16.0

  Metadata of union members used to be ignored completely.


Problem Details
---------------

.. seealso::

  RFC: https://datatracker.ietf.org/doc/html/rfc9457

``django-modern-rest`` supports customizing of all error message
inside the framework, including builtin ones.

:class:`~dmr.problem_details.ProblemDetailsError`
is a great example of how it can be done.

It is a regular subclass of :class:`~dmr.response.APIError`,
which does not have any special handling inside our framework.
This is done on purpose, so we can be sure that users also can
to customize their exceptions any way they need.

We support two main use-cases for Problem Details.

Always raising Problem Details
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To always use :class:`~dmr.problem_details.ProblemDetailsError`
inside your controller you would need to:

1. Define :attr:`~dmr.controller.Controller.error_model` attribute
   as :class:`~dmr.problem_details.ProblemDetailsModel`
2. Raise an exception itself, pass all the required fields
3. Convert other message to the Problem Details format
   using :meth:`~dmr.controller.Controller.format_error` method

.. literalinclude:: /examples/error_handling/problem_details.py
  :caption: views.py
  :language: python
  :linenos:

Conditionally raising Problem Details
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Another way is to :doc:`negotiate <negotiation>` the error response format.
How does it work?

1. When user sends a request with ``Accept`` header
   with ``application/problem+json`` content type,
   we will return Problem Details errors
2. When ``application/json`` or any other content type is sent,
   we return regular :class:`~dmr.errors.ErrorModel` error payloads

To do so, you would need a slightly more difficult setup:

1. Define :attr:`~dmr.controller.Controller.error_model` attribute
   as the result of :meth:`~dmr.problem_details.ProblemDetailsError.error_model`
   method call. It will add :ref:`conditional schema types <conditional-types>`
   to your error responses
2. Define several :class:`~dmr.renderers.Renderer` types,
   including the one which will handle ``application/problem+json``
3. Raise a conditional exception:
   use :meth:`~dmr.problem_details.ProblemDetailsError.conditional_error`
   to only raise Problem Details when the correct accepted type is passed
4. Convert other message to the Problem Details format
   using :meth:`~dmr.controller.Controller.format_error`
   method when the correct accepted type is passed

.. literalinclude:: /examples/error_handling/problem_details_negotiation.py
  :caption: views.py
  :language: python
  :linenos:

.. tip::

  You can still make ``application/problem+json`` the default
  and when ``application/json`` (or any other type) is explicitly requested
  return the :class:`~dmr.errors.ErrorModel` errors.


Handling validation errors from models
--------------------------------------

When creating models with, for example, :class:`pydantic.BaseModel`,
your validation can fail. This error will not be handled by design.

Why? Because catching all specific validation errors for a specific serializer
that can happen in your application will do more harm than good.

This is the default behavior:

.. literalinclude:: /examples/error_handling/pydantic_validation_error.py
  :caption: views.py
  :language: python
  :linenos:

If you want to catch this error in a specific place
and attach a specific behavior, use an error handler at a proper level.

For example, here we would handle it on a controller level:

.. literalinclude:: /examples/error_handling/pydantic_validation_handled.py
  :caption: views.py
  :language: python
  :linenos:

Now, the error is handled: we modified its error text and status code.
Remember not to dump all the error information out to users,
since they might contain sensitive data.

.. seealso::

  See :ref:`handler500` if you want to change the ``500`` error rendering.


.. _error-context:

Changing error context
----------------------

We allow changing error types per-controller and per-settings.
What does it mean? It means that you can customize
how our internal exceptions work.

For example: user wants to use ``407 / PROXY_AUTHENTICATION_REQUIRED``
status for failed auth. Yes, it is possible to do with customizing specific
auth types, but it is a hard way.
It would be much easier to just map the exceptions instead.

.. tabs::

  .. tab:: per-controller

    It is possible to change this context per-controller
    via :attr:`~dmr.controller.Controller.error_context` attribute.

    .. literalinclude:: /examples/error_handling/error_context.py
      :caption: views.py
      :language: python
      :linenos:

  .. tab:: per-settings

    It is also possible to override this exception for all controllers
    via :data:`dmr.settings.Settings.global_error_context`.

    .. code-block:: python
       :caption: settings.py

       >>> from http import HTTPStatus
       >>> from dmr.exceptions import NotAuthenticatedError
       >>> from dmr.settings import Settings

       >>> class CustomAuthError(NotAuthenticatedError):
       ...     status_code = HTTPStatus.PROXY_AUTHENTICATION_REQUIRED

       >>> DMR_SETTINGS = {
       ...     Settings.global_error_context: {
       ...         NotAuthenticatedError: CustomAuthError,
       ...     },
       ... }

What happens is that we actually change both the spec and runtime behaviour
in this case. We start to change the error type when
we try to handle this error. This is the first thing
that we do in the error handling logic. So, all further places
will receive an instance of ``CustomAuthError``,
not just ``NotAuthenticatedError``.

This is why it is important to have ``CustomAuthError``
compatible with the original type. In most cases it must be its subtype
for everything to work properly. ``CustomAuthError`` must also
have a compatible constructor, so all ``NotAuthenticatedError.args``
will be accepted by it.

.. important::

  You can only customize :exc:`~dmr.exceptions.BaseHttpError` subtypes.
  Other exceptions can't be customized via a context.

.. note::

  This settings follows the regular rules of all settings in the project.
  If controller does not define ``error_context`` attribute (it is ``EMPTY``),
  then we use the settings one. If it defined, settings are not used at all.

This setting can't be configured per-endpoint,
because it uses per-controller ``error_model`` setting inside.


API Reference
-------------

See :doc:`API reference </pages/api-reference/errors>`.
