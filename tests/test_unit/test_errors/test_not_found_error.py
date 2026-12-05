import json
from http import HTTPStatus

from django.http import HttpResponse
from inline_snapshot import snapshot

from dmr import Controller, HeaderSpec, ResponseSpec
from dmr.exceptions import NotFoundError
from dmr.plugins.pydantic import PydanticSerializer
from dmr.test import DMRRequestFactory


def test_not_found_error(
    dmr_rf: DMRRequestFactory,
) -> None:
    """Ensures that `NotFoundError` is replaced in runtime."""

    class _Controller(Controller[PydanticSerializer]):
        responses = (
            ResponseSpec(
                Controller.error_model,
                status_code=HTTPStatus.NOT_FOUND,
                headers={'X-Example': HeaderSpec()},
            ),
        )

        def get(self) -> str:
            raise NotFoundError('custom msg', headers={'X-Example': 'example'})

    request = dmr_rf.get('/whatever/')
    response = _Controller.as_view()(request)

    assert isinstance(response, HttpResponse)
    assert response.status_code == HTTPStatus.NOT_FOUND, response.content
    assert response.headers == {
        'X-Example': 'example',
        'Content-Type': 'application/json',
    }
    assert json.loads(response.content) == snapshot({
        'detail': [{'msg': 'custom msg', 'type': 'not_found'}],
    })
