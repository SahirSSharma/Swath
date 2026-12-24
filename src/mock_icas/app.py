from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from icas_client.constants import (
    CONTRACT_ID,
    MOCK_CLIENT_ID,
    MOCK_CLIENT_SECRET,
    PAGE_CAPS,
    S3_CONFIG_ID,
    TOKEN_SCOPE,
)
from icas_client.pagination import page
from icas_client.pricing import price_cents
from mock_icas.catalog import bbox_intersects
from mock_icas.rules import validate_create
from mock_icas.scheduler import (
    run_delivery_lifecycle,
    run_purchase_lifecycle,
    run_task_lifecycle,
)
from mock_icas.store import store

app = FastAPI(title="Swath mock ICAS", version="0.1.0")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _problem(status: int, payload: dict) -> JSONResponse:
    return JSONResponse(status_code=status, content=payload, media_type="application/problem+json")


def _auth(request: Request) -> JSONResponse | None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return _problem(401, {"title": "Unauthorized", "code": "ERR_UNAUTHORIZED", "details": "missing bearer token"})
    token = header.split(" ", 1)[1]
    expiry = store.tokens.get(token)
    if not expiry or expiry < time.time():
        return _problem(401, {"title": "Unauthorized", "code": "ERR_UNAUTHORIZED", "details": "token expired"})
    return None


@app.post("/oauth/token")
async def token(request: Request):
    from urllib.parse import parse_qs

    parsed = parse_qs((await request.body()).decode() or "")
    grant = (parsed.get("grant_type") or [None])[0]
    if grant != "client_credentials":
        return JSONResponse(status_code=400, content={"error": "unsupported_grant_type"})
    auth = request.headers.get("Authorization", "")
    import base64

    if not auth.startswith("Basic "):
        return JSONResponse(status_code=401, content={"error": "invalid_client"})
    try:
        raw = base64.b64decode(auth.split(" ", 1)[1]).decode()
        cid, secret = raw.split(":", 1)
    except Exception:
        return JSONResponse(status_code=401, content={"error": "invalid_client"})
    if cid != MOCK_CLIENT_ID or secret != MOCK_CLIENT_SECRET:
        return JSONResponse(status_code=401, content={"error": "invalid_client"})
    value = f"swath.{store.new_id()}"
    store.tokens[value] = time.time() + 3600
    return {
        "token_type": "Bearer",
        "expires_in": 3600,
        "access_token": value,
        "scope": TOKEN_SCOPE,
    }


@app.middleware("http")
async def require_auth(request: Request, call_next):
    path = request.url.path
    if path in ("/oauth/token", "/health") or path.startswith("/api/mock-assets/"):
        return await call_next(request)
    if path.startswith("/api/"):
        denied = _auth(request)
        if denied:
            return denied
    return await call_next(request)


@app.get("/health")
def health():
    return {"ok": True, "mock": True, "product": "swath"}


@app.get("/api/company/v1/contracts")
def list_contracts(limit: int = 10, cursor: str | None = None):
    return page([store.contract], limit, cursor, PAGE_CAPS["default"])


@app.get("/api/company/v1/contracts/{contract_id}")
def get_contract(contract_id: str):
    if contract_id != store.contract["id"]:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "contract"})
    return store.contract


@app.get("/api/company/v1/contracts/{contract_id}/summary")
def get_summary(contract_id: str):
    if contract_id != store.contract["id"]:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "contract"})
    if not store.contract["hasPricingPlan"]:
        return _problem(400, {"code": "ERR_NO_PRICING_PLAN", "message": "contract has no pricing plan"})
    return {
        "contractID": contract_id,
        "remainingFunds": store.funds,
        "currency": "USD",
        "unit": "minor",
        "note": "Path inferred from getSummary operation name in public docs.",
    }


@app.get("/api/tasking/v1/price")
def get_price(
    contractID: str,
    imagingMode: str,
    sla: str = "SLA_8H",
    exclusivity: str = "PUBLIC",
    derivativeProductTypes: str | None = None,
):
    if contractID != CONTRACT_ID:
        return _problem(422, {"code": "ERR_INVALID_CONTRACT", "message": "invalid contract"})
    try:
        derivs = [p for p in (derivativeProductTypes or "").split(",") if p]
        cents = price_cents(imagingMode, sla, exclusivity, derivs or None)
    except KeyError:
        return _problem(400, {"code": "ERR_INVALID_MODE", "message": "unknown imagingMode"})
    return {"price": cents, "currency": "USD", "unit": "minor"}


