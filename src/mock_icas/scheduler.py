from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone

from icas_client.constants import DWELL_MODES
from mock_icas.rules import atr_geojson, footprint_for, next_status
from mock_icas.store import post_webhook, store


def _tick() -> float:
    return float(os.environ.get("MOCK_TICK_SECONDS", "0.8"))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def notify_task(task: dict) -> None:
    hook_id = (task.get("notifications") or {}).get("webhook", {}).get("id")
    if not hook_id:
        return
    hook = store.webhooks.get(hook_id)
    if not hook:
        return
    await post_webhook(
        hook["url"],
        {"resourceID": task["id"], "resourceKey": "tasking", "data": {}},
    )


async def notify_purchase(purchase: dict) -> None:
    hook_id = (purchase.get("notifications") or {}).get("webhook", {}).get("id")
    if not hook_id:
        return
    hook = store.webhooks.get(hook_id)
    if not hook:
        return
    await post_webhook(
        hook["url"],
        {
            "resourceID": purchase["id"],
            "resourceKey": "purchase",
            "data": {"status": purchase["status"], "itemIDs": purchase.get("itemIDs", [])},
        },
    )


async def notify_delivery(delivery: dict) -> None:
    hook_id = (delivery.get("notifications") or {}).get("webhook", {}).get("id")
    if not hook_id:
        return
    hook = store.webhooks.get(hook_id)
    if not hook:
        return
    data: dict
    if delivery["status"] == "FAILED":
        data = {"status": "FAILED"}
    else:
        data = {
            "deliveryTime": delivery.get("updatedAt"),
            "locations": delivery.get("locations", []),
            "files": [
                {
                    "type": "metadata",
                    "name": "metadata.json",
                    "path": "swath-mock-bucket",
                    "subpath": f"tasks/{delivery.get('taskID', delivery['id'])}/",
                }
            ],
            "checksum": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        }
    await post_webhook(
        hook["url"],
        {"resourceID": delivery["id"], "resourceKey": "delivery", "data": data},
    )


def _attach_scene(task: dict) -> None:
    lat = task["pointOfInterest"]["lat"]
    lon = task["pointOfInterest"]["lon"]
    store.scenes[task["id"]] = {
        "id": store.new_id(),
        "taskID": task["id"],
        "footprint": footprint_for(lat, lon, task["imagingMode"]),
        "incidenceAngle": 28.4,
        "lookSide": task.get("lookSide") if task.get("lookSide") != "ANY" else "RIGHT",
        "passDirection": task.get("passDirection")
        if task.get("passDirection") != "ANY"
        else "ASCENDING",
        "acquisitionTime": _now(),
        "synthetic": True,
        "fleetPick": {
            "note": "Commercial ICAS is fleet tasking — you do not choose a satellite. The mock visualizes the scheduler pick.",
            "craft": task.get("_craft"),
        },
    }


def _attach_products(task: dict) -> None:
    types = task.get("productTypes") or ["GRD", "QLK"]
    items = []
    for ptype in types:
        items.append(
            {
                "id": store.new_id(),
                "productType": ptype,
                "href": f"/api/mock-assets/tasks/{task['id']}/{ptype.lower()}",
                "type": "image/png" if ptype in ("QLK", "GRD", "GRD-COG") else "application/json",
            }
        )
    store.products[task["id"]] = items


def _attach_derivatives(task: dict) -> None:
    if "DC-ATR" not in (task.get("derivativeProductTypes") or []):
        return
    lat = task["pointOfInterest"]["lat"]
    lon = task["pointOfInterest"]["lon"]
    store.derivatives[task["id"]] = {
        "data": [
            {
                "id": store.new_id(),
                "productType": "DC-ATR",
                "assets": {
                    "detections": {
                        "href": f"/api/mock-assets/tasks/{task['id']}/dc-atr.json",
                        "type": "application/geo+json",
                    }
                },
                "featureCollection": atr_geojson(lat, lon),
            }
        ]
    }


async def run_task_lifecycle(task_id: str) -> None:
    tick = _tick()
    while True:
        await asyncio.sleep(tick)
        async with store.lock:
            task = store.tasks.get(task_id)
            if not task:
                return
            nxt = next_status(task)
            if nxt is None:
                return
            if nxt == "REJECTED":
                held = store.holds.pop(task_id, 0)
                store.funds += held
            if nxt == "ACTIVE":
                _attach_scene(task)
            if nxt == "FULFILLED":
                _attach_products(task)
            if nxt == "DONE":
                _attach_derivatives(task)
            task["status"] = nxt
            task["updatedAt"] = _now()
            snapshot = dict(task)
        await notify_task(snapshot)
        if snapshot["status"] in ("REJECTED", "FAILED", "CANCELED", "DONE"):
            return


async def run_purchase_lifecycle(purchase_id: str) -> None:
    await asyncio.sleep(_tick())
    async with store.lock:
        purchase = store.purchases.get(purchase_id)
        if not purchase:
            return
        purchase["status"] = "closed"
        purchase["updatedAt"] = _now()
        snapshot = dict(purchase)
    await notify_purchase(snapshot)


async def run_delivery_lifecycle(delivery_id: str) -> None:
    await asyncio.sleep(_tick())
    async with store.lock:
        delivery = store.deliveries.get(delivery_id)
        if not delivery:
            return
        delivery["status"] = "SUCCESS"
        delivery["updatedAt"] = _now()
        snapshot = dict(delivery)
    await notify_delivery(snapshot)
