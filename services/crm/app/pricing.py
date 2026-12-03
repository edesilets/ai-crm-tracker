"""Work out what a service costs under a property's agreement."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .models import Agreement, AgreementPrice


class PricingError(ValueError):
    """The agreement can't price this service (no price, missing depth, ...)."""


@dataclass
class Price:
    unit_price: Decimal
    price: AgreementPrice
    note: str


def _fmt(d: Decimal | None) -> str:
    return "up" if d is None else f"{d.normalize():f}"


def price_service(
    agreement: Agreement, service_id: int, on: date, depth_in: Decimal | None
) -> Price:
    """Price one unit of a service on a date, for a snowfall depth.

    - No charge below the activation depth (the price's own, else the
      agreement's).
    - Tiered prices use the tier where min <= depth < max.
    - Fixed prices ignore depth (except for the activation check).
    """
    price = agreement.price_for(service_id, on)
    if price is None:
        raise PricingError(
            f"Agreement {agreement.id} has no price for service {service_id} on {on}"
        )
    label = f"Agreement {agreement.id}"

    activation = price.activation_depth_in
    if activation is None:
        activation = agreement.activation_depth_in
    if activation is not None and depth_in is None:
        raise PricingError(
            f"Snowfall depth needed: {label} activates at {_fmt(activation)} in"
        )
    if activation is not None and depth_in < activation:
        return Price(
            Decimal("0.00"),
            price,
            f"{label}: {_fmt(depth_in)} in is below the "
            f"{_fmt(activation)} in activation depth (no charge)",
        )

    if not price.tiers:
        return Price(price.rate, price, f"{label}: fixed rate")

    if depth_in is None:
        raise PricingError(f"Snowfall depth needed: {label} prices by snowfall")
    for tier in price.tiers:
        if tier.min_depth_in <= depth_in and (
            tier.max_depth_in is None or depth_in < tier.max_depth_in
        ):
            return Price(
                tier.rate,
                price,
                f"{label}: {_fmt(tier.min_depth_in)}-{_fmt(tier.max_depth_in)} in "
                f"tier at {_fmt(depth_in)} in",
            )
    raise PricingError(f"{label} has no snowfall tier for {_fmt(depth_in)} in")