@app.post("/api/tasking/v2/feasibility")
async def feasibility(body: list[dict] | dict):
    items = body if isinstance(body, list) else [body]
    results = []
    for item in items:
        err = validate_create(item)
        if err:
            results.append({"feasible": False, "error": err})
            continue
        from mock_icas.rules import should_reject

        probe = {
            "lookSide": item.get("lookSide", "ANY"),
            "passDirection": item.get("passDirection", "ANY"),
            "priority": item.get("priority", "COMMERCIAL"),
            "incidenceAngle": item.get("incidenceAngle"),
        }
        rejected = should_reject(probe)
        results.append(
            {
                "feasible": not rejected,
                "acquisitionProbability": 0.42 if rejected else 0.93,
                "note": "Mock feasibility. Live ICAS scheduler answers in ≤20 minutes.",
            }
        )
    return {"data": results}


@app.post("/api/tasking/v2/tasks", status_code=201)
async def create_task(body: dict):
    err = validate_create(body)
    if err:
        status = 403 if err.get("code") in {
            "ERR_DERIVATIVES_NOT_ENABLED",
            "ERR_LEGACY_DC_DERIVATIVE_TYPES_UNSUPPORTED",
        } else 422 if err.get("code") == "ERR_INVALID_CONTRACT" else 400
        if "message" in err and "code" in err and "title" not in err:
            return JSONResponse(status_code=status, content=err)
        return _problem(status, err)
    sla = body.get("sla", "SLA_8H")
    exclusivity = body.get("exclusivity", "PUBLIC")
    derivatives = body.get("derivativeProductTypes") or []
    try:
        cost = price_cents(body["imagingMode"], sla, exclusivity, derivatives)
    except KeyError:
        return _problem(400, {"code": "ERR_INVALID_MODE", "message": "unknown imagingMode"})
    if cost > store.funds:
        return JSONResponse(
            status_code=400,
            content={"code": "ERR_INSUFFICIENT_FUNDS", "message": "could not create task: insufficient funds"},
        )
    task_id = store.new_id()
    craft = f"X-{str(abs(hash(task_id)) % 76 + 1).zfill(2)}"
    task = {
        "id": task_id,
        "pointOfInterest": body["pointOfInterest"],
        "acquisitionWindow": body["acquisitionWindow"],
        "createdAt": _now(),
        "updatedAt": _now(),
        "imagingMode": body["imagingMode"],
        "contractID": body["contractID"],
        "reference": body.get("reference"),
        "status": "RECEIVED",
        "exclusivity": exclusivity,
        "priority": body.get("priority", "COMMERCIAL"),
        "sla": sla,
        "eula": body.get("eula", "STANDARD"),
        "productsAvailableInSeconds": {"SLA_8H": 28800, "SLA_3H": 10800, "SLA_1H": 3600}[sla],
        "productTypes": body.get("productTypes") or ["GRD", "QLK"],
        "derivativeProductTypes": derivatives,
        "incidenceAngle": body.get("incidenceAngle") or {"min": 20, "max": 40},
        "lookSide": body.get("lookSide", "ANY"),
        "passDirection": body.get("passDirection", "ANY"),
        "notifications": body.get("notifications"),
        "deliveries": body.get("deliveries"),
        "_craft": craft,
        "imageReference": None,
    }
    store.funds -= cost
    store.holds[task_id] = cost
    store.tasks[task_id] = task
    import asyncio

    asyncio.create_task(run_task_lifecycle(task_id))
    public = {k: v for k, v in task.items() if not k.startswith("_")}
    public["fleetVisualization"] = {"craft": craft, "synthetic": True}
    return JSONResponse(status_code=201, content=public)


@app.get("/api/tasking/v2/tasks")
def list_tasks(limit: int = 10, cursor: str | None = None):
    items = sorted(store.tasks.values(), key=lambda t: t["createdAt"], reverse=True)
    public = [{k: v for k, v in t.items() if not k.startswith("_")} for t in items]
    return page(public, limit, cursor, PAGE_CAPS["default"])


