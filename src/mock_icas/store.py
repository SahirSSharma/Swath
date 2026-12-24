from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from icas_client.constants import CONTRACT_ID, STARTING_FUNDS_CENTS
from mock_icas.catalog import seed_catalog


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.tokens: dict[str, float] = {}
        self.funds = STARTING_FUNDS_CENTS
        self.holds: dict[str, int] = {}
        self.tasks: dict[str, dict] = {}
        self.scenes: dict[str, dict] = {}
        self.products: dict[str, list[dict]] = {}
        self.derivatives: dict[str, dict] = {}
        self.catalog = seed_catalog()
        self.purchases: dict[str, dict] = {}
        self.deliveries: dict[str, dict] = {}
        self.webhooks: dict[str, dict] = {}
        self.contract = {
            "id": CONTRACT_ID,
            "name": "Swath mock commercial",
            "status": "active",
            "hasPricingPlan": True,
            "start": "2026-01-01T00:00:00Z",
            "end": "2027-12-31T23:59:59Z",
            "deliveryLocations": [
                {
                    "id": "0000000e-e000-400c-800f-012345678901",
                    "method": "s3",
                    "path": "swath-mock-bucket",
                }
            ],
            "derivativesEnabled": True,
        }

    def new_id(self) -> str:
        return str(uuid.uuid4())

    def reset(self) -> None:
        self.__init__()


store = Store()


async def post_webhook(url: str, payload: dict[str, Any]) -> None:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(url, json=payload)
    except Exception:
        pass
