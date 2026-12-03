import datetime as dt
from typing import Annotated, Any

import pydantic
from django.conf import LazySettings
from django.urls import path
from inline_snapshot import snapshot

from dmr import Controller
from dmr.openapi import build_schema
from dmr.openapi.mappers.example import generate_example
from dmr.plugins.pydantic import PydanticSerializer
from dmr.routing import Router
from dmr.serializer import ExampleFactory, ExampleProviders
from dmr.settings import Settings
from dmr.types import EMPTY


class _SeveralStrings(pydantic.BaseModel):
    first: str
    second: str
    third: str


class _SeedingController(Controller[PydanticSerializer]):
    def get(self) -> _SeveralStrings:
        raise NotImplementedError


def _build_schemas() -> Any:
    return build_schema(
        Router('api/v1/', [path('seeding/', _SeedingController.as_view())]),
    ).convert(skip_validation=True)['components']['schemas']


def test_examples_of_the_same_type_differ(settings: LazySettings) -> None:
    """Ensure that examples come from one stream, not from one seed."""
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    examples = _build_schemas()['_SeveralStrings']['examples']

    # One generated example, holding a value per model field:
    assert len(examples) == 1
    # All three fields are `str`, they used to get the same value:
    assert len(set(examples[0].values())) == 3


def test_examples_do_not_depend_on_previous_ones(
    settings: LazySettings,
) -> None:
    """Ensure that a schema is reproducible whatever ran before it."""
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}
    first_build = _build_schemas()

    # The factory is shared state, so this moves its random stream:
    for _ in range(3):
        assert generate_example(str, PydanticSerializer)

    assert _build_schemas() == first_build


def test_examples_are_disabled_by_default(settings: LazySettings) -> None:
    """Ensure that we generate nothing when there is no seed."""
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: EMPTY}

    assert 'examples' not in _build_schemas()['_SeveralStrings']


class _SortedMethodsController(Controller[PydanticSerializer]):
    # `dict` keys are a set with a known iteration order,
    # while `frozenset` order depends on `PYTHONHASHSEED`:
    allowed_http_methods = dict.fromkeys(('delete', 'get', 'put')).keys()

    def get(self) -> int:
        raise NotImplementedError

    def put(self) -> int:
        raise NotImplementedError

    def delete(self) -> int:
        raise NotImplementedError


class _ReversedMethodsController(_SortedMethodsController):
    allowed_http_methods = dict.fromkeys(('put', 'get', 'delete')).keys()


def _build_examples(
    controller: type[Controller[PydanticSerializer]],
) -> dict[str, Any]:
    schema = build_schema(
        Router('api/v1/', [path('methods/', controller.as_view())]),
    ).convert()
    operations = schema['paths']['/api/v1/methods/']
    return {
        method: operation['responses']['200']['content']['application/json']
        for method, operation in operations.items()
    }


def test_examples_do_not_depend_on_methods_order(
    *,
    settings: LazySettings,
) -> None:
    """Ensure that endpoints get examples in the same order every time."""
    # Regression test for
    # https://github.com/wemake-services/django-modern-rest/issues/1629
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    assert list(_ReversedMethodsController.api_endpoints) == snapshot([
        'DELETE',
        'GET',
        'PUT',
    ])
    assert _build_examples(_SortedMethodsController) == snapshot({
        'get': {'schema': {'type': 'integer', 'examples': [4895]}},
        'put': {'schema': {'type': 'integer', 'examples': [353]}},
        'delete': {'schema': {'type': 'integer', 'examples': [4185]}},
    })
    assert _build_examples(_ReversedMethodsController) == _build_examples(
        _SortedMethodsController,
    )


class _Event(pydantic.BaseModel):
    created_at: dt.datetime
    day: dt.date
    at: dt.time
    duration: dt.timedelta
    # Hand-written examples are kept, like for any other field.
    # This one is outside of the generated range on purpose:
    deadline: dt.datetime = pydantic.Field(
        examples=[dt.datetime.fromisoformat('2030-01-01T00:00Z')],
    )


class _EventController(Controller[PydanticSerializer]):
    def get(self) -> _Event:
        raise NotImplementedError


