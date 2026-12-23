"""API tests. They use the archive built by scripts/simulate_plant.py."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
DB = os.path.join(ROOT, "data", "historian.db")
pytestmark = pytest.mark.skipif(not os.path.exists(DB), reason="run scripts/simulate_plant.py first")

from fastapi.testclient import TestClient   # noqa: E402

TAG = "BLR.WTP1.P-102.Vibration"


@pytest.fixture(scope="module")
def client():
    os.environ["HISTORIAN_DB"] = DB
    from historian.api import app
    return TestClient(app)


def test_points_filter(client):
    items = client.get("/piwebapi/points", params={"nameFilter": "*Vibration"}).json()["Items"]
    assert len(items) == 3 and all(i["engunits"] == "mm/s" for i in items)


def test_current_value(client):
    body = client.get(f"/piwebapi/streams/{TAG}/value").json()
    # the snapshot is the last value the interface sent, so it can be a few seconds before midnight
    assert body["Timestamp"].startswith("2026-01-01T23:5") and body["UnitsAbbreviation"] == "mm/s"


def test_recorded_and_interpolated(client):
    rec = client.get(f"/piwebapi/streams/{TAG}/recorded", params={"startTime": "*-1h"}).json()["Items"]
    itp = client.get(f"/piwebapi/streams/{TAG}/interpolated",
                     params={"startTime": "*-1h", "interval": "5m"}).json()["Items"]
    assert len(rec) > 10 and len(itp) == 13


def test_summary(client):
    items = {i["Type"]: i["Value"] for i in
             client.get(f"/piwebapi/streams/{TAG}/summary", params={"startTime": "*-24h"}).json()["Items"]}
    assert items["Minimum"] <= items["Average"] <= items["Maximum"] and items["Maximum"] > 7


def test_af_and_event_frames(client):
    paths = [e["path"] for e in client.get("/piwebapi/elements").json()["Items"]]
    assert any(p.endswith("P-101") for p in paths)
    attrs = client.get("/piwebapi/elements/attributes",
                       params={"path": "Bengaluru Plant\\Water Treatment Unit 1\\P-102"}).json()["Items"]
    assert {a["name"] for a in attrs} == {"Temperature", "Discharge Pressure", "Flow", "Vibration"}
    frames = client.get("/piwebapi/eventframes").json()["Items"]
    names = [f["name"] for f in frames]
    assert names.count("High vibration P-102") == 2 and names.count("Pump trip P-103") == 1
    assert all(f["duration_s"] >= 60 for f in frames)


def test_unknown_tag_returns_404(client):
    assert client.get("/piwebapi/streams/NOPE/value").status_code == 404
