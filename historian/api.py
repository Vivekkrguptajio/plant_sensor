"""
REST API modelled on the AVEVA PI Web API.

Run:   uvicorn historian.api:app --reload
Docs:  http://127.0.0.1:8000/docs   (Swagger UI)

Endpoints (tags are addressed by name instead of PI WebIds to keep it simple)
  GET /piwebapi/points?nameFilter=*Vibration*
  GET /piwebapi/streams/{tag}/value
  GET /piwebapi/streams/{tag}/recorded?startTime=*-1h&endTime=*
  GET /piwebapi/streams/{tag}/interpolated?startTime=*-1h&endTime=*&interval=5m
  GET /piwebapi/streams/{tag}/summary?startTime=*-8h&endTime=*
  GET /piwebapi/elements
  GET /piwebapi/elements/attributes?path=...
  GET /piwebapi/eventframes
"""
import os

from fastapi import FastAPI, HTTPException, Query

from .archive import Archive
from .timeparse import parse_interval, parse_time, to_iso

DB_PATH = os.environ.get("HISTORIAN_DB", os.path.join(os.path.dirname(__file__), "..", "data", "historian.db"))

app = FastAPI(title="Plant Sensor Historian", description="PI Web API style access to a PI-like archive",
              version="1.0")
archive = Archive(DB_PATH)


def _now(tag: str) -> float:
    snap = archive.value(tag)
    if snap is None:
        raise HTTPException(404, f"No data for tag '{tag}'")
    return snap[0]


def _check(tag: str):
    if archive.point(tag) is None:
        raise HTTPException(404, f"PI point '{tag}' not found")


def _items(rows):
    return {"Items": [{"Timestamp": to_iso(t), "Value": v} for t, v in rows]}


@app.get("/piwebapi/points")
def points(nameFilter: str = "*"):
    return {"Items": archive.points(nameFilter)}


@app.get("/piwebapi/streams/{tag}/value")
def value(tag: str):
    _check(tag)
    t, v = archive.value(tag)
    return {"Timestamp": to_iso(t), "Value": v, "UnitsAbbreviation": archive.point(tag)["engunits"]}


@app.get("/piwebapi/streams/{tag}/recorded")
def recorded(tag: str, startTime: str = "*-1h", endTime: str = "*", maxCount: int = Query(1000, le=150000)):
    _check(tag)
    now = _now(tag)
    rows = archive.recorded(tag, parse_time(startTime, now), parse_time(endTime, now))
    return _items(rows[:maxCount])


@app.get("/piwebapi/streams/{tag}/interpolated")
def interpolated(tag: str, startTime: str = "*-1h", endTime: str = "*", interval: str = "5m"):
    _check(tag)
    now = _now(tag)
    try:
        step = parse_interval(interval)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _items(archive.interpolated(tag, parse_time(startTime, now), parse_time(endTime, now), step))


@app.get("/piwebapi/streams/{tag}/summary")
def summary(tag: str, startTime: str = "*-8h", endTime: str = "*"):
    _check(tag)
    now = _now(tag)
    start, end = parse_time(startTime, now), parse_time(endTime, now)
    if end <= start:
        raise HTTPException(400, "endTime must be after startTime")
    s = archive.summary(tag, start, end)
    return {"Items": [{"Type": k, "Value": v} for k, v in s.items()],
            "StartTime": to_iso(start), "EndTime": to_iso(end)}


@app.get("/piwebapi/elements")
def elements():
    return {"Items": archive.elements()}


@app.get("/piwebapi/elements/attributes")
def element_attributes(path: str):
    attrs = archive.attributes(path)
    if not attrs:
        raise HTTPException(404, f"Element '{path}' not found or has no attributes")
    for a in attrs:
        a["timestamp"] = to_iso(a["timestamp"]) if a["timestamp"] else None
    return {"Items": attrs}


@app.get("/piwebapi/eventframes")
def eventframes():
    items = archive.event_frames()
    for e in items:
        e["duration_s"] = round(e["end_t"] - e["start_t"])
        e["start"], e["end"] = to_iso(e.pop("start_t")), to_iso(e.pop("end_t"))
    return {"Items": items}
