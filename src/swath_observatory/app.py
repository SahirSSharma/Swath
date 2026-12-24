from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field, HttpUrl

from .regions import ARCHIVE_END, REGIONS
from .explorer import router as explorer_router

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
app = FastAPI(title="Swath Himalayan Observatory", version="0.2.0")
app.add_middleware(GZipMiddleware, minimum_size=1500)
app.include_router(explorer_router)


def read_json(path: Path):
    return json.loads(path.read_text())


def region_or_404(region: str) -> dict:
    if region not in REGIONS:
        raise HTTPException(404, "Unknown study region")
    return REGIONS[region]


def scenes_for(region: str) -> list[dict]:
    return sorted([read_json(p) for p in DATA.glob(f"{region}-[0-9]*.json")], key=lambda s: s["datetime"])


def events_for(region: str, through: date, category: str = "all", q: str = "") -> list[dict]:
    events = read_json(DATA / "events.json")
    terms = q.casefold().split()
    return [e for e in events if region in e["regions"] and e["date"] <= through.isoformat()
            and (category == "all" or e["category"] == category)
            and all(t in json.dumps(e, ensure_ascii=False).casefold() for t in terms)]


def db():
    directory = Path(os.environ.get("SWATH_NOTEBOOK_DIR", str(ROOT.parents[1] / ".observatory-data")))
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / "notebook.sqlite3")
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, region TEXT NOT NULL, payload TEXT NOT NULL)")
    return connection


def notes_for(region: str) -> list[dict]:
    with db() as connection:
        return [{**json.loads(row["payload"]), "id": row["id"]} for row in connection.execute(
            "SELECT id, payload FROM notes WHERE region = ? ORDER BY id DESC", (region,))]


@app.get("/api/overview")
def overview():
    return {"regions": list(REGIONS.values()), "archive_end": ARCHIVE_END,
            "curated_events": len(read_json(DATA / "events.json")),
            "imagery": "Sentinel-2 L2A optical imagery; historical regional previews",
            "refresh": read_json(DATA / "refresh-status.json") if (DATA / "refresh-status.json").exists() else None}


@app.get("/api/regions/{region}")
def region_data(region: str):
    return {**region_or_404(region), "scenes": scenes_for(region)}


@app.get("/api/events")
def events(region: str = "siachen", through: date = date(2024, 12, 31),
           category: Literal["all", "politics", "military", "cryosphere"] = "all", q: str = Query("", max_length=200)):
    region_or_404(region)
    return {"events": events_for(region, min(through, date.fromisoformat(ARCHIVE_END)), category, q),
            "note": "Curated historical context. Selection and temporal proximity do not establish causation."}


@app.get("/api/glaciers/{region}")
def glaciers(region: str, through: date = date(2024, 12, 31)):
    region_or_404(region)
    path = DATA / f"glaciers-{region}.geojson"
    if not path.exists():
        raise HTTPException(503, "Glacier inventory is unavailable. Run the manual evidence refresh.")
    inventory = read_json(path)
    latest = {}
    for feature in inventory["features"]:
        p = feature["properties"]
        observation = p.get("src_date", "")[:10]
        if not observation or observation > min(through.isoformat(), ARCHIVE_END):
            continue
        key = p["glac_id"]
        if key not in latest or observation > latest[key]["properties"]["src_date"][:10]:
            latest[key] = feature
    features = list(latest.values())
    years = sorted({f["properties"]["src_date"][:4] for f in features})
    return {"type": "FeatureCollection", "features": features,
            "meta": {**inventory["meta"], "visible": len(features), "source_years": years,
                     "selection": "Latest available outline for each glacier at or before the selected cutoff. Not all were observed in the selected year."}}


class Note(BaseModel):
    region: str
    title: str = Field(min_length=3, max_length=160)
    text: str = Field(min_length=5, max_length=3000)
    kind: Literal["observation", "reported", "hypothesis"]
    confidence: Literal["low", "medium", "high"] = "low"
    observed_date: date
    scene_id: str | None = None
    event_ids: list[str] = Field(default_factory=list, max_length=20)
    source_url: HttpUrl | None = None


@app.get("/api/notes")
def notes(region: str = "siachen"):
    region_or_404(region)
    return {"notes": notes_for(region)}


@app.post("/api/notes", status_code=201)
def save_note(note: Note):
    region_or_404(note.region)
    if note.observed_date > date.fromisoformat(ARCHIVE_END):
        raise HTTPException(422, "Enter a historical date up to 2024.")
    if note.scene_id and note.scene_id not in {s["id"] for s in scenes_for(note.region)}:
        raise HTTPException(422, "Scene not in this region.")
    valid = {e["id"] for e in read_json(DATA / "events.json") if note.region in e["regions"]}
    if not set(note.event_ids) <= valid:
        raise HTTPException(422, "Event reference not in this region.")
    if note.kind == "reported" and not note.source_url:
        raise HTTPException(422, "Reported claims require a source URL.")
    payload = note.model_dump(mode="json")
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    with db() as connection:
        cursor = connection.execute("INSERT INTO notes(region, payload) VALUES (?, ?)",
                                    (note.region, json.dumps(payload)))
        connection.commit()
        note_id = cursor.lastrowid
    return {"id": note_id, **payload}


@app.get("/api/scenario")
def scenario(rate: float = Query(0, ge=-5, le=5, allow_inf_nan=False),
             spread: float = Query(1, ge=0, le=3, allow_inf_nan=False),
             years: int = Query(10, ge=1, le=30)):
    return {"kind": "illustrative_sensitivity", "baseline": 100,
            "formula": "index(t) = 100 × (1 + annual_rate / 100)^t",
            "assumptions": {"rate_percent_per_year": rate, "spread_percentage_points": spread, "years": years},
            "series": [{"year": t, "low": round(100 * (1 + (rate - spread) / 100) ** t, 2),
                        "central": round(100 * (1 + rate / 100) ** t, 2),
                        "high": round(100 * (1 + (rate + spread) / 100) ** t, 2)} for t in range(years + 1)],
            "limitation": "User-defined sensitivity for a hypothetical glacier-area index. Not fitted to observations, not a local glacier forecast; the envelope is not a probability interval."}


@app.get("/api/export")
def export(region: str = "siachen", through: date = date(2024, 12, 31),
           category: Literal["all", "politics", "military", "cryosphere"] = "all", q: str = Query("", max_length=200),
           view: Literal["explore", "compare", "scenarios", "notebook"] = "explore",
           before: str | None = None, after: str | None = None,
           rate: float = Query(0, ge=-5, le=5, allow_inf_nan=False),
           spread: float = Query(1, ge=0, le=3, allow_inf_nan=False), years: int = Query(10, ge=1, le=30)):
    info = region_or_404(region)
    cutoff = min(through, date.fromisoformat(ARCHIVE_END))
    comparison = None
    if view == "compare":
        indexed = {s["id"]: s for s in scenes_for(region)}
        if before not in indexed or after not in indexed:
            raise HTTPException(422, "Pick two images to export a comparison.")
        comparison = {"before": indexed[before], "after": indexed[after],
                      "note": "Comparison image dates are independent of the historical context cutoff."}
    result = {"title": f"Swath — {info['name']} evidence dossier", "generated_at": datetime.now(timezone.utc).isoformat(),
              "region": info, "through": cutoff.isoformat(), "filters": {"category": category, "q": q},
              "events": events_for(region, cutoff, category, q),
              "scenes": [s for s in scenes_for(region) if s["datetime"][:10] <= cutoff.isoformat()],
              "notes": [n for n in notes_for(region) if n["observed_date"] <= cutoff.isoformat()],
              "glacier_inventory": glaciers(region, cutoff)["meta"],
              "workspace_view": view, "comparison": comparison,
              "scenario": scenario(rate, spread, years) if view == "scenarios" else None,
              "limitations": ["Historical collection, not a live operational picture.",
                              "Event links represent context, not proof of causation.",
                              "Glacier outlines are dated inventory records, not measured retreat.",
                              "Notebook claims are user-authored and not independently verified."]}
    return Response(json.dumps(result, indent=2, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="swath-{region}-dossier.json"'})


@app.get("/explorer.html")
def explorer_workspace():
    return FileResponse(ROOT / "static/explorer.html")


@app.get("/evidence.html")
def evidence_workspace():
    return FileResponse(ROOT / "static/evidence.html")


@app.get("/")
def index():
    return FileResponse(ROOT / "static/index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.mount("/data", StaticFiles(directory=DATA), name="data")
