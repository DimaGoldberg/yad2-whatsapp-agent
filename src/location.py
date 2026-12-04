"""Resolve city / neighborhood names to Yad2 numeric IDs.

Uses Yad2's address-autocomplete API (called through the browser by
Yad2PlaywrightClient.autocomplete). Results are cached to disk so repeated
lookups don't need the browser, and an id→name map lets summaries show the
Hebrew place name instead of a bare ID.
"""
from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional

CACHE_PATH = os.getenv("YAD2_LOC_CACHE", "location_cache.json")

# Common English names -> Hebrew, so `city tel aviv` works (the autocomplete
# API is Hebrew; anything not listed here should be typed in Hebrew).
CITY_ALIASES = {
    "tel aviv": "תל אביב", "tel-aviv": "תל אביב", "telaviv": "תל אביב", "ta": "תל אביב",
    "jerusalem": "ירושלים", "haifa": "חיפה", "rishon lezion": "ראשון לציון",
    "rishon": "ראשון לציון", "ramat gan": "רמת גן", "givatayim": "גבעתיים",
    "herzliya": "הרצליה", "netanya": "נתניה", "beer sheva": "באר שבע",
    "ashdod": "אשדוד", "ashkelon": "אשקלון", "holon": "חולון", "bat yam": "בת ים",
    "petah tikva": "פתח תקווה", "raanana": "רעננה", "kfar saba": "כפר סבא",
    "rehovot": "רחובות", "bnei brak": "בני ברק", "ramat hasharon": "רמת השרון",
    "eilat": "אילת", "modiin": "מודיעין", "hod hasharon": "הוד השרון",
}

_cache: Optional[Dict[str, Dict]] = None


def _load() -> Dict[str, Dict]:
    global _cache
    if _cache is None:
        try:
            with open(CACHE_PATH, encoding="utf-8") as fh:
                _cache = json.load(fh)
        except Exception:
            _cache = {}
        _cache.setdefault("q", {})
        _cache.setdefault("city", {})
        _cache.setdefault("hood", {})
    return _cache


def _save() -> None:
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(_cache, fh, ensure_ascii=False)
    except Exception:
        pass


def normalize_query(q: str) -> str:
    return CITY_ALIASES.get(q.strip().lower(), q.strip())


def cached_result(q: str) -> Optional[Dict]:
    return _load()["q"].get(q)


def store_result(q: str, result: Dict) -> None:
    c = _load()
    c["q"][q] = result
    register_names(result)
    _save()


def register_names(result: Dict) -> None:
    c = _load()
    for city in (result.get("cities") or []):
        c["city"][str(city.get("cityId"))] = city.get("fullTitleText")
    for h in (result.get("hoods") or []):
        # fullTitleText is "<hood parts...>, <city>"; keep the hood parts,
        # e.g. "אזורי חן, גימל החדשה, תל אביב יפו" -> "אזורי חן, גימל החדשה".
        parts = [p.strip() for p in (h.get("fullTitleText") or "").split(",")]
        label = ", ".join(parts[:-1]) if len(parts) > 1 else (parts[0] if parts else "")
        c["hood"][str(h.get("hoodId"))] = label


def name_for_city(cid: Optional[str]) -> Optional[str]:
    return _load()["city"].get(str(cid)) if cid else None


def name_for_hood(hid: Optional[str]) -> Optional[str]:
    return _load()["hood"].get(str(hid)) if hid else None


def _norm(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def pick_city(result: Dict, q: str) -> Optional[Dict]:
    """Return a *confident* city match, or None.

    Autocomplete returns loose city matches (e.g. "אזורי חן" also yields
    "אזור תעשייה גן רווה"), so we only accept a city whose name is a prefix of,
    or is prefixed by, the query — this keeps "תל אביב" -> "תל אביב יפו" while
    rejecting the fuzzy noise. When nothing matches, the caller falls back to
    neighborhoods.
    """
    cities: List[Dict] = result.get("cities") or []
    nq = _norm(q)
    for c in cities:  # exact first
        if _norm(c.get("fullTitleText")) == nq:
            return c
    for c in cities:  # then prefix either direction
        cn = _norm(c.get("fullTitleText"))
        if cn and (cn.startswith(nq) or nq.startswith(cn)):
            return c
    return None


def pick_hood(result: Dict, q: str, city_id: Optional[str] = None) -> Optional[Dict]:
    hoods: List[Dict] = result.get("hoods") or []
    if city_id:
        hoods = [h for h in hoods if str(h.get("cityId")) == str(city_id)] or hoods
    if not hoods:
        return None
    nq = _norm(q)
    for h in hoods:
        first = _norm((h.get("fullTitleText") or "").split(",")[0])
        if first == nq:
            return h
    return hoods[0]
