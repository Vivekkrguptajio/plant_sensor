"""
Data reduction the way the AVEVA PI System does it.

PI stores only the values that matter, in two stages:

1. Exception reporting (done by the PI interface / connector, near the sensor)
   A new reading is sent to the server only if it differs from the last sent
   value by more than ExcDev, or if ExcMax seconds have passed. When a value
   passes, the previous reading is sent too, so the shape of a change is kept.

2. Compression (done by the PI Data Archive, using the "swinging door" method)
   Snapshot values are archived only when a straight line from the last
   archived value can no longer pass within CompDev of every value since then,
   or when CompMax seconds have passed.

Values are (timestamp_seconds, value) tuples sorted by time.
"""
from math import inf
from typing import List, Sequence, Tuple

import numpy as np

Point = Tuple[float, float]


def exception_filter(points: Sequence[Point], excdev: float, excmax: float) -> List[Point]:
    """PI exception reporting: drop readings that are inside the ExcDev deadband."""
    if not points:
        return []
    sent = [points[0]]
    last_sent = points[0]
    previous = points[0]
    for t, v in points[1:]:
        if abs(v - last_sent[1]) > excdev or (t - last_sent[0]) >= excmax:
            # PI also sends the reading just before the exception (if not already sent)
            if previous != sent[-1] and previous[0] > last_sent[0]:
                sent.append(previous)
            sent.append((t, v))
            last_sent = (t, v)
        previous = (t, v)
    return sent


def swinging_door(points: Sequence[Point], compdev: float, compmax: float = inf) -> List[Point]:
    """PI Data Archive compression (swinging door trending)."""
    if len(points) <= 2:
        return list(points)
    archived = [points[0]]
    a_t, a_v = points[0]
    upper, lower = inf, -inf          # the two "doors" (slopes) from the archived point
    held = points[0]                  # the current snapshot, not yet archived
    for t, v in points[1:]:
        dt = t - a_t
        new_upper = min(upper, (v + compdev - a_v) / dt)
        new_lower = max(lower, (v - compdev - a_v) / dt)
        if new_lower > new_upper or dt > compmax:
            # The doors have opened past parallel: archive the held snapshot
            archived.append(held)
            a_t, a_v = held
            dt = t - a_t
            upper = (v + compdev - a_v) / dt
            lower = (v - compdev - a_v) / dt
        else:
            upper, lower = new_upper, new_lower
        held = (t, v)
    archived.append(held)              # the latest snapshot is always kept
    return archived


def reconstruct(archived: Sequence[Point], times: np.ndarray) -> np.ndarray:
    """Linear interpolation between archived values (how PI returns interpolated data)."""
    a = np.asarray(archived, dtype=float)
    return np.interp(times, a[:, 0], a[:, 1])


def max_abs_error(raw: Sequence[Point], archived: Sequence[Point]) -> float:
    r = np.asarray(raw, dtype=float)
    return float(np.max(np.abs(reconstruct(archived, r[:, 0]) - r[:, 1])))