@app.get("/api/tasking/v2/tasks/{task_id}")
def get_task(task_id: str):
    task = store.tasks.get(task_id)
    if not task:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "task"})
    public = {k: v for k, v in task.items() if not k.startswith("_")}
    public["fleetVisualization"] = {"craft": task.get("_craft"), "synthetic": True}
    return public


@app.patch("/api/tasking/v2/tasks/{task_id}")
def cancel_task(task_id: str, body: dict):
    task = store.tasks.get(task_id)
    if not task:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "task"})
    if body.get("status") != "CANCELED":
        return _problem(400, {"code": "ERR_INVALID_STATUS", "message": "only CANCELED is allowed"})
    if task["status"] not in ("RECEIVED", "ACTIVE"):
        return _problem(409, {"code": "ERR_CANNOT_CANCEL", "message": "task is not RECEIVED or ACTIVE"})
    task["status"] = "CANCELED"
    task["updatedAt"] = _now()
    held = store.holds.pop(task_id, 0)
    store.funds += held
    return {k: v for k, v in task.items() if not k.startswith("_")}


@app.get("/api/tasking/v2/tasks/{task_id}/scene")
def get_scene(task_id: str):
    task = store.tasks.get(task_id)
    if not task:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "task"})
    scene = store.scenes.get(task_id)
    if not scene:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "scene not available yet"})
    return scene


@app.get("/api/tasking/v2/tasks/{task_id}/products")
def list_products(task_id: str, limit: int = 10, cursor: str | None = None):
    task = store.tasks.get(task_id)
    if not task:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "task"})
    items = store.products.get(task_id)
    if items is None:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "products not ready"})
    return page(items, limit, cursor, PAGE_CAPS["default"])


@app.get("/api/tasking/v2/tasks/{task_id}/derivatives")
def list_derivatives(task_id: str):
    task = store.tasks.get(task_id)
    if not task:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "task"})
    deriv = store.derivatives.get(task_id)
    if deriv is None:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "derivatives not ready"})
    return deriv


@app.get("/api/catalog/v2/items")
def list_items(
    limit: int = 10,
    cursor: str | None = None,
    collections: str | None = None,
    contractID: str | None = None,
    bbox: str | None = None,
):
    items = list(store.catalog)
    if collections:
        if not contractID:
            return _problem(400, {"code": "ERR_MISSING_REQUIRED_PARAMETERS", "message": "contractID required when collections is set"})
        wanted = {c.strip() for c in collections.split(",")}
        items = [i for i in items if i["collection"] in wanted]
    if bbox:
        parts = [float(x) for x in bbox.split(",")]
        items = [i for i in items if bbox_intersects(i["bbox"], parts)]
    return page(items, limit, cursor, PAGE_CAPS["catalog"])


@app.post("/api/catalog/v2/search")
def search_catalog(body: dict):
    items = list(store.catalog)
    collections = body.get("collections")
    if collections:
        if not body.get("contractID"):
            return _problem(
                400,
                {"code": "ERR_MISSING_REQUIRED_PARAMETERS", "message": "contractID required when collections is set"},
            )
        items = [i for i in items if i["collection"] in collections]
    if body.get("bbox"):
        items = [i for i in items if bbox_intersects(i["bbox"], body["bbox"])]
    if body.get("ids"):
        wanted = set(body["ids"])
        items = [i for i in items if i["id"] in wanted]
    sortby = (body.get("sortby") or [{}])[0]
    field = sortby.get("field", "properties.start_datetime")
    reverse = sortby.get("direction", "desc") == "desc"

    def key(item: dict) -> str:
        if field.startswith("properties."):
            return str(item.get("properties", {}).get(field.split(".", 1)[1], ""))
        return str(item.get(field, ""))

    items.sort(key=key, reverse=reverse)
    limit = body.get("limit", 10)
    cursor = body.get("cursor")
    return page(items, limit, cursor, PAGE_CAPS["catalog"])


