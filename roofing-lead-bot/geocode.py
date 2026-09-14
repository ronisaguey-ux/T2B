"""Place name -> bounding box via OpenStreetMap Nominatim.

The Overture source takes a bounding box, but a customer says "plumbers in
Austin" — they do not know what a bounding box is. This resolves a free-text
place to a (west, south, east, north) box so the acquisition layer can be driven
by a human query.

Nominatim is free and keyless but has a usage policy (max 1 req/sec, a real
User-Agent, no heavy use), and resolving a place is a one-shot, low-volume
operation — the common case is a handful of cities per customer. Results are
cached to disk so a repeat query costs nothing, and a small built-in table of
major US metros answers the most common requests with zero network.

If Nominatim cannot resolve a place, this raises rather than guessing, so a
caller can tell the customer the place was not understood instead of silently
returning an empty box.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Dict, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

BBox = Tuple[float, float, float, float]
USER_AGENT = "t2b-lead-engine/1.0 (lead generation; contact: owner)"

_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "geocode_cache.json")

# (west, south, east, north) for the top US metros by business count. Offline
# and instant; Nominatim handles everything else.
_BUILTIN: Dict[str, BBox] = {
    "austin": (-97.95, 30.10, -97.55, 30.52),
    "dallas": (-97.0, 32.60, -96.55, 33.05),
    "houston": (-95.70, 29.55, -95.10, 30.15),
    "san antonio": (-98.80, 29.25, -98.20, 29.70),
    "new york": (-74.30, 40.50, -73.70, 40.95),
    "los angeles": (-118.70, 33.70, -118.10, 34.35),
    "chicago": (-87.95, 41.65, -87.45, 42.05),
    "miami": (-80.45, 25.60, -80.05, 26.00),
    "seattle": (-122.45, 47.45, -122.20, 47.75),
    "san francisco": (-122.55, 37.70, -122.35, 37.85),
    "denver": (-105.15, 39.60, -104.75, 39.85),
    "phoenix": (-112.30, 33.30, -111.90, 33.75),
    "atlanta": (-84.60, 33.65, -84.20, 33.95),
    "boston": (-71.20, 42.25, -70.90, 42.45),
    "washington": (-77.20, 38.80, -76.85, 39.00),
}

_last_request_ts = 0.0
_MIN_INTERVAL = 1.1  # Nominatim politeness: >= 1 req/sec


def _load_cache() -> Dict[str, list]:
    try:
        with open(_CACHE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(cache: Dict[str, list]) -> None:
    try:
        os.makedirs(os.path.dirname(_CACHE_PATH), exist_ok=True)
        with open(_CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(cache, fh)
    except OSError as exc:
        logger.warning("could not persist geocode cache: %s", exc)


def _nominatim_bbox(place: str) -> Optional[BBox]:
    global _last_request_ts
    wait = _MIN_INTERVAL - (time.monotonic() - _last_request_ts)
    if wait > 0:
        time.sleep(wait)

    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": place, "format": "json", "limit": 1}
    _last_request_ts = time.monotonic()
    try:
        resp = httpx.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=30.0)
    except httpx.HTTPError as exc:
        logger.warning("Nominatim request failed: %s", exc)
        return None

    if resp.status_code != 200:
        logger.warning("Nominatim HTTP %s: %s", resp.status_code, resp.text[:200])
        return None

    try:
        item = resp.json()[0]
    except (ValueError, IndexError, KeyError):
        return None

    bb = item.get("boundingbox")
    if not bb or len(bb) < 4:
        return None
    # Nominatim returns [south, north, west, east] (strings); we store
    # (west, south, east, north) to match the Overture query.
    south, north, west, east = bb[0], bb[1], bb[2], bb[3]
    return (float(west), float(south), float(east), float(north))


def bbox_for_place(place: str) -> BBox:
    """Resolve a free-text place to (west, south, east, north).

    Built-in metro table first (instant, offline), then the on-disk cache, then
    Nominatim. Raises ValueError when the place cannot be resolved.
    """
    key = (place or "").strip().lower()
    if not key:
        raise ValueError("place is required")

    builtin = _BUILTIN.get(key)
    if builtin:
        return builtin

    # The built-in table is keyed on the bare city, but the cache is keyed on the
    # full query so "Austin, TX" and "austin texas usa" both resolve after one
    # of them hits Nominatim once.
    cache = _load_cache()
    if key in cache:
        hit = cache[key]
        if isinstance(hit, list) and len(hit) == 4:
            return (float(hit[0]), float(hit[1]), float(hit[2]), float(hit[3]))

    box = _nominatim_bbox(key)
    if box is None:
        raise ValueError(f"could not resolve place: {place!r}")

    cache[key] = [float(x) for x in box]
    _save_cache(cache)
    return box