def test_date_examples_do_not_depend_on_now(
    settings: LazySettings,
) -> None:
    """Ensure that date and time examples don't change with the clock."""
    # Regression test for
    # https://github.com/wemake-services/django-modern-rest/issues/1632
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    schema = build_schema(
        Router('api/v1/', [path('event/', _EventController.as_view())]),
    ).convert()

    assert schema['components']['schemas']['_Event'] == snapshot({
        'properties': {
            'created_at': {
                'type': 'string',
                'format': 'date-time',
                'title': 'Created At',
            },
            'day': {'type': 'string', 'format': 'date', 'title': 'Day'},
            'at': {'type': 'string', 'format': 'time', 'title': 'At'},
            'duration': {
                'type': 'string',
                'format': 'duration',
                'title': 'Duration',
            },
            'deadline': {
                'type': 'string',
                'format': 'date-time',
                'title': 'Deadline',
                'examples': ['2030-01-01T00:00:00Z'],
            },
        },
        'type': 'object',
        'required': ['created_at', 'day', 'at', 'duration', 'deadline'],
        'title': '_Event',
        'examples': [
            {
                'created_at': '2016-03-12T16:44:15.046152',
                'day': '2019-04-15',
                'at': '22:52:44.444129',
                'duration': 'P6DT10H23M7S',
                'deadline': '2030-01-01T00:00:00Z',
            },
        ],
    })


class _Dates(pydantic.BaseModel):
    after: dt.date = pydantic.Field(
        gt=dt.date.fromisoformat('2020-01-01'),
    )
    since: dt.date = pydantic.Field(
        ge=dt.date.fromisoformat('2020-01-01'),
    )
    before: dt.date = pydantic.Field(
        lt=dt.date.fromisoformat('2020-06-01'),
    )
    until: dt.date = pydantic.Field(
        le=dt.date.fromisoformat('2020-06-01'),
    )
    between: dt.date = pydantic.Field(
        ge=dt.date.fromisoformat('2020-01-01'),
        le=dt.date.fromisoformat('2020-12-31'),
    )
    past_date: pydantic.PastDate
    future_date: pydantic.FutureDate
    past_datetime: pydantic.PastDatetime
    future_datetime: pydantic.FutureDatetime
    aware: pydantic.AwareDatetime
    naive: pydantic.NaiveDatetime


class _DatesController(Controller[PydanticSerializer]):
    def get(self) -> _Dates:
        raise NotImplementedError


def test_pydantic_dates_do_not_depend_on_now(
    settings: LazySettings,
) -> None:
    """Ensure that seeded pydantic date examples don't change with the clock."""
    # Regression test for
    # https://github.com/wemake-services/django-modern-rest/issues/1638
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    schema = build_schema(
        Router('api/v1/', [path('dates/', _DatesController.as_view())]),
    ).convert()
    schemas = schema['components']['schemas']
    example = schemas['_Dates']['examples'][0]

    # ISO date strings sort chronologically, so bounds are checked as strings.
    # Fixed bounds from #1637, a date can never leave them:
    assert '2000-01-01' <= example['past_date'] <= '2025-12-31'
    assert '2000-01-01' <= example['past_datetime'][:10] <= '2025-12-31'
    assert '2000-01-01' <= example['aware'][:10] <= '2025-12-31'
    assert example['aware'].endswith('Z')
    assert '2000-01-01' <= example['naive'][:10] <= '2025-12-31'

    # A missing bound comes from the given one, not from today:
    assert '2020-01-02' <= example['after'] <= '2020-04-10'
    assert '2020-01-01' <= example['since'] <= '2020-04-10'
    assert '2020-02-22' <= example['before'] <= '2020-05-31'
    assert '2020-02-22' <= example['until'] <= '2020-06-01'
    assert '2020-01-01' <= example['between'] <= '2020-12-31'

    # Future types have to be after now, so they still change with time:
    now = dt.datetime.now(dt.UTC)
    assert example['future_date'] > now.date().isoformat()
    assert example['future_datetime'] > now.replace(tzinfo=None).isoformat()


