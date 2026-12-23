"""
Simulate 24 hours of 1-second sensor data for a water treatment plant,
push it through PI-style exception reporting and swinging-door compression,
store it in the archive, build the AF hierarchy, detect event frames, and
write the results to reports/.

Run:  python scripts/simulate_plant.py
"""
import json
import os
import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from historian.analytics import detect_excursions          # noqa: E402
from historian.archive import Archive                       # noqa: E402
from historian.data_reduction import (exception_filter, max_abs_error,  # noqa: E402
                                      swinging_door)
from historian.points import PIPoint                         # noqa: E402
from historian.timeparse import to_epoch, to_iso             # noqa: E402

DB = os.path.join(ROOT, "data", "historian.db")
REPORTS = os.path.join(ROOT, "reports")
START = to_epoch("2026-01-01T00:00:00Z")
SECONDS = 24 * 3600
PLANT = "Bengaluru Plant\\Water Treatment Unit 1"
PUMPS = ["P-101", "P-102", "P-103"]
VIBRATION_LIMIT = 7.0      # mm/s, alarm limit for the high-vibration event frame
TRIP_FLOW = 5.0            # m3/h, flow below this for 60 s or more = pump trip event frame
rng = np.random.default_rng(7)

# PI point settings per attribute (rule of thumb: ExcDev = CompDev / 2)
ATTRIBUTES = {
    #  name                  units   zero span  compdev  base  daily  walk   noise  decimals
    "Temperature":          ("degC",  0,  150,  0.20,    42.0,  3.0,  0.010, 0.08,  2),
    "Discharge Pressure":   ("bar",   0,   20,  0.05,     6.5,  0.4,  0.002, 0.02,  3),
    "Flow":                 ("m3/h",  0,  500,  1.00,   240.0, 35.0,  0.050, 0.40,  1),
    "Vibration":            ("mm/s",  0,   20,  0.10,     2.8,  0.3,  0.004, 0.04,  2),
}


def simulate(pump_index: int, attr: str, t: np.ndarray) -> np.ndarray:
    units, zero, span, compdev, base, daily, walk, noise, dec = ATTRIBUTES[attr]
    phase = pump_index * 0.7
    v = (base + daily * np.sin(2 * np.pi * t / SECONDS - np.pi / 2 + phase)
         + np.cumsum(rng.normal(0, walk, len(t))) + rng.normal(0, noise, len(t)))
    pump = PUMPS[pump_index]
    if pump == "P-102" and attr == "Vibration":
        # bearing wear: three high-vibration episodes of different lengths
        for start_h, minutes, height in [(3.2, 4, 5.5), (11.5, 9, 6.2), (19.75, 2, 4.9)]:
            s, e = int(start_h * 3600), int(start_h * 3600 + minutes * 60)
            ramp = np.minimum(1, np.minimum(np.arange(e - s) / 45, (e - s - np.arange(e - s)) / 45))
            v[s:e] += height * ramp
        v[int(15.1 * 3600): int(15.1 * 3600) + 30] += 5.0      # 30 s spike: too short for an event
    if pump == "P-103":
        # pump trip at 14:00 for 20 minutes: flow and pressure drop, temperature drifts
        s, e = 14 * 3600, 14 * 3600 + 20 * 60
        if attr == "Flow":
            v[s:e] = rng.normal(0.5, 0.2, e - s)
        if attr == "Discharge Pressure":
            v[s:e] = rng.normal(0.3, 0.02, e - s)
    return np.round(np.clip(v, zero, zero + span), dec)


