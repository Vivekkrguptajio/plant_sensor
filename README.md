# Plant Sensor Historian: AVEVA PI System Concepts in Python

A working, small-scale implementation of the main ideas behind the **AVEVA PI System (formerly OSIsoft PI)**, the time-series data historian used in power plants, factories, oil and gas and water utilities.

It simulates **24 hours of 1-second sensor data (1,036,800 readings)** from 3 pumps, stores it the way PI does (**exception reporting + swinging-door compression**), organises it in an **Asset Framework (AF)** style hierarchy, detects **event frames**, and serves it through a REST API modelled on the **PI Web API**.

> This is a learning project. It re-implements PI concepts from scratch; it does not use or include any AVEVA software.

## How it maps to the PI System

| PI System component | What it does in PI | In this project |
|---|---|---|
| PI Interface / Connector | Reads sensors, sends only meaningful changes (exception reporting) | `historian/data_reduction.py` → `exception_filter()` |
| PI Data Archive | Stores tags; compresses with the swinging door algorithm | `swinging_door()` + SQLite archive in `historian/archive.py` |
| PI Point (tag) attributes | `pointsource`, `zero`, `span`, `excdev`, `excmax`, `compdev`, `compmax`, `step` | `historian/points.py` |
| PI Asset Framework (AF) | Organises tags by equipment: elements, templates, attributes | `af_elements` / `af_attributes` tables: `Bengaluru Plant\Water Treatment Unit 1\P-101` |
| AF Analytics / Event Frames | Records time ranges of interest (alarms, trips, batches) | `historian/analytics.py` → high vibration and pump trip event frames |
| PI Web API | REST access: value, recorded, interpolated, summary | `historian/api.py` (FastAPI, Swagger docs at `/docs`) |
| PI time strings | `*`, `*-1h`, `*-8h` relative times | `historian/timeparse.py` |

## The plant

`Bengaluru Plant \ Water Treatment Unit 1` with 3 centrifugal pumps (`P-101`, `P-102`, `P-103`), each with 4 attributes: **Temperature (degC), Discharge Pressure (bar), Flow (m3/h), Vibration (mm/s)**, so **12 PI points** named like `BLR.WTP1.P-102.Vibration`.

Injected process events:
* **P-102 bearing wear:** three high-vibration episodes (4, 9 and 2 minutes) and one 30-second spike.
* **P-103 trip:** at 14:00 the pump stops for 20 minutes; flow and pressure fall to near zero.

## Results (from `python scripts/simulate_plant.py`)

| Stage | Values | vs raw |
|---|--:|--:|
| Raw 1-second readings (12 tags x 86,400) | 1,036,800 | - |
| After exception reporting (interface) | 591,685 | 42.9% fewer |
| After swinging-door compression (archive) | **21,081** | **97.97% fewer (49x smaller)** |

* Every tag kept between **97.85% and 98.11%** less data.
* Maximum difference between the stored (interpolated) trend and the raw readings: **1.79x to 1.97x CompDev** per tag, within the 2x CompDev worst case of exception + swinging door. Example: vibration is stored to within 0.2 mm/s using 2% of the readings.
* **3 event frames** found by the analyses, and the short events correctly ignored:

| Event frame | Start | End | Duration | Peak |
|---|---|---|--:|--:|
| High vibration P-102 | 03:12:36 | 03:15:24 | 168 s | 8.33 mm/s |
| High vibration P-102 | 11:30:30 | 11:38:31 | 481 s | 9.33 mm/s |
| Pump trip P-103 | 14:00:00 | 14:19:59 | 1,199 s | 0.0 m3/h |

The 2-minute episode at 19:45 never stayed above 7 mm/s for 60 seconds, and the 30-second spike at 15:06 was too short, so neither became an event frame.

![Raw vs compressed](reports/figures/raw_vs_compressed.png)

The grey line is 1,441 raw readings; the black line is the 33 values PI-style compression actually stored, and it still captures the high-vibration event.

![Reduction by tag](reports/figures/reduction_by_tag.png)

## Key concepts (interview notes)

**Exception reporting (ExcDev, ExcMax).** The interface sends a new reading only if it moved more than ExcDev from the last sent value, or if ExcMax seconds passed. When a reading passes, the one before it is sent too, so the start of a change is not lost. Rule of thumb: ExcDev = CompDev / 2.

**Compression (CompDev, CompMax), the swinging door.** From the last archived value, two "doors" (an upper and a lower slope, CompDev above and below) swing closed as new values arrive. While some straight line still fits within CompDev of every value, nothing is stored. When the doors open past parallel, the last held value is archived and becomes the new pivot. CompMax (default 8 hours) forces a value to be archived even if nothing changes.

**Snapshot vs archive.** The snapshot is the latest value received for a tag. It moves to the archive only if compression decides it is needed.

**Recorded vs interpolated vs summary.** Recorded = the values actually stored. Interpolated = values at fixed intervals, read off the straight lines between stored values. Summary = statistics over a time range; the average is **time-weighted** (area under the trend / duration), not a simple mean of stored values, because stored values are unevenly spaced.

**Asset Framework.** Engineers search by equipment ("P-102 vibration"), not by tag name. AF elements built from a template (here "Centrifugal Pump") get the same attributes, each pointing to a PI point.

**Event frames.** Named time ranges (start, end, element, peak), created by an analysis when a condition holds for a minimum time.

## API

```bash
uvicorn historian.api:app --reload
# open http://127.0.0.1:8000/docs for Swagger UI
```

| Request | Returns |
|---|---|
| `GET /piwebapi/points?nameFilter=*Vibration` | point configuration |
| `GET /piwebapi/streams/BLR.WTP1.P-102.Vibration/value` | snapshot value and units |
| `GET /piwebapi/streams/{tag}/recorded?startTime=*-1h&endTime=*` | archived values |
| `GET /piwebapi/streams/{tag}/interpolated?startTime=*-1h&interval=5m` | values every 5 minutes |
| `GET /piwebapi/streams/{tag}/summary?startTime=*-8h` | time-weighted average, min, max, range, count |
| `GET /piwebapi/elements` | AF hierarchy |
| `GET /piwebapi/elements/attributes?path=...\P-102` | an element's attributes with current values |
| `GET /piwebapi/eventframes` | detected event frames |

Example: flow of P-103 during the trip versus a normal hour:

```
GET /piwebapi/streams/BLR.WTP1.P-103.Flow/summary?startTime=2026-01-01T12:00:00Z&endTime=2026-01-01T13:00:00Z
-> Average 235.0 m3/h, Min 228.1, Max 239.98, 79 stored values
```

## How to run

```bash
pip install -r requirements.txt
python scripts/simulate_plant.py     # builds data/historian.db and reports/ (~2 s)
pytest -q                            # 16 tests: compression, exception, AF, event frames, API
uvicorn historian.api:app --reload   # start the API
```

## Project structure

```
plant-sensor-historian/
├── historian/
│   ├── points.py          # PI point attributes
│   ├── data_reduction.py  # exception reporting + swinging door compression
│   ├── archive.py         # SQLite archive, AF tables, event frames, value/recorded/interpolated/summary
│   ├── analytics.py       # event frame detection
│   ├── timeparse.py       # PI time strings (*, *-1h)
│   └── api.py             # PI Web API style REST endpoints (FastAPI)
├── scripts/simulate_plant.py
├── tests/                 # pytest unit and API tests
└── reports/               # results and figures
```

## Limitations

* Simulated data, not a real plant.
* Tags are addressed by name; the real PI Web API uses WebIds.
* Real PI adds buffering, security, digital states, PI Vision displays and much more; this project covers only the core data path.
