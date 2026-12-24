from __future__ import annotations

from icas_client.constants import (
    ATR_SURCHARGE_CENTS,
    MODE_PRICE_CENTS,
    SLA_MULTIPLIER,
)


def price_cents(
    imaging_mode: str,
    sla: str = "SLA_8H",
    exclusivity: str = "PUBLIC",
    derivative_product_types: list[str] | None = None,
) -> int:
    base = MODE_PRICE_CENTS.get(imaging_mode)
    if base is None:
        raise KeyError(imaging_mode)
    if exclusivity == "PRIVATE":
        base = int(base * 1.35)
    base = int(base * SLA_MULTIPLIER.get(sla, 1.0))
    if derivative_product_types and "DC-ATR" in derivative_product_types:
        base += ATR_SURCHARGE_CENTS
    return base
