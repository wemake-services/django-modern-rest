# This file can only be imported when `[openapi]` extra is installed.
# It is not used in the if we don't check for its requirements.

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final, final

import pydantic
from polyfactory.factories.pydantic_factory import ModelFactory
from typing_extensions import override

from dmr.types import is_safe_subclass

if TYPE_CHECKING:
    from polyfactory.factories.base import BuildContext
    from polyfactory.field_meta import Constraints, FieldMeta

    from dmr.serializer import ExampleFactory, ExampleProviders

# How far a missing bound of a constrained date is derived from
# the given one. polyfactory uses today ± 100 days instead,
# which makes seeded examples change with the clock.
_CONSTRAINED_DATE_RANGE: Final = dt.timedelta(days=100)


def get_example_providers(
    factory: type[ExampleFactory],
) -> ExampleProviders:
    """
    Providers for pydantic date types, generating values in fixed bounds.

    ``factory.random_datetime`` must return datetimes in fixed bounds,
    like the one used for plain ``datetime`` examples.
    All values below stay in the past, so they stay valid examples.

    ``FutureDate`` and ``FutureDatetime`` are intentionally left out:
    they have to be after now, so they cannot use fixed bounds.
    Their examples still change with time, see ``openapi_examples_seed`` docs.
    """
    return {
        pydantic.PastDate: lambda: factory.random_datetime().date(),
        pydantic.PastDatetime: factory.random_datetime,
        pydantic.AwareDatetime: lambda: factory.random_datetime().replace(
            tzinfo=dt.UTC,
        ),
        pydantic.NaiveDatetime: factory.random_datetime,
    }


def _as_date(
    bound: int | float | Decimal | dt.date | None,
) -> dt.date | None:
    """Return the bound if it is a date, else ``None``."""
    return bound if isinstance(bound, dt.date) else None


def _lower_date_bound(
    constraints: Constraints,
) -> tuple[dt.date | None, dt.date | None]:
    """Return the lower bound and its anchor, ``None`` when missing."""
    lower = _as_date(
        # `Constraints.get` is partially unknown in strict mode,
        # because its overloads include `Pattern[Unknown]`:
        constraints.get('ge'),  # pyright: ignore[reportUnknownMemberType]
    )
    if lower is not None:
        return lower, lower
    gt = _as_date(
        constraints.get('gt'),  # pyright: ignore[reportUnknownMemberType]
    )
    if gt is None:
        return None, None
    return gt + dt.timedelta(days=1), gt


def _upper_date_bound(
    constraints: Constraints,
) -> tuple[dt.date | None, dt.date | None]:
    """Return the upper bound and its anchor, ``None`` when missing."""
    upper = _as_date(
        constraints.get('le'),  # pyright: ignore[reportUnknownMemberType]
    )
    if upper is not None:
        return upper, upper
    lt = _as_date(
        constraints.get('lt'),  # pyright: ignore[reportUnknownMemberType]
    )
    if lt is None:
        return None, None
    return lt - dt.timedelta(days=1), lt


def _fixed_date_bounds(
    constraints: Constraints,
) -> tuple[dt.date, dt.date] | None:
    """
    Derive fixed bounds for a constrained date from its given bound.

    Returns ``None`` when no bound can be derived,
    then the caller falls back to polyfactory's behavior.
    """
    lower, lower_anchor = _lower_date_bound(constraints)
    upper, upper_anchor = _upper_date_bound(constraints)
    if lower is None and upper_anchor is not None:
        lower = upper_anchor - _CONSTRAINED_DATE_RANGE
    elif upper is None and lower_anchor is not None:
        upper = lower_anchor + _CONSTRAINED_DATE_RANGE
    if lower is None or upper is None or lower > upper:
        return None
    return lower, upper


@final
class _PydanticExampleFactory(ModelFactory[Any]):
    """
    Base factory for pydantic models with fixed bounds for constrained dates.

    Method overrides do not propagate to nested factories,
    so the constrained-date override has to live on the factory
    that actually builds pydantic models, not on ``_ExampleFactory``.
    This class is registered as a base factory when this module
    is imported, and polyfactory prefers the most recently
    registered base factory for pydantic models.

    It is not used directly, but it is registered as a based factory.

    .. versionadded:: 0.18.0
    """

    __is_base_factory__ = True

    @override
    @classmethod
    def get_constrained_field_value(
        cls,
        annotation: Any,
        field_meta: FieldMeta,
        field_build_parameters: Any | None = None,
        build_context: BuildContext | None = None,
    ) -> Any:
        """
        Generate constrained dates without using today.

        polyfactory derives a missing bound from the current date,
        so a seeded example would change with the clock.
        We derive it from the given bound instead.
        """
        if (
            is_safe_subclass(annotation, dt.date)
            and not is_safe_subclass(annotation, dt.datetime)
            and field_meta.constraints is not None
        ):
            bounds = _fixed_date_bounds(field_meta.constraints)
            if bounds is not None:
                return cls.__faker__.date_between(
                    start_date=bounds[0],
                    end_date=bounds[1],
                )
        return super().get_constrained_field_value(
            annotation=annotation,
            field_meta=field_meta,
            field_build_parameters=field_build_parameters,
            build_context=build_context,
        )
