"""Geocode — place name -> bounding box."""
from __future__ import annotations

import pytest

from geocode import bbox_for_place


def test_builtin_metro_resolves_offline():
    box = bbox_for_place("Austin")
    assert box == (-97.95, 30.10, -97.55, 30.52)


def test_case_and_whitespace_insensitive():
    assert bbox_for_place("  austin  ") == bbox_for_place("AUSTIN")


def test_empty_place_raises():
    with pytest.raises(ValueError):
        bbox_for_place("")


def test_nominatim_path_resolves_and_caches(tmp_path, monkeypatch):
    import geocode

    monkeypatch.setattr(geocode, "_CACHE_PATH", str(tmp_path / "cache.json"))

    class _Resp:
        status_code = 200

        def json(self):
            # Nominatim order: [south, north, west, east]
            return [{"boundingbox": ["30.0", "30.5", "-97.9", "-97.5"],
                     "display_name": "Somewhere"}]

    calls = []
    def _get(url, params=None, headers=None, timeout=None):
        calls.append(params["q"])
        return _Resp()

    monkeypatch.setattr(geocode.httpx, "get", _get)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)

    box = geocode.bbox_for_place("somewhereville, usa")
    assert box == (-97.9, 30.0, -97.5, 30.5)
    assert calls == ["somewhereville, usa"]

    # Second call hits the cache, not Nominatim.
    box2 = geocode.bbox_for_place("somewhereville, usa")
    assert box2 == box
    assert len(calls) == 1


def test_nominatim_failure_raises(tmp_path, monkeypatch):
    import geocode

    monkeypatch.setattr(geocode, "_CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)

    class _Resp:
        status_code = 500
        text = "server error"

    monkeypatch.setattr(geocode.httpx, "get",
                        lambda *a, **k: _Resp())

    with pytest.raises(ValueError):
        geocode.bbox_for_place("nowhere-that-exists-xyz")
