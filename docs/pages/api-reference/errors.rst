Error handling
==============

Exceptions
----------

Regular errors
~~~~~~~~~~~~~~

.. autoexception:: dmr.exceptions.UnsolvableAnnotationsError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.EndpointMetadataError
  :members:
  :show-inheritance:

HTTP Errors
~~~~~~~~~~~

.. autoexception:: dmr.exceptions.BaseHttpError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.BaseDetailedHttpError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.NotAuthenticatedError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.CSRFError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.NotFoundError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.NotAcceptableError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.TooManyRequestsError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.InternalServerError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.BaseValidationError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.RequestError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.ResponseError
  :members:
  :show-inheritance:

Helpers
~~~~~~~

.. autofunction:: dmr.errors.global_error_handler

.. autofunction:: dmr.errors.wrap_handler

.. autoclass:: dmr.errors.ErrorType
  :members:

.. autoclass:: dmr.errors.ErrorModel
  :members:
  :show-inheritance:

.. autoclass:: dmr.errors.ErrorDetail
  :members:
  :show-inheritance:

.. autofunction:: dmr.errors.format_error

.. autofunction:: dmr.errors.maybe_replace_error_from_context

.. autofunction:: dmr.errors.global_resolve_error

Problem Details API
~~~~~~~~~~~~~~~~~~~

.. autoclass:: dmr.problem_details.ProblemDetailsError
  :members:
  :show-inheritance:

.. autoclass:: dmr.problem_details.ProblemDetailsModel
  :members:
