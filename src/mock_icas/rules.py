from __future__ import annotations

import math
from datetime import datetime, timezone

from icas_client.constants import ATR_MODES, DWELL_MODES, IMAGING_MODES, TERMINAL
from icas_client.pricing import price_cents
from mock_icas.store import store


def problem(status: int, code: str, title: str, details: str, reference: str = "") -> dict:
    return {
        "title": title,
        "code": code,
        "details": details,
        "reference": reference,
        "status": status,
    }


def parse_dt(value: str) -> datetime:
    text = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_window(start: str, end: str) -> dict | None:
    now = datetime.now(timezone.utc)
    try:
        s = parse_dt(start)
        e = parse_dt(end)
    except Exception:
        return problem(400, "ERR_INVALID_WINDOW", "Invalid parameter", "acquisitionWindow must be RFC 3339")
    if e - s < __import__("datetime").timedelta(hours=24):
        return problem(
            400,
            "ERR_INVALID_WINDOW",
            "Invalid parameter",
            "acquisition window must be at least 24 hours wide",
            "/api/tasking/v2/tasks",
        )
    if e > now + __import__("datetime").timedelta(days=14):
        return problem(
            400,
            "ERR_INVALID_WINDOW",
            "Invalid parameter",
            "acquisition window end must be within 14 days",
            "/api/tasking/v2/tasks",
        )
    if s < now + __import__("datetime").timedelta(minutes=50):
        return problem(
            400,
            "ERR_INVALID_WINDOW",
            "Invalid parameter",
            "start cannot be immediate; allow lead time before collection",
            "/api/tasking/v2/tasks",
        )
    return None


def validate_create(body: dict) -> dict | None:
    required = ("contractID", "imagingMode", "pointOfInterest", "acquisitionWindow")
    for key in required:
        if key not in body:
            return problem(400, "ERR_MISSING_REQUIRED_PARAMETERS", "Invalid parameter", f"missing {key}")
    if body["contractID"] != store.contract["id"]:
        return {"code": "ERR_INVALID_CONTRACT", "message": "could not create task: invalid model: invalid contract"}
    if store.contract["status"] != "active":
        return {"code": "ERR_INVALID_CONTRACT", "message": "could not create task: invalid model: invalid contract"}
    mode = body["imagingMode"]
    if mode not in IMAGING_MODES:
        return problem(400, "ERR_INVALID_MODE", "Invalid parameter", f"unknown imagingMode {mode}")
    poi = body["pointOfInterest"]
    try:
        lat = float(poi["lat"])
        lon = float(poi["lon"])
    except Exception:
        return problem(400, "ERR_INVALID_POI", "Invalid parameter", "pointOfInterest lat/lon required")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return problem(400, "ERR_INVALID_POI", "Invalid parameter", "lat/lon out of range")
    window = body["acquisitionWindow"]
    err = validate_window(window.get("start", ""), window.get("end", ""))
    if err:
        return err
    derivatives = body.get("derivativeProductTypes") or []
    products = body.get("productTypes") or ["GRD", "QLK"]
    if derivatives:
        if "DC_AIRCRAFT" in derivatives or "DC_VESSELS" in derivatives or "DC_VEHICLES" in derivatives:
            return problem(
                403,
                "ERR_LEGACY_DC_DERIVATIVE_TYPES_UNSUPPORTED",
                "Forbidden",
                "the derivative types DC_AIRCRAFT, DC_VESSELS, and DC_VEHICLES are not supported in contract",
                "/api/tasking/v2/tasks",
            )
        if any(d != "DC-ATR" for d in derivatives):
            return problem(400, "ERR_INVALID_PRODUCT_TYPE", "Invalid parameter", "The only valid type is DC-ATR")
        if "GRD" not in products and "GRD-COG" not in products:
            return problem(
                400,
                "ERR_MISSING_REQUIRED_PARAMETERS",
                "Invalid parameter",
                "GRD or GRD-COG product type is required when requesting derivatives",
            )
        if mode not in ATR_MODES:
            return {
                "title": "Invalid parameter",
                "code": "ERR_INCOMPATIBLE_IMAGING_MODE_FOR_ATR_DERIVATIVES",
                "details": "Imaging mode is not compatible with ATR (DC) derivative requests. Only spotlight extended dwell, dwell fine, and dwell precise modes are supported (SPOTLIGHT_EXTENDED_DWELL, SPOTLIGHT_EXTENDED_DWELL_FINE, SPOTLIGHT_EXTENDED_DWELL_PRECISE).",
                "reference": "/api/tasking/v2/tasks",
            }
        if not store.contract.get("derivativesEnabled"):
            return problem(
                403,
                "ERR_DERIVATIVES_NOT_ENABLED",
                "Forbidden",
                "Derivatives processing is not enabled for this contract.",
                "/api/tasking/v2/tasks",
            )
    if mode in ("SCAN", "SCAN_WIDE") and "SLC" in products:
        return problem(400, "ERR_INVALID_PRODUCT_TYPE", "Invalid parameter", "SLC is not available for Scan modes")
    return None


def should_reject(task: dict) -> bool:
    look = task.get("lookSide", "ANY")
    pas = task.get("passDirection", "ANY")
    priority = task.get("priority", "COMMERCIAL")
    inc = task.get("incidenceAngle") or {}
    tight_inc = False
    try:
        span = float(inc.get("max")) - float(inc.get("min"))
        tight_inc = span < 15
    except Exception:
        tight_inc = False
    score = 0
    if look in ("LEFT", "RIGHT"):
        score += 1
    if pas in ("ASCENDING", "DESCENDING"):
        score += 1
    if priority == "BACKGROUND":
        score += 1
    if tight_inc:
        score += 1
    return score >= 3


def footprint_for(lat: float, lon: float, mode: str) -> dict:
    half = {
        "SCAN_WIDE": 1.4,
        "SCAN": 0.7,
        "STRIPMAP": 0.25,
        "SPOTLIGHT_EXTENDED_AREA": 0.12,
    }.get(mode, 0.045)
    w, e = lon - half, lon + half
    s, n = lat - half, lat + half
    return {
        "type": "Polygon",
        "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
    }


def atr_geojson(lat: float, lon: float) -> dict:
    offsets = [
        (0.004, 0.003, "vehicle"),
        (-0.003, 0.005, "vehicle"),
        (0.006, -0.002, "vessel"),
        (-0.005, -0.004, "aircraft"),
    ]
    features = []
    for i, (dlat, dlon, klass) in enumerate(offsets):
        features.append(
            {
                "type": "Feature",
                "id": f"atr-{i}",
                "geometry": {"type": "Point", "coordinates": [lon + dlon, lat + dlat]},
                "properties": {
                    "class": klass,
                    "confidence": 0.91 - i * 0.07,
                    "synthetic": True,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def next_status(task: dict) -> str | None:
    status = task["status"]
    if status in TERMINAL:
        return None
    if status == "RECEIVED":
        return "REJECTED" if should_reject(task) else "ACTIVE"
    if status == "ACTIVE":
        return "FULFILLED"
    if status == "FULFILLED":
        extra = set(task.get("productTypes") or []) - {"GRD", "QLK", "GRD-COG"}
        extra |= set(task.get("derivativeProductTypes") or [])
        return "DONE"
    return None
