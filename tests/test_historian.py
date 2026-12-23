import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from historian.analytics import detect_excursions                      # noqa: E402
from historian.archive import Archive                                   # noqa: E402
from historian.data_reduction import exception_filter, max_abs_error, swinging_door  # noqa: E402
from historian.points import PIPoint                                    # noqa: E402
from historian.timeparse import parse_interval, parse_time             # noqa: E402


def noisy_signal(n=20000, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=float)
    v = 50 + 3 * np.sin(t / 2000) + np.cumsum(rng.normal(0, 0.01, n)) + rng.normal(0, 0.05, n)
    return list(zip(t.tolist(), np.round(v, 2).tolist()))


def test_exception_drops_values_inside_deadband():
    raw = [(0, 10.0), (1, 10.1), (2, 10.2), (3, 11.0), (4, 11.05)]
    sent = exception_filter(raw, excdev=0.5, excmax=600)
    assert sent == [(0, 10.0), (2, 10.2), (3, 11.0)]   # previous value (2) is sent with the exception


def test_exception_sends_after_excmax_even_without_change():
    raw = [(t, 5.0) for t in range(0, 1300)]
    sent = exception_filter(raw, excdev=0.5, excmax=600)
    assert [t for t, _ in sent] == [0, 599, 600, 1199, 1200]


def test_swinging_door_keeps_a_straight_line_as_two_points():
    raw = [(t, 2.0 * t + 1) for t in range(1000)]
    assert swinging_door(raw, compdev=0.1) == [raw[0], raw[-1]]


def test_swinging_door_error_is_bounded():
    raw = noisy_signal()
    archived = swinging_door(raw, compdev=0.2)
    assert len(archived) < len(raw) * 0.2
    assert max_abs_error(raw, archived) <= 2 * 0.2 + 1e-9   # classic swinging-door worst case


def test_compmax_forces_an_archive_value():
    raw = [(t, 1.0) for t in range(0, 30001)]
    archived = swinging_door(raw, compdev=0.5, compmax=28800)
    assert len(archived) == 3


def test_event_frame_needs_minimum_duration():
    raw = [(t, 9.0 if 100 <= t < 130 or 500 <= t < 600 else 3.0) for t in range(1000)]
    events = detect_excursions(raw, limit=7.0, min_duration=60)
    assert len(events) == 1 and events[0]["start_t"] == 500 and events[0]["end_t"] == 599


def test_trip_detection_below_limit():
    raw = [(t, 0.4 if 200 <= t < 500 else 240.0) for t in range(1000)]
    events = detect_excursions(raw, limit=5.0, min_duration=60, below=True)
    assert len(events) == 1 and events[0]["max_value"] == 0.4


def test_pi_time_strings():
    now = 100000.0
    assert parse_time("*", now) == now
    assert parse_time("*-1h", now) == now - 3600
    assert parse_time("*-30m", now) == now - 1800
    assert parse_interval("5m") == 300
    with pytest.raises(ValueError):
        parse_interval("five minutes")


@pytest.fixture
def archive(tmp_path):
    arc = Archive(str(tmp_path / "test.db"))
    arc.add_point(PIPoint(tag="T1", descriptor="test", engunits="degC"))
    arc.write_values("T1", [(0, 10.0), (100, 20.0), (200, 10.0)])
    return arc


def test_interpolated_values_are_linear(archive):
    assert archive.interpolated("T1", 0, 200, 50) == [(0.0, 10.0), (50.0, 15.0), (100.0, 20.0),
                                                       (150.0, 15.0), (200.0, 10.0)]


def test_summary_is_time_weighted(archive):
    s = archive.summary("T1", 0, 200)
    assert s["Average"] == 15.0 and s["Minimum"] == 10.0 and s["Maximum"] == 20.0 and s["Count"] == 3