def main():
    os.makedirs(os.path.join(REPORTS, "figures"), exist_ok=True)
    if os.path.exists(DB):
        os.remove(DB)
    arc = Archive(DB)
    t = START + np.arange(SECONDS, dtype=float)

    stats, example = [], None
    t0 = time.time()
    arc.add_element("Bengaluru Plant", "Site")
    arc.add_element(PLANT, "Process Unit")
    for i, pump in enumerate(PUMPS):
        element = f"{PLANT}\\{pump}"
        arc.add_element(element, "Centrifugal Pump")
        for attr, (units, zero, span, compdev, *_rest) in ATTRIBUTES.items():
            tag = f"BLR.WTP1.{pump}.{attr.replace(' ', '')}"
            p = PIPoint(tag=tag, descriptor=f"{pump} {attr}", engunits=units, zero=zero, span=span,
                        excdev=compdev / 2, excmax=600, compdev=compdev, compmax=28800)
            arc.add_point(p)
            arc.add_attribute(element, attr, tag)

            raw_v = simulate(i, attr, t)
            raw = list(zip(t.tolist(), raw_v.tolist()))
            sent = exception_filter(raw, p.excdev, p.excmax)          # interface -> server
            archived = swinging_door(sent, p.compdev, p.compmax)      # snapshot -> archive
            arc.write_values(tag, archived)

            stats.append({"tag": tag, "units": units, "excdev": p.excdev, "compdev": p.compdev,
                          "raw_values": len(raw), "after_exception": len(sent), "archived": len(archived),
                          "reduction_pct": round(100 * (1 - len(archived) / len(raw)), 2),
                          "max_error": round(max_abs_error(raw, archived), 4),
                          "max_error_in_compdev": round(max_abs_error(raw, archived) / p.compdev, 2)})

            if attr == "Flow":
                for ev in detect_excursions(raw, TRIP_FLOW, min_duration=60, below=True):
                    arc.add_event_frame(f"Pump trip {pump}", element, tag,
                                        ev["start_t"], ev["end_t"], ev["max_value"])
            if attr == "Vibration":
                for ev in detect_excursions(raw, VIBRATION_LIMIT, min_duration=60):
                    arc.add_event_frame(f"High vibration {pump}", element, tag,
                                        ev["start_t"], ev["end_t"], ev["max_value"])
                if pump == "P-102":
                    example = (raw, sent, archived, tag)
    arc.commit()
    secs = time.time() - t0

    total_raw = sum(s["raw_values"] for s in stats)
    total_arc = sum(s["archived"] for s in stats)
    frames = arc.event_frames()
    summary = {
        "simulated_hours": 24, "tags": len(stats), "assets": len(PUMPS),
        "raw_values": total_raw, "after_exception": sum(s["after_exception"] for s in stats),
        "archived_values": total_arc,
        "storage_reduction_pct": round(100 * (1 - total_arc / total_raw), 2),
        "compression_ratio": round(total_raw / total_arc, 1),
        "max_error_in_compdev_units": round(max(s["max_error"] / s["compdev"] for s in stats), 2),
        "event_frames": [{"name": f["name"], "start": to_iso(f["start_t"]),
                          "end": to_iso(f["end_t"]), "duration_s": round(f["end_t"] - f["start_t"]),
                          "peak_value": f["max_value"]} for f in frames],
        "processing_seconds": round(secs, 1),
    }
    with open(os.path.join(REPORTS, "compression_by_tag.json"), "w") as f:
        json.dump(stats, f, indent=2)
    with open(os.path.join(REPORTS, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))
    for s in stats:
        print(f'{s["tag"]:34s} raw {s["raw_values"]:6d} -> exc {s["after_exception"]:6d} -> arc {s["archived"]:5d} '
              f'({s["reduction_pct"]:5.2f}% less)  max err {s["max_error"]} (compdev {s["compdev"]})')

    # ---------- figures ----------
    raw, sent, archived, tag = example
    r, a = np.asarray(raw), np.asarray(archived)
    w0, w1 = START + 11.4 * 3600, START + 11.8 * 3600
    rm, am = (r[:, 0] >= w0) & (r[:, 0] <= w1), (a[:, 0] >= w0) & (a[:, 0] <= w1)
    hours = lambda x: (x - START) / 3600  # noqa: E731
    plt.figure(figsize=(8, 4))
    plt.plot(hours(r[rm, 0]), r[rm, 1], lw=0.6, color="0.6", label=f"raw 1 s readings ({rm.sum()})")
    plt.plot(hours(a[am, 0]), a[am, 1], "o-", ms=3, lw=1.2, color="k", label=f"archived values ({am.sum()})")
    plt.axhline(VIBRATION_LIMIT, ls="--", color="k", lw=0.8, label="7 mm/s limit")
    plt.xlabel("Hour of day"); plt.ylabel("Vibration (mm/s)")
    plt.title(f"{tag}: raw vs compressed (swinging door)"); plt.legend(fontsize=8); plt.tight_layout()
    plt.savefig(os.path.join(REPORTS, "figures", "raw_vs_compressed.png"), dpi=130); plt.close()

    plt.figure(figsize=(8, 4))
    names = [s["tag"].replace("BLR.WTP1.", "") for s in stats]
    plt.barh(names, [s["reduction_pct"] for s in stats], color="0.3")
    plt.xlabel("Storage saved vs raw 1 s data (%)"); plt.xlim(0, 100)
    plt.title("Exception + compression by tag"); plt.tight_layout()
    plt.savefig(os.path.join(REPORTS, "figures", "reduction_by_tag.png"), dpi=130); plt.close()


if __name__ == "__main__":
    main()
