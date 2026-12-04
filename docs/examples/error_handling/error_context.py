from http import HTTPStatus
from typing import ClassVar

from dmr import Controller
from dmr.controller import ErrorContext
from dmr.exceptions import NotAuthenticatedError
from dmr.plugins.pydantic import PydanticFastSerializer
from dmr.security.jwt import HeaderJWTSyncAuth


class CustomAuthError(NotAuthenticatedError):
    status_code = HTTPStatus.PROXY_AUTHENTICATION_REQUIRED


class ApiController(Controller[PydanticFastSerializer]):
    error_context: ClassVar[ErrorContext] = {
        # Maps all metadata and runtime behavior to a new type:
        NotAuthenticatedError: CustomAuthError,
    }
    auth = (HeaderJWTSyncAuth(),)

    def get(self) -> str:
        return 'inside'


# run: {"controller": "ApiController", "method": "get", "url": "/api/example/", "assert-error-text": "407", "fail-with-body": false, "curl_args": ["-D", "-"]}  # noqa: ERA001, E501
# openapi: {"controller": "ApiController", "openapi_url": "/docs/openapi.json/"}  # noqa: ERA001
