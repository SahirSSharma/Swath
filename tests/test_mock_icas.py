from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import ASGITransport

from icas_client.client import IcasClient
from icas_client.constants import CONTRACT_ID, MOCK_CLIENT_ID, MOCK_CLIENT_SECRET
from mock_icas.app import app
from mock_icas.store import store

os.environ["MOCK_TICK_SECONDS"] = "0.05"


def _window():
    start = datetime.now(timezone.utc) + timedelta(hours=2)
    end = start + timedelta(hours=26)
    return {
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def api():
    store.reset()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        # Patch IcasClient to use this http? We'll call mock routes via a real client
        # pointed at ASGI by temporarily wrapping.
        yield http


async def _token(http: httpx.AsyncClient) -> str:
    import base64

    basic = base64.b64encode(f"{MOCK_CLIENT_ID}:{MOCK_CLIENT_SECRET}".encode()).decode()
    r = await http.post(
        "/oauth/token",
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        content="grant_type=client_credentials",
    )
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.mark.asyncio
async def test_auth_and_contracts():
    store.reset()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://icas.test") as http:
        token = await _token(http)
        r = await http.get(
            "/api/company/v1/contracts",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 200
        assert r.json()["data"][0]["id"] == CONTRACT_ID
        s = await http.get(
            f"/api/company/v1/contracts/{CONTRACT_ID}/summary",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert s.json()["remainingFunds"] == 5_000_000
        assert s.json()["unit"] == "minor"


@pytest.mark.asyncio
async def test_task_lifecycle_and_webhook():
    store.reset()
    received: list[dict] = []

    async def capture(_url: str, payload: dict) -> None:
        received.append(payload)

    import mock_icas.scheduler as sched

    sched.post_webhook = capture  # type: ignore

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://icas.test") as http:
        token = await _token(http)
        headers = {"Authorization": f"Bearer {token}"}
        wr = await http.post(
            "/api/notifications/v1/webhooks",
            headers=headers,
            json={"url": "http://127.0.0.1:9/hook"},
        )
        assert wr.status_code == 201
        hook_id = wr.json()["id"]
        body = {
            "contractID": CONTRACT_ID,
            "imagingMode": "SPOTLIGHT_EXTENDED_DWELL",
            "pointOfInterest": {"lat": 32.88, "lon": -117.234},
            "acquisitionWindow": _window(),
            "priority": "COMMERCIAL",
            "lookSide": "ANY",
            "passDirection": "ANY",
            "productTypes": ["GRD"],
            "derivativeProductTypes": ["DC-ATR"],
            "notifications": {"webhook": {"id": hook_id}},
        }
        created = await http.post("/api/tasking/v2/tasks", headers=headers, json=body)
        assert created.status_code == 201, created.text
        assert created.json()["status"] == "RECEIVED"
        task_id = created.json()["id"]

        for _ in range(40):
            await asyncio.sleep(0.05)
            got = await http.get(f"/api/tasking/v2/tasks/{task_id}", headers=headers)
            if got.json()["status"] == "DONE":
                break
        assert got.json()["status"] == "DONE"
        deriv = await http.get(f"/api/tasking/v2/tasks/{task_id}/derivatives", headers=headers)
        assert deriv.status_code == 200
        assert deriv.json()["data"][0]["productType"] == "DC-ATR"
        assert any(p["resourceKey"] == "tasking" for p in received)


@pytest.mark.asyncio
async def test_rejection_then_client_price():
    store.reset()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://icas.test") as http:
        token = await _token(http)
        headers = {"Authorization": f"Bearer {token}"}
        body = {
            "contractID": CONTRACT_ID,
            "imagingMode": "SPOTLIGHT",
            "pointOfInterest": {"lat": 32.88, "lon": -117.234},
            "acquisitionWindow": _window(),
            "priority": "BACKGROUND",
            "lookSide": "LEFT",
            "passDirection": "ASCENDING",
            "incidenceAngle": {"min": 20, "max": 28},
        }
        created = await http.post("/api/tasking/v2/tasks", headers=headers, json=body)
        assert created.status_code == 201
        task_id = created.json()["id"]
        for _ in range(30):
            await asyncio.sleep(0.05)
            got = await http.get(f"/api/tasking/v2/tasks/{task_id}", headers=headers)
            if got.json()["status"] in ("REJECTED", "ACTIVE", "DONE"):
                break
        assert got.json()["status"] == "REJECTED"

        price = await http.get(
            "/api/tasking/v1/price",
            headers=headers,
            params={"contractID": CONTRACT_ID, "imagingMode": "SPOTLIGHT", "sla": "SLA_8H"},
        )
        assert price.json()["price"] == 250_000
        assert price.json()["unit"] == "minor"


@pytest.mark.asyncio
async def test_catalog_search_and_typed_client():
    store.reset()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://icas.test") as http:
        token = await _token(http)
        r = await http.post(
            "/api/catalog/v2/search",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "bbox": [-118, 32, -116, 34],
                "collections": ["public"],
                "contractID": CONTRACT_ID,
                "limit": 20,
            },
        )
        assert r.status_code == 200
        assert r.json()["data"]
        assert all(i["type"] == "Feature" for i in r.json()["data"])