class _BrokenDates(pydantic.BaseModel):
    broken: dt.date = pydantic.Field(
        gt=dt.date.fromisoformat('2020-01-10'),
        lt=dt.date.fromisoformat('2020-01-05'),
    )


class _BrokenDatesController(Controller[PydanticSerializer]):
    def get(self) -> _BrokenDates:
        raise NotImplementedError


def test_contradictory_bounds_write_no_example(
    settings: LazySettings,
) -> None:
    """Ensure that contradictory date bounds fall back to polyfactory."""
    # No fixed bounds can be derived from contradictory ones,
    # so the factory falls back to polyfactory, which cannot
    # generate a value either, and no example is written.
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    schema = build_schema(
        Router('api/v1/', [path('broken/', _BrokenDatesController.as_view())]),
    ).convert()
    schemas = schema['components']['schemas']

    assert 'examples' not in schemas['_BrokenDates']


class _AfterController(Controller[PydanticSerializer]):
    def get(
        self,
    ) -> Annotated[
        dt.date,
        pydantic.Field(gt=dt.date.fromisoformat('2020-01-01')),
    ]:
        raise NotImplementedError


def test_top_level_date_uses_fixed_bounds(
    settings: LazySettings,
) -> None:
    """Ensure that a top-level date example doesn't change with the clock."""
    # Regression test for
    # https://github.com/wemake-services/django-modern-rest/issues/1638
    # polyfactory's `FieldMeta.from_type` drops pydantic `Field` constraints,
    # so the example comes from the fixed-bounds date provider
    # and does not respect the `gt` bound, but it never changes with time.
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    schema = build_schema(
        Router('api/v1/', [path('after/', _AfterController.as_view())]),
    ).convert()
    operation = schema['paths']['/api/v1/after/']['get']
    media_type = operation['responses']['200']['content']['application/json']
    example = media_type['schema']['examples'][0]

    assert '2000-01-01' <= example <= '2025-12-31'


def _hooked_providers(
    factory: type[ExampleFactory],
) -> ExampleProviders:
    return {str: lambda: 'from-hook'}


class _HookSerializer(PydanticSerializer):
    examples_hook = _hooked_providers


class _Hooked(pydantic.BaseModel):
    name: str


class _HookController(Controller[_HookSerializer]):
    def get(self) -> _Hooked:
        raise NotImplementedError


def test_examples_hook_is_used(settings: LazySettings) -> None:
    """Ensure that a serializer's `examples_hook` provides extra providers."""
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    schema = build_schema(
        Router('api/v1/', [path('hooked/', _HookController.as_view())]),
    ).convert()

    assert schema['components']['schemas']['_Hooked']['examples'] == [
        {'name': 'from-hook'},
    ]


def _faker_random_providers(
    factory: type[ExampleFactory],
) -> ExampleProviders:
    return {
        str: factory.__faker__.word,
        int: lambda: factory.__random__.randint(1, 100),
    }


class _FakerRandomSerializer(PydanticSerializer):
    examples_hook = _faker_random_providers


class _FakerRandom(pydantic.BaseModel):
    word: str
    number: int


class _FakerRandomController(Controller[_FakerRandomSerializer]):
    def get(self) -> _FakerRandom:
        raise NotImplementedError


def _build_faker_random_example() -> Any:
    schema = build_schema(
        Router(
            'api/v1/',
            [path('faker-random/', _FakerRandomController.as_view())],
        ),
    ).convert()
    schemas = schema['components']['schemas']
    return schemas['_FakerRandom']['examples'][0]


def test_examples_hook_can_use_faker_and_random(
    settings: LazySettings,
) -> None:
    """Ensure that a hook can use the factory's `__faker__` and `__random__`."""
    settings.DMR_SETTINGS = {Settings.openapi_examples_seed: 5}

    first = _build_faker_random_example()
    second = _build_faker_random_example()

    # Seeded, so both builds generate the same values:
    assert first == second
    assert isinstance(first['word'], str)
    assert first['word']
    assert isinstance(first['number'], int)
    assert 1 <= first['number'] <= 100
