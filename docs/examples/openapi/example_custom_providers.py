import uuid

import msgspec

from dmr import Controller
from dmr.plugins.msgspec import MsgspecSerializer
from dmr.serializer import ExampleFactory, ExampleProviders


def product_providers(factory: type[ExampleFactory]) -> ExampleProviders:
    return {
        uuid.UUID: lambda: uuid.UUID('12345678-1234-5678-1234-567812345678'),
    }


class ProductSerializer(MsgspecSerializer):
    examples_hook = product_providers


class Product(msgspec.Struct):
    uid: uuid.UUID
    name: str


class ProductController(Controller[ProductSerializer]):
    def post(self) -> Product:
        return Product(
            uid=uuid.UUID('12345678-1234-5678-1234-567812345678'),
            name='example',
        )


# openapi: {"controller": "ProductController", "openapi_url": "/docs/openapi.json/", "openapi_examples_seed": 10}  # noqa: ERA001, E501
