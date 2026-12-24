"""Shared constants for the Swath mock ICAS and client."""

from __future__ import annotations

import os
import secrets

CONTRACT_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
S3_CONFIG_ID = "0000000e-e000-400c-800f-012345678901"
MOCK_CLIENT_ID = "swath-demo"
MOCK_CLIENT_SECRET = os.environ.get("SWATH_DEMO_SECRET") or secrets.token_hex(24)

IMAGING_MODES = (
    "STRIPMAP",
    "SCAN",
    "SCAN_WIDE",
    "SPOTLIGHT",
    "SPOTLIGHT_EXTENDED_AREA",
    "SPOTLIGHT_FINE",
    "SPOTLIGHT_EXTENDED_DWELL",
    "SPOTLIGHT_EXTENDED_DWELL_FINE",
    "SPOTLIGHT_EXTENDED_DWELL_PRECISE",
)

DWELL_MODES = (
    "SPOTLIGHT_EXTENDED_DWELL",
    "SPOTLIGHT_EXTENDED_DWELL_FINE",
    "SPOTLIGHT_EXTENDED_DWELL_PRECISE",
)

ATR_MODES = (
    "SPOTLIGHT",
    "SPOTLIGHT_FINE",
    *DWELL_MODES,
)

TASK_STATUSES = (
    "RECEIVED",
    "ACTIVE",
    "FULFILLED",
    "DONE",
    "REJECTED",
    "FAILED",
    "CANCELED",
)

TERMINAL = frozenset({"REJECTED", "FAILED", "CANCELED", "DONE"})

TOKEN_SCOPE = (
    "catalog.read deliveries.read orders.read activities.read "
    "contracts.read bundles.read"
)

# Minor units (cents), USD. Synthetic mock prices — not ICEYE list prices.
MODE_PRICE_CENTS = {
    "STRIPMAP": 180_000,
    "SCAN": 120_000,
    "SCAN_WIDE": 90_000,
    "SPOTLIGHT": 250_000,
    "SPOTLIGHT_EXTENDED_AREA": 320_000,
    "SPOTLIGHT_FINE": 400_000,
    "SPOTLIGHT_EXTENDED_DWELL": 550_000,
    "SPOTLIGHT_EXTENDED_DWELL_FINE": 650_000,
    "SPOTLIGHT_EXTENDED_DWELL_PRECISE": 800_000,
}

SLA_MULTIPLIER = {"SLA_8H": 1.0, "SLA_3H": 1.5, "SLA_1H": 2.5}
ATR_SURCHARGE_CENTS = 150_000
STARTING_FUNDS_CENTS = 5_000_000

PAGE_CAPS = {
    "catalog": 200,
    "delivery": 100,
    "default": 50,
}