@app.post("/api/catalog/v2/purchases", status_code=201)
async def create_purchase(body: dict):
    item_ids = body.get("itemIDs") or ([body["itemID"]] if body.get("itemID") else [])
    if not item_ids or body.get("contractID") != CONTRACT_ID:
        return _problem(400, {"code": "ERR_INVALID_PURCHASE", "message": "itemIDs and contractID required"})
    known = {i["id"] for i in store.catalog}
    if any(i not in known for i in item_ids):
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "catalog item"})
    purchase = {
        "id": store.new_id(),
        "contractID": body["contractID"],
        "itemIDs": item_ids,
        "status": "active",
        "createdAt": _now(),
        "updatedAt": _now(),
        "notifications": body.get("notifications"),
    }
    store.purchases[purchase["id"]] = purchase
    import asyncio

    asyncio.create_task(run_purchase_lifecycle(purchase["id"]))
    return JSONResponse(status_code=201, content=purchase)


@app.get("/api/catalog/v2/purchases")
def list_purchases(limit: int = 10, cursor: str | None = None):
    items = sorted(store.purchases.values(), key=lambda p: p["createdAt"], reverse=True)
    return page(items, limit, cursor, PAGE_CAPS["default"])


@app.get("/api/catalog/v2/purchases/{purchase_id}")
def get_purchase(purchase_id: str):
    purchase = store.purchases.get(purchase_id)
    if not purchase:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "purchase"})
    return purchase


@app.get("/api/catalog/v2/purchases/{purchase_id}/products")
def purchase_products(purchase_id: str, limit: int = 10, cursor: str | None = None):
    purchase = store.purchases.get(purchase_id)
    if not purchase:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "purchase"})
    if purchase["status"] != "closed":
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "products not ready"})
    products = [
        {"id": store.new_id(), "itemID": iid, "productType": "GRD", "href": f"/api/mock-assets/catalog/{iid}/grd"}
        for iid in purchase["itemIDs"]
    ]
    return page(products, limit, cursor, PAGE_CAPS["default"])


@app.post("/api/delivery/v1/deliveries", status_code=201)
async def create_delivery(body: dict):
    delivery = {
        "id": store.new_id(),
        "contractID": body.get("contractID"),
        "itemIDs": body.get("itemIDs") or [],
        "status": "PENDING",
        "locations": [
            {
                "configID": S3_CONFIG_ID,
                "path": "swath-mock-bucket",
                "subpath": "inbox/",
            }
        ],
        "createdAt": _now(),
        "updatedAt": _now(),
        "notifications": body.get("notifications"),
    }
    store.deliveries[delivery["id"]] = delivery
    import asyncio

    asyncio.create_task(run_delivery_lifecycle(delivery["id"]))
    return JSONResponse(status_code=201, content=delivery)


@app.get("/api/delivery/v1/deliveries")
def list_deliveries(limit: int = 10, cursor: str | None = None):
    items = sorted(store.deliveries.values(), key=lambda d: d["createdAt"], reverse=True)
    return page(items, min(limit, PAGE_CAPS["delivery"]), cursor, PAGE_CAPS["delivery"])


@app.get("/api/delivery/v1/deliveries/{delivery_id}")
def get_delivery(delivery_id: str):
    delivery = store.deliveries.get(delivery_id)
    if not delivery:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "delivery"})
    return delivery


@app.post("/api/notifications/v1/webhooks", status_code=201)
def register_webhook(body: dict):
    url = body.get("url")
    if not url:
        return _problem(400, {"code": "ERR_MISSING_REQUIRED_PARAMETERS", "message": "url required"})
    hook = {"id": store.new_id(), "url": url, "createdAt": _now()}
    store.webhooks[hook["id"]] = hook
    return JSONResponse(status_code=201, content=hook)


@app.get("/api/notifications/v1/webhooks")
def list_webhooks(limit: int = 10, cursor: str | None = None):
    items = list(store.webhooks.values())
    return page(items, limit, cursor, PAGE_CAPS["default"])


@app.get("/api/mock-assets/tasks/{task_id}/dc-atr.json")
def atr_asset(task_id: str):
    deriv = store.derivatives.get(task_id)
    if not deriv:
        return _problem(404, {"title": "Not found", "code": "ERR_NOT_FOUND", "details": "atr"})
    return deriv["data"][0]["featureCollection"]


@app.get("/api/mock-assets/{rest:path}")
def mock_asset(rest: str):
    png = _tiny_png()
    return Response(content=png, media_type="image/png")


def _tiny_png() -> bytes:
    # 1x1 grey PNG
    return bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
    )
