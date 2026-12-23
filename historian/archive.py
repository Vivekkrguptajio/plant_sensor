"""
A small PI-style data archive on SQLite.

Tables
  points        - PI point (tag) configuration
  archive       - compressed values: (tag, time, value)
  af_elements   - Asset Framework hierarchy (Plant > Unit > Equipment)
  af_attributes - element attributes, each referencing a PI point
  event_frames  - time ranges of interest found by analyses (e.g. high vibration)

Data calls mirror the PI Web API stream methods:
  value()         current value (snapshot)
  recorded()      archived values in a time range
  interpolated()  evenly spaced values, linearly interpolated
  summary()       time-weighted average, min, max, count
"""
import sqlite3
from typing import Dict, List, Optional

import numpy as np

from .points import PIPoint

SCHEMA = """
CREATE TABLE IF NOT EXISTS points (
    tag TEXT PRIMARY KEY, descriptor TEXT, engunits TEXT, pointsource TEXT,
    zero REAL, span REAL, excdev REAL, excmax INTEGER, compdev REAL, compmax INTEGER, step INTEGER
);
CREATE TABLE IF NOT EXISTS archive (
    tag TEXT NOT NULL REFERENCES points(tag), t REAL NOT NULL, value REAL NOT NULL,
    PRIMARY KEY (tag, t)
);
CREATE TABLE IF NOT EXISTS af_elements (
    path TEXT PRIMARY KEY, name TEXT, template TEXT, parent_path TEXT
);
CREATE TABLE IF NOT EXISTS af_attributes (
    element_path TEXT REFERENCES af_elements(path), name TEXT, tag TEXT REFERENCES points(tag),
    PRIMARY KEY (element_path, name)
);
CREATE TABLE IF NOT EXISTS event_frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, element_path TEXT, tag TEXT,
    start_t REAL, end_t REAL, max_value REAL
);
"""


class Archive:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(SCHEMA)

    # ---------- configuration ----------
    def add_point(self, p: PIPoint):
        d = p.as_dict()
        self.conn.execute(f"INSERT OR REPLACE INTO points ({','.join(d)}) VALUES ({','.join('?' * len(d))})",
                          list(d.values()))

    def points(self, name_filter: str = "*") -> List[Dict]:
        like = name_filter.replace("*", "%")
        cur = self.conn.execute("SELECT * FROM points WHERE tag LIKE ? ORDER BY tag", (like,))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def point(self, tag: str) -> Optional[Dict]:
        rows = self.points(tag)
        return rows[0] if rows else None

    # ---------- writing ----------
    def write_values(self, tag: str, values):
        self.conn.executemany("INSERT OR REPLACE INTO archive (tag, t, value) VALUES (?, ?, ?)",
                              [(tag, float(t), float(v)) for t, v in values])
        self.conn.commit()

    # ---------- reading (PI Web API style) ----------
    def value(self, tag: str):
        return self.conn.execute("SELECT t, value FROM archive WHERE tag = ? ORDER BY t DESC LIMIT 1",
                                 (tag,)).fetchone()

    def recorded(self, tag: str, start: float, end: float):
        return self.conn.execute("SELECT t, value FROM archive WHERE tag = ? AND t BETWEEN ? AND ? ORDER BY t",
                                 (tag, start, end)).fetchall()

    def _window(self, tag: str, start: float, end: float):
        """Recorded values plus the values just outside the range, so edges can be interpolated."""
        before = self.conn.execute("SELECT t, value FROM archive WHERE tag = ? AND t < ? ORDER BY t DESC LIMIT 1",
                                   (tag, start)).fetchall()
        after = self.conn.execute("SELECT t, value FROM archive WHERE tag = ? AND t > ? ORDER BY t LIMIT 1",
                                  (tag, end)).fetchall()
        return before + self.recorded(tag, start, end) + after

    def interpolated(self, tag: str, start: float, end: float, interval: float):
        rows = self._window(tag, start, end)
        if not rows:
            return []
        a = np.asarray(rows, dtype=float)
        n = int(np.floor((end - start) / interval + 1e-6))   # include endTime when it falls on the grid
        times = start + interval * np.arange(n + 1)
        return list(zip(times.tolist(), np.interp(times, a[:, 0], a[:, 1]).round(4).tolist()))

    def summary(self, tag: str, start: float, end: float) -> Dict:
        rows = self._window(tag, start, end)
        if not rows:
            return {}
        a = np.asarray(rows, dtype=float)
        # clip the series to [start, end] using interpolated edge values
        inner = a[(a[:, 0] > start) & (a[:, 0] < end)]
        edges = np.interp([start, end], a[:, 0], a[:, 1])
        series = np.vstack([[start, edges[0]], inner, [end, edges[1]]])
        # time-weighted average = area under the line / duration (PI's default average)
        area = np.trapezoid(series[:, 1], series[:, 0])
        return {
            "Average": round(float(area / (end - start)), 4),
            "Minimum": round(float(series[:, 1].min()), 4),
            "Maximum": round(float(series[:, 1].max()), 4),
            "Range": round(float(series[:, 1].max() - series[:, 1].min()), 4),
            "Count": int(len(self.recorded(tag, start, end))),
        }

    def count(self, tag: Optional[str] = None) -> int:
        if tag:
            return self.conn.execute("SELECT COUNT(*) FROM archive WHERE tag = ?", (tag,)).fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM archive").fetchone()[0]

    # ---------- Asset Framework ----------
    def add_element(self, path: str, template: str = ""):
        name = path.rsplit("\\", 1)[-1]
        parent = path.rsplit("\\", 1)[0] if "\\" in path else None
        self.conn.execute("INSERT OR REPLACE INTO af_elements VALUES (?, ?, ?, ?)", (path, name, template, parent))

    def add_attribute(self, element_path: str, name: str, tag: str):
        self.conn.execute("INSERT OR REPLACE INTO af_attributes VALUES (?, ?, ?)", (element_path, name, tag))

    def elements(self) -> List[Dict]:
        cur = self.conn.execute("SELECT path, name, template, parent_path FROM af_elements ORDER BY path")
        return [dict(zip(["path", "name", "template", "parent"], r)) for r in cur.fetchall()]

    def attributes(self, element_path: str) -> List[Dict]:
        out = []
        for name, tag in self.conn.execute("SELECT name, tag FROM af_attributes WHERE element_path = ? ORDER BY name",
                                           (element_path,)).fetchall():
            snap = self.value(tag)
            unit = self.point(tag)["engunits"]
            out.append({"name": name, "tag": tag, "units": unit,
                        "timestamp": snap[0] if snap else None, "value": snap[1] if snap else None})
        return out

    # ---------- Event frames ----------
    def add_event_frame(self, name, element_path, tag, start_t, end_t, max_value):
        self.conn.execute("INSERT INTO event_frames (name, element_path, tag, start_t, end_t, max_value) "
                          "VALUES (?, ?, ?, ?, ?, ?)", (name, element_path, tag, start_t, end_t, max_value))
        self.conn.commit()

    def event_frames(self) -> List[Dict]:
        cur = self.conn.execute("SELECT id, name, element_path, tag, start_t, end_t, max_value "
                                "FROM event_frames ORDER BY start_t")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def commit(self):
        self.conn.commit()
