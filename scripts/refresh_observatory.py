"""Fetch dated public archive evidence. Manual invocation only; no satellite orders.

Run with the observatory optional dependencies installed. Writes only the
observatory data directory; failed fetches retain previously verified assets.
"""
from __future__ import annotations

import concurrent.futures
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds
from rasterio.transform import from_bounds
from rasterio.features import geometry_mask

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from swath_observatory.regions import REGIONS

DATA = ROOT / "src/swath_observatory/data"
CATALOG = "https://earth-search.aws.element84.com/v1"
GLIMS = "https://www.glims.org/geoserver/ows"


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    temp.replace(path)


def glacier_inventory(region: dict) -> dict:
    with httpx.Client(timeout=90) as client:
        response = client.get(GLIMS, params={
            "service": "WFS", "version": "1.0.0", "request": "GetFeature",
            "typeName": "GLIMS:GLIMS_Glacier_Outlines", "outputFormat": "application/json",
            "srsName": "EPSG:4326", "bbox": ",".join(map(str, region["bbox"])) + ",EPSG:4326",
            "maxFeatures": 6000,
        })
        response.raise_for_status()
        result = response.json()
    if result.get("type") != "FeatureCollection":
        raise ValueError("GLIMS did not return a feature collection")
    # Retain historical outline observations, not today's inventory additions.
    features = [f for f in result["features"] if f["properties"].get("line_type") == "glac_bound"
                and f["properties"].get("src_date") and "1900-01-01" <= f["properties"]["src_date"][:10] <= "2024-12-31"]
    result = {
        "type": "FeatureCollection", "features": features,
        "meta": {"source": "GLIMS Glacier Database, NSIDC-0272", "source_url": "https://www.glims.org/glacierdata/",
                 "doi": "https://doi.org/10.7265/N5V98602", "retrieved_at": datetime.now(timezone.utc).isoformat(),
                 "matched": result.get("numberMatched", result.get("totalFeatures")),
                 "returned": len(features), "request_limit": 6000,
                 "note": "Inventory observations have different source dates and methods. Differences between outlines are not automatically glacier retreat."},
    }
    write_json(DATA / f"glaciers-{region['id']}.geojson", result)
    print(f"GLIMS {region['id']}: {len(features)} dated outlines", flush=True)
    return result["meta"]


def scene_preview(region: dict, year: int) -> dict:
    with httpx.Client(timeout=60) as client:
        response = client.get(CATALOG + "/search", params={
            "collections": "sentinel-2-l2a", "bbox": ",".join(map(str, region["bbox"])),
            "datetime": f"{year}-09-01T00:00:00Z/{year}-10-31T23:59:59Z", "limit": 100,
            "query": json.dumps({"eo:cloud_cover": {"lt": 20}}),
        })
        response.raise_for_status()
        results = response.json()
    scenes = [f for f in results["features"] if "visual" in f["assets"]]
    if not scenes:
        raise ValueError(f"No low-cloud scene containing region center: {region['id']} {year}")
    groups = {}
    for scene in scenes:
        groups.setdefault(scene["properties"]["datetime"][:10], []).append(scene)
    def score(group):
        covered = geometry_mask([s["geometry"] for s in group], out_shape=(100, 100),
                                transform=from_bounds(*region["bbox"], 100, 100), invert=True)
        return (round(float(covered.mean()), 2), -sum(s["properties"].get("eo:cloud_cover", 100) for s in group) / len(group))
    selected = max(groups.values(), key=score)
    scene = selected[0]
    asset = scene["assets"]["visual"]["href"]
    bounds = transform_bounds("EPSG:4326", "EPSG:3857", *region["bbox"])
    width = 1000
    height = round(width * (bounds[3] - bounds[1]) / (bounds[2] - bounds[0]))
    transform = from_bounds(*bounds, width, height)
    rgba = np.zeros((height, width, 4), dtype="uint8")
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_TIMEOUT="60"):
        for tile in sorted(selected, key=lambda s: s["properties"].get("eo:cloud_cover", 100), reverse=True):
            with rasterio.open(tile["assets"]["visual"]["href"]) as src:
                with WarpedVRT(src, crs="EPSG:3857", transform=transform, width=width, height=height,
                               resampling=Resampling.bilinear, add_alpha=True) as vrt:
                    pixels = np.moveaxis(vrt.read()[:4], 0, -1).astype("uint8")
            valid = pixels[:, :, 3] > 0
            rgba[valid] = pixels[valid]
    DATA.mkdir(parents=True, exist_ok=True)
    image_path = DATA / f"{region['id']}-{year}.png"
    Image.fromarray(rgba).save(image_path)
    result = {
        "id": scene["id"], "region": region["id"], "year": year,
        "datetime": scene["properties"]["datetime"], "cloud_cover": scene["properties"].get("eo:cloud_cover"),
        "platform": scene["properties"].get("platform"), "collection": "sentinel-2-l2a",
        "tiles": [{"id": s["id"], "datetime": s["properties"]["datetime"], "cloud_cover": s["properties"].get("eo:cloud_cover"),
                   "item_url": f"{CATALOG}/collections/sentinel-2-l2a/items/{s['id']}", "asset_url": s["assets"]["visual"]["href"]} for s in selected],
        "sensor": "Optical · true color", "bbox": region["bbox"], "footprint": scene["geometry"],
        "preview": f"/data/{region['id']}-{year}.png", "asset_url": asset,
        "item_url": f"{CATALOG}/collections/sentinel-2-l2a/items/{scene['id']}",
        "preview_meters_per_pixel": round((bounds[2] - bounds[0]) / width * math.cos(math.radians(region["center"][0]))),
        "pixel_scale_note": "Approximate ground scale at the study-window center; Web Mercator scale varies with latitude.",
        "coverage_percent": round(float(np.mean(rgba[:, :, 3] > 0)) * 100, 1),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "attribution": "Contains modified Copernicus Sentinel data. Catalog: Element 84 Earth Search; hosted on AWS.",
        "selection": "Same-day mosaic selected for maximum footprint coverage, then lowest mean tile cloud cover, among up to 100 low-cloud September–October scenes. Cloud figures describe whole tiles, not this crop.",
    }
    write_json(DATA / f"{region['id']}-{year}.json", result)
    print(f"SCENE {region['id']} {year}: {scene['id']} · {result['coverage_percent']}% coverage", flush=True)
    return result


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    jobs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for region in REGIONS.values():
            jobs.append((f"glaciers-{region['id']}", pool.submit(glacier_inventory, region)))
            for year in [2018, 2020, 2024]:
                jobs.append((f"{region['id']}-{year}", pool.submit(scene_preview, region, year)))
        failures = []
        for name, job in jobs:
            try:
                job.result()
            except Exception as exc:
                failures.append({"job": name, "error": str(exc)})
                print(f"FAILED {name}: {exc}", flush=True)
    write_json(DATA / "refresh-status.json", {"finished_at": datetime.now(timezone.utc).isoformat(), "failures": failures})
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
