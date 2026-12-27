import logging
from http import HTTPStatus

from django.http import HttpResponse

from dmr import Controller
from dmr.endpoint import Endpoint
from dmr.errors import global_error_handler
from dmr.serializer import BaseSerializer

logger = logging.getLogger(__name__)


def logging_error_handler(
    endpoint: Endpoint,
    controller: Controller[BaseSerializer],
    exc: Exception,
) -> HttpResponse:
    # If this handler cannot handle the error, it will be reraised.
    # Then Django will log it with a traceback, so we don't log it twice.
    response = global_error_handler(endpoint, controller, exc)
    # Same levels as Django uses: `5xx` is an error, `4xx` is a warning.
    if response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
        log = logger.error
    elif response.status_code >= HTTPStatus.BAD_REQUEST:
        log = logger.warning
    else:
        return response
    log(
        '%s: %s',
        response.reason_phrase,
        controller.request.path,
        exc_info=exc,
        extra={
            'request': controller.request,
            'status_code': response.status_code,
        },
    )
    return response
