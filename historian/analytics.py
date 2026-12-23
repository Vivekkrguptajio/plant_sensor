"""
AF Analytics style event detection.

Creates an event frame whenever a value stays above a limit (or below it, with
below=True) for at least `min_duration` seconds, e.g. "pump vibration above
7 mm/s for 60 s or more" or "flow below 5 m3/h for 60 s or more" (pump trip).
Works on the raw 1-second readings, like an analysis that runs on every new value.
"""
from typing import List, Sequence, Tuple

Point = Tuple[float, float]


def detect_excursions(points: Sequence[Point], limit: float, min_duration: float,
                      below: bool = False) -> List[dict]:
    events, start, peak = [], None, None
    for t, v in points:
        if (v < limit) if below else (v > limit):
            if start is None:
                start, peak = t, v
            peak = min(peak, v) if below else max(peak, v)
            last_t = t
        elif start is not None:
            if last_t - start >= min_duration:
                events.append({"start_t": start, "end_t": last_t, "max_value": peak})
            start = None
    if start is not None and last_t - start >= min_duration:
        events.append({"start_t": start, "end_t": last_t, "max_value": peak})
    return events
