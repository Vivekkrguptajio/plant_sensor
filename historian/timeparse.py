"""
PI time strings.

Supports ISO 8601 ("2026-01-01T06:00:00Z") and PI relative time:
"*" (now), "*-1h", "*-30m", "*-2d", "*+10s".
In this simulator "now" means the latest archived timestamp.
"""
import re
from datetime import datetime, timezone

UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def to_epoch(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def to_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: str, now: float) -> float:
    text = text.strip()
    m = re.fullmatch(r"\*\s*(?:([+-])\s*(\d+(?:\.\d+)?)\s*([smhd]))?", text)
    if m:
        if not m.group(1):
            return now
        delta = float(m.group(2)) * UNITS[m.group(3)]
        return now - delta if m.group(1) == "-" else now + delta
    return to_epoch(text)


def parse_interval(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([smhd])", text.strip())
    if not m:
        raise ValueError(f"Bad interval '{text}', use e.g. 30s, 5m, 1h")
    return float(m.group(1)) * UNITS[m.group(2)]
