from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _box(lat: float, lon: float, half: float = 0.04) -> list[float]:
    return [lon - half, lat - half, lon + half, lat + half]


def _poly(bbox: list[float]) -> dict:
    w, s, e, n = bbox
    return {
        "type": "Polygon",
        "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
    }


def seed_catalog() -> list[dict]:
    """Synthetic STAC items. Not real ICEYE archive."""
    now = datetime.now(timezone.utc)
    spots = [
        ("San Diego Harbor", 32.715, -117.161, "SPOTLIGHT", "public"),
        ("UC San Diego", 32.880, -117.234, "SPOTLIGHT_FINE", "public"),
        ("Tijuana River", 32.557, -117.127, "STRIPMAP", "public"),
        ("Espoo", 60.205, 24.656, "SPOTLIGHT_EXTENDED_DWELL", "public"),
        ("Helsinki Harbor", 60.154, 24.961, "SPOTLIGHT", "public"),
        ("Kyiv", 50.450, 30.524, "SPOTLIGHT_EXTENDED_DWELL", "private"),
        ("Rotterdam", 51.924, 4.478, "SCAN", "public"),
        ("Miami", 25.762, -80.191, "STRIPMAP", "public"),
        ("Houston Ship Channel", 29.737, -95.265, "SPOTLIGHT", "public"),
        ("Los Angeles Port", 33.740, -118.265, "SPOTLIGHT_EXTENDED_DWELL_FINE", "public"),
        ("Tokyo Bay", 35.540, 139.790, "SPOTLIGHT", "public"),
        ("Singapore Strait", 1.265, 103.845, "SCAN_WIDE", "public"),
        ("Gdansk", 54.372, 18.638, "SPOTLIGHT", "public"),
        ("Neuss", 51.198, 6.692, "STRIPMAP", "private"),
        ("Irvine", 33.670, -117.823, "SPOTLIGHT_FINE", "public"),
        ("Reykjavik", 64.147, -21.943, "SPOTLIGHT_EXTENDED_AREA", "public"),
    ]
    items = []
    for i, (title, lat, lon, mode, collection) in enumerate(spots):
        acquired = now - timedelta(days=3 + i * 11)
        bbox = _box(lat, lon, 0.08 if "SCAN" in mode else 0.035)
        item_id = f"00000000-0000-4000-8000-{i:012d}"
        items.append(
            {
                "id": item_id,
                "type": "Feature",
                "collection": collection,
                "stac_version": "1.0.0",
                "geometry": _poly(bbox),
                "bbox": bbox,
                "properties": {
                    "title": title,
                    "datetime": acquired.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "start_datetime": acquired.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "end_datetime": (acquired + timedelta(seconds=12)).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "sar:instrument_mode": mode,
                    "sar:frequency_band": "X",
                    "sar:polarizations": ["VV"],
                    "iceye:product_types": ["GRD", "QLK"]
                    + (["SLC"] if mode not in ("SCAN", "SCAN_WIDE") else []),
                    "iceye:synthetic": True,
                },
                "assets": {
                    "thumbnail": {
                        "href": f"/api/mock-assets/{item_id}/qlk.png",
                        "type": "image/png",
                        "roles": ["thumbnail"],
                    }
                },
            }
        )
    return items


def bbox_intersects(a: list[float], b: list[float]) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])
