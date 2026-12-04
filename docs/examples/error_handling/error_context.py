from collections.abc import Mapping
from http import HTTPStatus
from typing import Annotated, Any

from django.http import HttpResponse
from typing_extensions import override

from dmr import Body, Controller, HeaderSpec, NewCookie
from dmr.errors import ErrorModel
from dmr.metadata import ResponseSpecMetadata
from dmr.plugins.pydantic import PydanticFastSerializer
from dmr.renderers import Renderer
from dmr.security.jwt import HeaderJWTSyncAuth
from dmr.exceptions import NotAuthenticatedError


class CustomAuthError(NotAuthenticatedError):
    status_code = HTTPStatus.IM_A_TEAPOT


class ApiController(Controller[PydanticFastSerializer]):
    error_context = {
        # Maps all error metadata of `NotAuthenticatedError` to a new type:
        NotAuthenticatedError: CustomAuthError,
    }
    auth = (HeaderJWTSyncAuth(),)

    def get(self) -> str:
        return 'inside'


# run: {"controller": "ApiController", "method": "get", "url": "/api/example/", "assert-error-text": "418", "fail-with-body": false, "curl_args": ["-D", "-"]}  # noqa: ERA001, E501
# openapi: {"controller": "ApiController", "openapi_url": "/docs/openapi.json/"}  # noqa: ERA001
