import logging
from http import HTTPStatus

from django.http import HttpResponse
from typing_extensions import override

from dmr import Controller, ResponseSpec
from dmr.endpoint import Endpoint
from dmr.plugins.pydantic import PydanticFastSerializer

# A regular module logger, you configure it via Django's `LOGGING` setting:
logger = logging.getLogger(__name__)


class ReportController(Controller[PydanticFastSerializer]):
    responses = (ResponseSpec(str, status_code=HTTPStatus.SERVICE_UNAVAILABLE),)

    def get(self) -> str:
        # Simulate some real work that can fail:
        raise ConnectionError('reports database is not reachable')

    @override
    def handle_error(
        self,
        endpoint: Endpoint,
        controller: Controller[PydanticFastSerializer],
        exc: Exception,
    ) -> HttpResponse:
        if isinstance(exc, ConnectionError):
            # We turn this error into a response, so Django will not see it.
            # Log it here to keep the original error and its traceback:
            logger.error(
                'Reports are not available: %s',
                self.request.path,
                exc_info=exc,
                extra={'request': self.request},
            )
            return self.to_error(
                'Reports are not available now',
                status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            )
        # Reraise everything else, let someone else handle it:
        return super().handle_error(endpoint, controller, exc)
