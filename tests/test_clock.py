"""The clinic clock only takes small, agreed corrections from HTTPS time sources (no network: _sample is faked)."""
from backend import clock


def _run(monkeypatch, samples):
    it = iter(samples)
    monkeypatch.setattr(clock, "_sample", lambda url, timeout=3.0: next(it, None))
    monkeypatch.setattr(clock, "_offset", 0.0)
    monkeypatch.setenv("TIME_SYNC_SOURCES", "https://a,https://b,https://c")
    return clock.sync_once()


def test_small_agreed_offset_is_applied(monkeypatch):
    st = _run(monkeypatch, [30.2, 30.6, 29.9])
    assert st["source"] == "internet" and abs(clock._offset - 30.2) < 0.01


def test_tiny_offset_is_ignored(monkeypatch):
    _run(monkeypatch, [0.4, 0.9, 0.6])
    assert clock._offset == 0.0


def test_huge_offset_is_refused(monkeypatch):
    st = _run(monkeypatch, [3600.0, 3600.5, 3599.8])
    assert clock._offset == 0.0 and "too large" in st["note"]


def test_disagreeing_sources_are_refused(monkeypatch):
    _run(monkeypatch, [10.0, 200.0, 12.0])
    assert clock._offset == 0.0


def test_offline_keeps_system_clock(monkeypatch):
    st = _run(monkeypatch, [None, None, None])
    assert clock._offset == 0.0 and "system clock" in st["note"]


def test_only_https_is_sampled():
    assert clock._sample("http://example.com") is None


def test_pinned_date_disables_sync(monkeypatch):
    monkeypatch.setenv("CLINIC_TODAY", "2026-11-16")
    assert not clock.enabled()
