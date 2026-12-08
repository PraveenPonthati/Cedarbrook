"""The clinic clock: the machine's own clock, optionally calibrated against trusted internet time.

Safety rules (a bad clock can open or close the wrong booking days, so this is deliberately conservative):
- The system clock is always the base. Calibration only adds an in-memory offset; the OS clock is never changed.
- Only HTTPS sources (TLS-authenticated, so the time can't be faked on the network), read from the `Date` header
  of a HEAD request: nothing about the clinic or its patients is sent.
- At least two sources must agree within MAX_SPREAD_S, and the correction must be under MAX_OFFSET_S. Anything
  larger means a broken source or a badly wrong machine: it is logged and ignored, never applied.
- Small differences (< MIN_APPLY_S) are ignored, so the clock never jitters; failures (offline) keep the system clock.
- Off when CLINIC_TODAY pins the date (tests, demos) or TIME_SYNC=0.
"""
from __future__ import annotations

import logging
import os
import statistics
import threading
import time
import urllib.request
from datetime import datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

log = logging.getLogger("cedarbrook.clock")
IST = ZoneInfo("Asia/Kolkata")

DEFAULT_SOURCES = "https://www.google.com,https://www.cloudflare.com,https://www.microsoft.com"
MAX_OFFSET_S = 600.0   # never apply a correction bigger than 10 minutes
MAX_SPREAD_S = 5.0     # sources must agree with each other this closely
MIN_APPLY_S = 1.5      # Date headers have 1 s resolution: smaller differences are noise
RESYNC_S = 6 * 3600

_offset = 0.0
_status = {"source": "system", "offset_s": 0.0, "checked_at": None, "note": "system clock"}
_lock = threading.Lock()


def now() -> float:
    """Unix time in seconds, calibrated."""
    return time.time() + _offset


def now_ist() -> datetime:
    return datetime.fromtimestamp(now(), IST)


def status() -> dict:
    with _lock:
        return dict(_status)


def enabled() -> bool:
    return os.getenv("TIME_SYNC", "1").strip() not in ("0", "false", "no", "off") and not os.getenv("CLINIC_TODAY", "").strip()


def _sample(url: str, timeout: float = 3.0) -> float | None:
    """Offset (server - local) from one HTTPS source, or None."""
    if not url.lower().startswith("https://"):
        return None
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "clock-check"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            header = r.headers.get("Date")
    except Exception:
        return None
    t1 = time.time()
    if not header:
        return None
    try:
        remote = parsedate_to_datetime(header).timestamp() + 0.5  # the header is truncated to the second
    except Exception:
        return None
    return remote - (t0 + t1) / 2


def sync_once() -> dict:
    global _offset
    sources = [u.strip() for u in os.getenv("TIME_SYNC_SOURCES", DEFAULT_SOURCES).split(",") if u.strip()]
    samples = [s for s in (_sample(u) for u in sources) if s is not None]
    checked = time.time()
    with _lock:
        if len(samples) < 2:
            _status.update(checked_at=checked, note="offline or too few sources answered: using the system clock")
        elif max(samples) - min(samples) > MAX_SPREAD_S:
            _status.update(checked_at=checked, note="time sources disagree: ignored, using the system clock")
            log.warning("time sync: sources disagree (%s)", [round(s, 1) for s in samples])
        else:
            off = statistics.median(samples)
            if abs(off) > MAX_OFFSET_S:
                _status.update(checked_at=checked,
                               note=f"system clock is {off:+.0f}s off: too large to correct safely; fix the OS clock")
                log.warning("time sync: system clock off by %.0fs, not applied", off)
            else:
                _offset = off if abs(off) >= MIN_APPLY_S else 0.0
                _status.update(source="internet" if _offset else "system", offset_s=round(_offset, 2), checked_at=checked,
                               note="calibrated from internet time" if _offset else "system clock agrees with internet time")
        return dict(_status)


def start_background() -> None:
    """Calibrate now and every few hours, off the request path. Safe to call more than once."""
    if not enabled() or getattr(start_background, "_started", False):
        return
    start_background._started = True

    def loop() -> None:
        while True:
            try:
                sync_once()
            except Exception as exc:  # never let the clock thread take anything down
                log.warning("time sync failed: %s", type(exc).__name__)
            time.sleep(RESYNC_S)

    threading.Thread(target=loop, name="clock-sync", daemon=True).start()
