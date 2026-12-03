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

.. autoexception:: dmr.exceptions.DataParsingError
  :members:
  :show-inheritance:

HTTP Errors
~~~~~~~~~~~

.. autoexception:: dmr.exceptions.BaseHttpError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.RequestSerializationError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.RequestSerializationError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.ResponseSchemaError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.BaseValidationError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.RequestValidationError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.ResponseValidationError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.NotAcceptableError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.NotAuthenticatedError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.InternalServerError
  :members:
  :show-inheritance:

.. autoexception:: dmr.exceptions.TooManyRequestsError
  :members:
  :show-inheritance:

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

Problem Details API
~~~~~~~~~~~~~~~~~~~

.. autoclass:: dmr.problem_details.ProblemDetailsError
  :members:
  :show-inheritance:

.. autoclass:: dmr.problem_details.ProblemDetailsModel
  :members:
