"""Bounded public-catalog discovery and explicitly limited preview analysis."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import date
import hashlib
import io
import json
import logging
import math
import re
import sys
from pathlib import Path
import time
from urllib.parse import quote, urlencode, urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/explorer")
DATA = Path(__file__).resolve().parent / "data"
ICEYE_HOST = "iceye-open-data-catalog.s3.amazonaws.com"
FOOTPRINTS = f"https://{ICEYE_HOST}/stac-items/summary/footprint-summary-points.geojson"
EARTH_SEARCH = "https://earth-search.aws.element84.com/v1"
LIMIT = 24
TTL = 900
RENDER_TIMEOUT = 30
SOURCE_ID = re.compile(r"S2[A-Z]_\d{2}[A-Z]{3}_\d{8}_\d+_L2A")
_json_cache: OrderedDict = OrderedDict()
_scenes: OrderedDict = OrderedDict()
_previews: OrderedDict = OrderedDict()
_preview_slots = asyncio.Semaphore(2)


def bounded_put(cache, key, value, limit):
    cache[key] = (time.monotonic(), value)
    cache.move_to_end(key)
    while len(cache) > limit:
        cache.popitem(last=False)


def cached(cache, key):
    entry = cache.get(key)
    if entry and time.monotonic() - entry[0] < TTL:
        cache.move_to_end(key)
        return entry[1]
    cache.pop(key, None)
    return None


def bbox_value(value: str) -> list[float]:
    try:
        box = [float(x) for x in value.split(",")]
        w, s, e, n = box
        if not all(math.isfinite(x) for x in box):
            raise ValueError
        if not (-180 <= w < e <= 180 and -85 <= s < n <= 85):
            raise ValueError
        if e - w > 4 or n - s > 4:
            raise ValueError
        return box
    except ValueError:
        raise HTTPException(422, "Area: max 4° × 4°, within ±85°, off the date line.")


def overlaps(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def geometry_bbox(geometry):
    coordinates = geometry.get("coordinates", [])
    points = []
    def visit(value):
        if isinstance(value, list) and len(value) >= 2 and isinstance(value[0], (float, int)):
            points.append(value)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(coordinates)
    if not points:
        return None
    return [min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points)]


def trusted_url(url, host):
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == host and not parsed.username and parsed.port in (None, 443)


async def fetch_json(client, url, *, payload=None):
    hit = cached(_json_cache, url) if payload is None else None
    if hit is not None:
        return hit
    async with client.stream("POST" if payload else "GET", url, json=payload) as response:
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > 4_000_000:
                raise ValueError("Catalog response exceeds the bounded metadata budget")
    result = json.loads(body)
    if payload is None:
        bounded_put(_json_cache, url, result, 24)
    return result


def bundled_scenes():
    site = json.loads((DATA / "evidence-site.json").read_text())
    scenes = []
    for pair in site["pairs"]:
        for side in ("before", "after"):
            asset = pair["assets"][side]
            scenes.append({"id": f'{pair["id"]}:{side}', "sensor": "sar", "datetime": pair[side],
                           "bbox": site["bbox"], "preview_bbox": site["bbox"],
                           "preview_url": "/" + asset["preview"].lstrip("/"),
                           "source_url": asset["source_url"], "collection": "ICEYE",
                           "license": site["license"], "attribution": site["attribution"],
                           "origin": "bundled", "pair_id": pair["id"],
                           # pair["quality"] in short; the manifest and the export keep the full sentence
                           "limitations": ["Position and alignment not independently checked. Archived 8-bit preview, not live."]})
    for path in DATA.glob("*-[0-9][0-9][0-9][0-9].json"):
        item = json.loads(path.read_text())
        scenes.append({"id": "bundled:" + path.stem, "source_id": item["id"], "sensor": "optical",
                       "datetime": item["datetime"], "bbox": item["bbox"], "preview_bbox": item["bbox"],
                       "preview_url": item["preview"], "source_url": item["item_url"],
                       "collection": "Sentinel-2", "origin": "bundled",
                       # the prescribed Copernicus notice with the image's year (the Archive shows the same)
                       "attribution": f'Contains modified Copernicus Sentinel data {item["datetime"][:4]}; Element 84 Earth Search.',
                       "limitations": ["Same-day mosaic."]})
    return scenes


@router.get("/demo")
def demo():
    scenes = [s for s in bundled_scenes() if s["sensor"] == "sar"]
    return {"bbox": scenes[0]["bbox"], "start": "2026-02-11", "end": "2026-02-26", "sar": scenes,
            "optical": [], "providers": [{"name": "ICEYE example", "status": "bundled",
            "message": "not a live search."}],
            "limitations": []}


async def search_sar(client, box, start, end):
    index = await fetch_json(client, FOOTPRINTS)
    candidates = []
    for feature in index.get("features", []):
        props = feature.get("properties", {})
        bounds = geometry_bbox(feature.get("geometry", {}))
        if bounds and overlaps(bounds, box) and start <= (props.get("datetime") or "")[:10] <= end:
            candidates.append((props, bounds))
    candidates.sort(key=lambda row: row[0]["datetime"], reverse=True)
    gate = asyncio.Semaphore(6)
    async def scene(row):
        props, bounds = row
        url = props.get("href", "")
        if not trusted_url(url, ICEYE_HOST):
            raise ValueError("Untrusted catalog item link")
        async with gate:
            item = await fetch_json(client, url)
        return {"id": "iceye:" + item["id"], "sensor": "sar", "datetime": props["datetime"],
                "bbox": item.get("bbox", bounds), "source_url": url, "origin": "live",
                "collection": "ICEYE", "license": "CC-BY-4.0", "attribution": "© ICEYE, CC BY 4.0.",
                "assets": {key: {"href": asset["href"], "type": asset.get("type")}
                           for key, asset in item.get("assets", {}).items() if asset.get("href", "").startswith("https://")},
                # partial coverage is the search-level limitation; the row says "No map preview."
                "limitations": []}
    results = await asyncio.gather(*(scene(row) for row in candidates[:LIMIT]), return_exceptions=True)
    scenes = [r for r in results if isinstance(r, dict)]
    # Only a shortfall is shown (the page hides "ok" lines): what is missing and the way to see more.
    if len(candidates) > LIMIT:
        status, message = "partial", f"{len(scenes)} newest of {len(candidates)} shown. Narrow the dates."
    elif len(scenes) != len(results):
        status, message = "partial", f"{len(results) - len(scenes)} of {len(candidates)} could not be read."
    else:
        status, message = "ok", f"{len(scenes)} images."
    return scenes, {"name": "ICEYE", "status": status, "message": message}


def optical_identifier(source_id, box):
    return hashlib.sha256((source_id + json.dumps([float(value) for value in box])).encode()).hexdigest()[:24]


def optical_asset(item):
    asset = item.get("assets", {}).get("visual", {}).get("href", "")
    if (trusted_url(asset, "sentinel-cogs.s3.us-west-2.amazonaws.com")
            and urlparse(asset).path.startswith("/sentinel-s2-l2a-cogs/")
            and urlparse(asset).path.endswith("/TCI.tif")):
        return asset
    return None


async def search_optical(client, box, start, end):
    result = await fetch_json(client, EARTH_SEARCH + "/search", payload={"collections": ["sentinel-2-l2a"],
        "bbox": box, "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z", "limit": 20,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}]})
    scenes = []
    for item in result.get("features", [])[:20]:
        props = item["properties"]
        asset = optical_asset(item)
        identifier = optical_identifier(item["id"], box)
        record = {"id": "optical:" + identifier, "source_id": item["id"], "sensor": "optical",
                  "datetime": props["datetime"], "bbox": item["bbox"], "preview_bbox": box,
                  "source_url": EARTH_SEARCH + "/collections/sentinel-2-l2a/items/" + quote(item["id"], safe=""),
                  "origin": "live", "collection": "Sentinel-2", "cloud_cover": props.get("eo:cloud_cover"),
                  "attribution": f"Contains modified Copernicus Sentinel data {props['datetime'][:4]}; Element 84 Earth Search.",
                  # the row labels the cloud figure "tile cloud"; Compare refuses optical pairs
                  "limitations": ["Preview may be partial."]}
        if asset and SOURCE_ID.fullmatch(item["id"]):
            query = urlencode({"source_id": item["id"], "bbox": ",".join(str(float(v)) for v in box)})
            record["preview_url"] = "/api/explorer/preview/" + identifier + "?" + query
            bounded_put(_scenes, identifier, {"asset": asset, "bbox": box}, 256)
        scenes.append(record)
    # Earth Search sends a "next" link on every page, even the last, so only its match count says something is missing;
    # without a count, a full page is the only sign.
    matched = result.get("numberMatched", (result.get("context") or {}).get("matched"))
    if isinstance(matched, int) and matched > len(scenes):
        return scenes, {"name": "Sentinel-2", "status": "partial", "message": f"{len(scenes)} newest of {matched} shown. Narrow the dates."}
    if not isinstance(matched, int) and len(scenes) >= 20:
        return scenes, {"name": "Sentinel-2", "status": "partial", "message": f"{len(scenes)} newest shown; more may exist. Narrow the dates."}
    return scenes, {"name": "Sentinel-2", "status": "ok", "message": f"{len(scenes)} tiles."}


@router.get("/search")
async def search(bbox: str = Query(max_length=120), start: date = Query(), end: date = Query()):
    box = bbox_value(bbox)
    if start > end or (end - start).days > 366:
        raise HTTPException(422, "Earliest date first, max one year.")
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        async def bounded(call):
            try:
                return await asyncio.wait_for(call, timeout=25)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, TimeoutError):
                return None
        results = await asyncio.gather(bounded(search_sar(client, box, start.isoformat(), end.isoformat())),
                                       bounded(search_optical(client, box, start.isoformat(), end.isoformat())))
    output = {"bbox": box, "start": start.isoformat(), "end": end.isoformat(), "sar": [], "optical": [],
              "providers": [], "limitations": []}
    for sensor, name, result in zip(("sar", "optical"), ("ICEYE", "Sentinel-2"), results):
        if result is None:
            output["providers"].append({"name": name, "status": "unavailable", "message": "Unavailable; results may be missing."})
        else:
            output[sensor], status = result
            output["providers"].append(status)
    bundles = [s for s in bundled_scenes() if overlaps(s["bbox"], box) and start.isoformat() <= s["datetime"][:10] <= end.isoformat()]
    for scene in bundles:
        output[scene["sensor"]].append(scene)
    if bundles:
        output["providers"].append({"name": "Included", "status": "bundled", "message": f"{len(bundles)} example images."})
    # A footprint limit means nothing without footprints; with none, the page says only "No images found."
    if output["sar"] or output["optical"]:
        output["limitations"].append("Footprints may cover only part of the area.")
    return output


def render_optical(record):
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.transform import from_bounds
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import transform_bounds
    bounds = transform_bounds("EPSG:4326", "EPSG:3857", *record["bbox"])
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                      GDAL_HTTP_TIMEOUT="10", GDAL_HTTP_MAX_RETRY="0", GDAL_CACHEMAX=32):
        with rasterio.open(record["asset"]) as source:
            with WarpedVRT(source, crs="EPSG:3857", transform=from_bounds(*bounds, 768, 768),
                           width=768, height=768, resampling=rasterio.enums.Resampling.bilinear, add_alpha=True) as vrt:
                rgba = vrt.read([1, 2, 3, vrt.count])
    image = Image.fromarray(np.moveaxis(rgba, 0, -1).astype("uint8"), "RGBA")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


async def render_optical_bounded(record):
    # A thread timeout cannot interrupt GDAL. A child process can be reaped even
    # when a native raster/network call stalls beyond its per-request timeout.
    # Serverless bootstraps can add dependency directories only to sys.path;
    # a fresh interpreter must inherit those paths as well as this package.
    import_paths = [str(Path(__file__).resolve().parents[1]), *sys.path]
    script = ("import json,sys;sys.path[:0]=json.loads(sys.argv[1]);"
              "from swath_observatory.explorer import render_optical;"
              "sys.stdout.buffer.write(render_optical(json.load(sys.stdin)))")
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, json.dumps(import_paths),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        output, error = await asyncio.wait_for(process.communicate(json.dumps(record).encode()), timeout=RENDER_TIMEOUT)
        if process.returncode or not output.startswith(b"\x89PNG\r\n\x1a\n"):
            logger.error("Raster worker failed (exit %s): %s", process.returncode,
                         error[-1500:].decode("utf-8", errors="replace"))
            raise ValueError("Raster worker failed")
        return output
    finally:
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()


async def resolve_optical(scene_id, source_id, bbox):
    if not source_id or len(source_id) > 80 or not bbox or len(bbox) > 120 or not SOURCE_ID.fullmatch(source_id):
        raise HTTPException(404, "Preview not found. Search again.")
    box = bbox_value(bbox)
    if optical_identifier(source_id, box) != scene_id:
        raise HTTPException(404, "Preview mismatch.")
    record = cached(_scenes, scene_id)
    if record is not None:
        return record
    url = EARTH_SEARCH + "/collections/sentinel-2-l2a/items/" + quote(source_id, safe="")
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
            item = await asyncio.wait_for(fetch_json(client, url), timeout=12)
        asset = optical_asset(item)
        if item.get("id") != source_id or not asset or not overlaps(item["bbox"], box):
            raise HTTPException(404, "Not available here.")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, TimeoutError):
        raise HTTPException(503, "Catalog busy. Try again.")
    record = {"asset": asset, "bbox": box}
    bounded_put(_scenes, scene_id, record, 256)
    return record


@router.get("/preview/{scene_id}")
async def preview(scene_id: str, source_id: str | None = None, bbox: str | None = None):
    # New URLs are self-contained across serverless instances. Old URLs can still
    # use a warm cache; unknown IDs never become arbitrary URL proxies.
    record = (await resolve_optical(scene_id, source_id, bbox)
              if source_id is not None or bbox is not None else cached(_scenes, scene_id))
    if record is None:
        raise HTTPException(404, "Preview expired. Search again.")
    result = cached(_previews, scene_id)
    if result is None:
        try:
            await asyncio.wait_for(_preview_slots.acquire(), timeout=2)
        except TimeoutError:
            raise HTTPException(503, "Busy. Try again.")
        try:
            result = await render_optical_bounded(record)
            bounded_put(_previews, scene_id, result, 16)
        except TimeoutError:
            raise HTTPException(504, "Too slow. Try a smaller area.")
        except Exception:
            raise HTTPException(503, "Preview failed. See Source.")
        finally:
            _preview_slots.release()
    return Response(result, media_type="image/png", headers={"Cache-Control": "private, max-age=900"})


class Comparison(BaseModel):
    before_id: str = Field(min_length=1, max_length=200)
    after_id: str = Field(min_length=1, max_length=200)


@router.post("/analyze")
def analyze(comparison: Comparison):
    scenes = {s["id"]: s for s in bundled_scenes()}
    before, after = scenes.get(comparison.before_id), scenes.get(comparison.after_id)
    if not before or not after:
        raise HTTPException(422, "Only Tenerife example pairs can be compared.")
    if before["sensor"] != after["sensor"]:
        raise HTTPException(422, "Pick two images from the same sensor.")
    if not before.get("pair_id") or before.get("pair_id") != after.get("pair_id") or before["datetime"] >= after["datetime"]:
        raise HTTPException(422, "Pick the earlier and later image of one Tenerife pair.")
    import numpy as np
    from PIL import Image
    arrays = [np.asarray(Image.open(DATA / s["preview_url"].split("/")[-1]).convert("RGBA")) for s in (before, after)]
    valid = (arrays[0][:, :, 3] > 0) & (arrays[1][:, :, 3] > 0)
    delta = np.abs(arrays[1][:, :, :3].astype(float).mean(axis=2) - arrays[0][:, :, :3].astype(float).mean(axis=2))
    height, width = valid.shape
    w, s, e, n = before["bbox"]
    south_y, north_y = [math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) for lat in (s, n)]
    def latitude(row):
        return math.degrees(2 * math.atan(math.exp(north_y - row / height * (north_y - south_y))) - math.pi / 2)
    candidates = []
    for top in range(0, height, 150):
        for left in range(0, width, 150):
            bottom, right = min(top + 150, height), min(left + 150, width)
            mask = valid[top:bottom, left:right]
            if mask.mean() < .9:
                continue
            score = float(delta[top:bottom, left:right][mask].mean())
            if score >= 30:
                candidates.append({"id": f"cell-{top}-{left}",
                    "bbox": [w + left / width * (e-w), latitude(bottom), w + right / width * (e-w), latitude(top)],
                    "summary": "Cause unknown.",
                    "evidence": {"mean_absolute_display_difference": round(score, 2), "display_range": 255},
                    "review_status": "unreviewed"})
    candidates.sort(key=lambda c: c["evidence"]["mean_absolute_display_difference"], reverse=True)
    return {"method": "preview_difference_baseline", "before_id": before["id"], "after_id": after["id"],
            "interval": {"start": before["datetime"], "end": after["datetime"]}, "bbox": before["bbox"],
            "findings": candidates[:5], "candidate_count": len(candidates),
            "overlay_url": f'/data/{before["pair_id"]}-change.png',
            "overlay_label": "ICEYE provider amplitude-change display (separate from baseline candidates)",
            "parameters": {"cell_pixels": 150, "minimum_mean_difference": 30, "minimum_valid_fraction": .9, "maximum_findings": 5},
            "limitations": ["A brightness difference, not an AI model or a validated change detector.",
                "Speckle, water, lighting, geometry and misalignment can cause false differences.",
                "Any change happened between the two images; time, object and cause unknown.",
                "At most the 5 strongest cells are shown; none does not mean no change."]}
