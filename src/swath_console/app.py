from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from icas_client.client import IcasClient
from icas_client.constants import CONTRACT_ID
from icas_client.errors import IcasError

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parents[1] / ".env")
load_dotenv()

app = FastAPI(title="Swath console")
STATIC = ROOT / "static"

subscribers: list[asyncio.Queue] = []
webhook_id: str | None = None
client: IcasClient | None = None


def icas() -> IcasClient:
    global client
    if client is None:
        client = IcasClient.from_env()
    return client


def contract_id() -> str:
    return os.environ.get("ICAS_CONTRACT_ID", CONTRACT_ID)


async def broadcast(event: dict[str, Any]) -> None:
    dead: list[asyncio.Queue] = []
    for q in subscribers:
        try:
            q.put_nowait(event)
        except Exception:
            dead.append(q)
    for q in dead:
        if q in subscribers:
            subscribers.remove(q)


@app.on_event("startup")
def startup() -> None:
    global webhook_id
    public = os.environ.get("CONSOLE_PUBLIC_URL", "http://127.0.0.1:8787").rstrip("/")
    try:
        hook = icas().register_webhook(f"{public}/internal/webhooks/icas")
        webhook_id = hook["id"]
    except Exception:
        webhook_id = None


@app.post("/internal/webhooks/icas")
async def receive_webhook(request: Request):
    payload = await request.json()
    key = payload.get("resourceKey")
    rid = payload.get("resourceID")
    extra: dict[str, Any] = {}
    api = icas()
    try:
        if key == "tasking":
            extra["task"] = api.get_task(rid)
            try:
                extra["scene"] = api.get_task_scene(rid)
            except IcasError:
                extra["scene"] = None
            if extra["task"].get("status") in ("FULFILLED", "DONE"):
                try:
                    extra["products"] = api.list_task_products(rid)
                except IcasError:
                    extra["products"] = None
            if extra["task"].get("status") == "DONE":
                try:
                    extra["derivatives"] = api.list_task_derivatives(rid)
                except IcasError:
                    extra["derivatives"] = None
        elif key == "purchase":
            extra["purchase"] = api.get_purchase(rid)
        elif key == "delivery":
            extra["delivery"] = api.get_delivery(rid)
    except IcasError as exc:
        extra["followUpError"] = {"status": exc.status, "payload": exc.payload}
    event = {"type": "icas-webhook", "payload": payload, **extra}
    await broadcast(event)
    return JSONResponse({"ok": True}, status_code=200)


@app.get("/console/events")
async def events():
    queue: asyncio.Queue = asyncio.Queue()
    subscribers.append(queue)

    async def gen():
        try:
            yield f"data: {json.dumps({'type': 'hello', 'webhookId': webhook_id})}\n\n"
            while True:
                item = await queue.get()
                yield f"data: {json.dumps(item, default=str)}\n\n"
        finally:
            if queue in subscribers:
                subscribers.remove(queue)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/console/bootstrap")
def bootstrap():
    api = icas()
    contracts = api.list_contracts()
    cid = contract_id()
    try:
        summary = api.get_summary(cid)
    except IcasError as exc:
        summary = {"error": exc.payload}
    return {
        "contractId": cid,
        "webhookId": webhook_id,
        "contracts": contracts,
        "summary": summary,
        "mock": "8080" in os.environ.get("ICAS_API_URL", ""),
    }


@app.get("/console/price")
def price(
    imagingMode: str,
    sla: str = "SLA_8H",
    exclusivity: str = "PUBLIC",
    derivativeProductTypes: str = "",
):
    params = {
        "contractID": contract_id(),
        "imagingMode": imagingMode,
        "sla": sla,
        "exclusivity": exclusivity,
    }
    if derivativeProductTypes:
        params["derivativeProductTypes"] = derivativeProductTypes
    return icas().get_task_price(**params)


@app.post("/console/feasibility")
def feasibility(body: dict):
    body = {**body, "contractID": body.get("contractID") or contract_id()}
    return icas().feasibility(body)


@app.post("/console/tasks")
def create_task(body: dict):
    payload = {
        **body,
        "contractID": body.get("contractID") or contract_id(),
        "notifications": {"webhook": {"id": webhook_id}},
    }
    try:
        task = icas().create_task(payload)
    except IcasError as exc:
        return JSONResponse(status_code=exc.status, content=exc.payload)
    return JSONResponse(status_code=201, content=task)


@app.post("/console/tasks/{task_id}/cancel")
def cancel(task_id: str):
    try:
        return icas().cancel_task(task_id)
    except IcasError as exc:
        return JSONResponse(status_code=exc.status, content=exc.payload)


@app.post("/console/tasks/{task_id}/retry-looser")
def retry_looser(task_id: str):
    api = icas()
    task = api.get_task(task_id)
    body = {
        "contractID": task["contractID"],
        "imagingMode": task["imagingMode"],
        "pointOfInterest": task["pointOfInterest"],
        "acquisitionWindow": task["acquisitionWindow"],
        "priority": "COMMERCIAL",
        "lookSide": "ANY",
        "passDirection": "ANY",
        "incidenceAngle": {"min": "FULL_RANGE", "max": "FULL_RANGE"},
        "sla": task.get("sla", "SLA_8H"),
        "exclusivity": task.get("exclusivity", "PUBLIC"),
        "productTypes": task.get("productTypes"),
        "derivativeProductTypes": task.get("derivativeProductTypes"),
        "reference": (task.get("reference") or "retry") + "/looser",
        "notifications": {"webhook": {"id": webhook_id}},
    }
    try:
        created = api.create_task(body)
    except IcasError as exc:
        return JSONResponse(status_code=exc.status, content=exc.payload)
    return JSONResponse(status_code=201, content=created)


@app.get("/console/tasks")
def list_tasks():
    return icas().list_tasks(limit=50)


@app.get("/console/summary")
def summary():
    return icas().get_summary(contract_id())


@app.post("/console/catalog/search")
def catalog_search(body: dict):
    body.setdefault("contractID", contract_id())
    body.setdefault("collections", ["public"])
    return icas().search_catalog(body)


@app.exception_handler(IcasError)
def icas_error(_request: Request, exc: IcasError):
    return JSONResponse(status_code=exc.status, content=exc.payload)


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
