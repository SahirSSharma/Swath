import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from swath_observatory import app as module


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SWATH_NOTEBOOK_DIR", str(tmp_path / "notebook"))
    return TestClient(module.app)


def test_context_filters_and_event_dates(client):
    result = client.get("/api/events", params={"region":"ladakh", "through":"2020-06-16"}).json()
    ids = {e["id"] for e in result["events"]}
    assert "galwan-2020" in ids
    assert "pact-2024" not in ids
    assert "siachen-1984" not in ids
    result = client.get("/api/events", params={"region":"ladakh", "category":"politics", "q":"patrolling"}).json()
    assert [e["id"] for e in result["events"]] == ["pact-2024"]
    assert client.get("/api/events", params={"q":"not-a-matching-word"}).json()["events"] == []


def test_glacier_selection_respects_observation_dates(client, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DATA", tmp_path)
    features = [{"type":"Feature", "geometry":None, "properties":{"glac_id":"G1", "src_date":d}}
                for d in ["2001-01-01", "2010-01-01", "2020-01-01"]]
    (tmp_path / "glaciers-siachen.geojson").write_text(json.dumps({"features":features, "meta":{}}))
    response = client.get("/api/glaciers/siachen?through=2015-12-31").json()
    assert len(response["features"]) == 1
    assert response["features"][0]["properties"]["src_date"] == "2010-01-01"
    assert client.get("/api/glaciers/siachen?through=1999-01-01").json()["features"] == []


def test_notes_persist_and_reject_untraceable_claims(client):
    note = {"region":"siachen", "title":"Seasonal comparison", "text":"Snow differences need an alternative explanation.",
            "kind":"reported", "confidence":"low", "observed_date":"2020-10-01"}
    assert client.post("/api/notes", json=note).status_code == 422
    note["source_url"] = "https://science.nasa.gov/"
    assert client.post("/api/notes", json=note).status_code == 201
    assert client.get("/api/notes?region=siachen").json()["notes"][0]["title"] == note["title"]
    assert client.get("/api/notes?region=ladakh").json()["notes"] == []
    note["event_ids"] = ["pact-2024"]
    assert client.post("/api/notes", json=note).status_code == 422
    note["event_ids"] = []
    note["source_url"] = "javascript:alert(1)"
    assert client.post("/api/notes", json=note).status_code == 422
    note["source_url"] = "https://science.nasa.gov/"
    note["observed_date"] = "2026-01-01"
    assert client.post("/api/notes", json=note).status_code == 422


def test_scenario_baseline_envelope_and_validation(client):
    result = client.get("/api/scenario?rate=-1&spread=0.5&years=10").json()
    assert result["series"][0] == {"year":0, "low":100, "central":100, "high":100}
    assert result["series"][-1]["central"] == round(100 * .99**10, 2)
    assert all(p["low"] <= p["central"] <= p["high"] for p in result["series"])
    assert result["kind"] == "illustrative_sensitivity"
    for query in ["rate=nan", "rate=100", "spread=-1", "years=0"]:
        assert client.get("/api/scenario?"+query).status_code == 422


def test_export_preserves_filter_and_provenance(client):
    response = client.get("/api/export?region=ladakh&through=2020-12-31&category=military")
    assert response.status_code == 200
    data = response.json()
    assert all(e["date"] <= "2020-12-31" and e["category"] == "military" for e in data["events"])
    assert all(s["datetime"][:10] <= "2020-12-31" for s in data["scenes"])
    assert data["events"][0]["sources"][0]["url"].startswith("https://")
    assert "attachment" in response.headers["content-disposition"]
    scenes = module.scenes_for("ladakh")
    comparison = client.get("/api/export", params={"region":"ladakh", "through":"2020-12-31", "view":"compare",
                                                  "before":scenes[0]["id"], "after":scenes[-1]["id"]}).json()
    assert comparison["comparison"]["after"]["year"] == 2024
    projected = client.get("/api/export?view=scenarios&rate=-1&spread=0&years=5").json()
    assert projected["scenario"]["series"][-1]["central"] == round(100 * .99**5, 2)


def test_evidence_integrity_and_assets(client):
    events = module.read_json(module.DATA / "events.json")
    assert len({e["id"] for e in events}) == len(events)
    ids = {e["id"] for e in events}
    for e in events:
        assert e["sources"] and set(e["related"]) <= ids
        date.fromisoformat(e["date"])
        assert e["caveat"]
    from PIL import Image
    for region in module.REGIONS:
        scenes = module.scenes_for(region)
        assert len(scenes) == 3
        for scene in scenes:
            assert scene["coverage_percent"] > 90
            assert {t["datetime"][:10] for t in scene["tiles"]} == {scene["datetime"][:10]}
            with Image.open(module.DATA / scene["preview"].split("/")[-1]) as image:
                assert image.width == 1000 and image.mode == "RGBA"
        inventory = module.read_json(module.DATA / f"glaciers-{region}.geojson")
        assert inventory["meta"]["matched"] <= inventory["meta"]["request_limit"]
        assert all("1900" <= f["properties"]["src_date"][:4] <= "2024" for f in inventory["features"])
    assert client.get("/api/regions/unknown").status_code == 404
    assert client.get("/").status_code == 200
