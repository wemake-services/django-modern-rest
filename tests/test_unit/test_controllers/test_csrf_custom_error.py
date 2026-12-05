from http import HTTPStatus
from typing import final

from django.http import HttpResponse
from django.test import override_settings
from django.urls import reverse
from inline_snapshot import snapshot

from dmr import Controller
from dmr.exceptions import CSRFError
from dmr.plugins.pydantic import PydanticFastSerializer
from dmr.routing import path
from dmr.security.csrf import build_csrf_handler
from dmr.test import DMRClient


@final
class _CustomCSRFError(CSRFError):
    status_code = HTTPStatus.GONE


@final
class _CsrfController(Controller[PydanticFastSerializer]):
    csrf_exempt = False
    error_context = {CSRFError: _CustomCSRFError}

    def post(self) -> str:
        raise NotImplementedError


urlpatterns = [
    path('api/csrf/', _CsrfController.as_view(), name='csrf'),
]

csrf_handler = build_csrf_handler(
    'api/',
    serializer=PydanticFastSerializer,
    # NOTE: this is essential:
    status_code=_CustomCSRFError.status_code,
)


@override_settings(ROOT_URLCONF=__name__, CSRF_FAILURE_VIEW=csrf_handler)
def test_csrf_controller() -> None:
    """Ensure that `csrf_exempt=False` on controller is supported."""
    metadata = _CsrfController.api_endpoints['POST'].metadata
    assert CSRFError.status_code not in metadata.responses
    assert _CustomCSRFError.status_code in metadata.responses

    dmr_client = DMRClient(enforce_csrf_checks=True)

    response = dmr_client.post(reverse('csrf'), data={})

    assert isinstance(response, HttpResponse)
    assert response.status_code == _CustomCSRFError.status_code
    assert response.headers['Content-Type'] == 'application/json'
    assert response.json() == snapshot({'detail': [{'msg': 'CSRF Failed.'}]})
