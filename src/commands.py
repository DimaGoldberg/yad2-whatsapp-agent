"""Parse WhatsApp filter commands and hold the user's active Yad2 search.

Supported message forms (English + basic Hebrew keywords):
  rooms 3          rooms 3-4          3 rooms          חדרים 3-4
  price up to 7000 price under 6000   price 4000-7000  מחיר עד 7000
  <a yad2.co.il search URL>           -> sets city/area/etc.
  go / search / חפש                   -> run the current search
  status / filters                    -> show current filters
  help                                -> usage
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from . import location

# Amenity name -> Yad2 query param (param=1 means "required"). Param names are
# taken from a real Yad2 search URL.
AMENITIES: Dict[str, str] = {
    "balcony": "balcony",
    "parking": "parking",
    "elevator": "elevator",
    "ac": "airConditioner",
    "mamad": "shelter",  # ממ"ד / safe room
}

# How each amenity is written back to the user (icon + label).
AMENITY_LABELS: Dict[str, str] = {
    "balcony": "🌇 balcony",
    "parking": "🅿️ parking",
    "elevator": "🛗 elevator",
    "airConditioner": "❄️ a/c",
    "shelter": "🛡 mamad",
}

# Text patterns (English + Hebrew) that select each amenity.
_AMENITY_PATTERNS: Dict[str, str] = {
    "balcony": r"\bbalcon(?:y|ies)\b|מרפסת",
    "parking": r"\b(?:parking|garage)\b|חני[יה]ה?",
    "elevator": r"\b(?:elevator|lift)\b|מעלית",
    "ac": r"\b(?:a/?c|air[\s-]?con(?:ditioning|ditioner)?)\b|מזגן|מיזוג",
    "mamad": r"\b(?:mamad|safe[\s-]?room|shelter)\b|ממ[\"״׳]?ד",
}
_NEG_BEFORE = re.compile(r"(?:\b(?:no|without|remove|drop|off)\b|ללא|בלי)\s*[-:]?\s*$")


class ActiveSearch:
    """Mutable Yad2 search built from a base URL plus filter tweaks."""

    def __init__(self, base_url: str) -> None:
        self.set_url(base_url)

    def set_url(self, url: str) -> None:
        p = urlparse(url)
        self.scheme = p.scheme or "https"
        self.netloc = p.netloc or "www.yad2.co.il"
        self.path = p.path or "/realestate/rent"
        self.params: Dict[str, str] = {k: v[0] for k, v in parse_qs(p.query).items()}

    def set_rooms(self, lo: str, hi: str) -> None:
        self.params["minRooms"] = str(lo)
        self.params["maxRooms"] = str(hi)

    def set_price(self, lo: Optional[int], hi: Optional[int]) -> None:
        lo_v = lo if lo is not None else 0
        hi_v = hi if hi is not None else 100000000
        self.params["price"] = f"{lo_v}-{hi_v}"

    def set_amenity(self, name: str, on: bool = True) -> None:
        param = AMENITIES.get(name, name)
        if on:
            self.params[param] = "1"
        else:
            self.params.pop(param, None)

    def _category(self) -> str:
        return "forsale" if "forsale" in self.path else "rent"

    def _apply_area(self, loc: Dict) -> None:
        # Normalize the path (its slug is cosmetic; params drive the search).
        self.path = f"/realestate/{self._category()}"
        self.params["city"] = str(loc["cityId"])
        if loc.get("areaId"):
            self.params["area"] = str(loc["areaId"])
        # NOTE: do NOT set topArea — it scopes the search to the whole district
        # (e.g. topArea=2 = all of Gush Dan) and overrides city/neighborhood.
        self.params.pop("topArea", None)

    def set_city(self, city: Dict) -> None:
        self._apply_area(city)
        self.params.pop("neighborhood", None)  # city changed -> drop old hood

    def set_hood(self, hood: Dict) -> None:
        self.set_hoods([hood])

    def set_hoods(self, hoods: List[Dict]) -> None:
        """Set one or more neighborhoods (Yad2 accepts a comma-separated list)."""
        if not hoods:
            return
        self._apply_area(hoods[0])  # city/area/topArea from the first pick
        self.params["neighborhood"] = ",".join(str(h["hoodId"]) for h in hoods)

    def build_url(self) -> str:
        return urlunparse((self.scheme, self.netloc, self.path, "",
                           urlencode(self.params), ""))

    def summary(self) -> str:
        cid = self.params.get("city")
        hid = self.params.get("neighborhood")
        if hid:
            ids = [x for x in hid.split(",") if x]
            names = [location.name_for_hood(x) or f"hood {x}" for x in ids]
            cn = location.name_for_city(cid)
            head = names[0] + (f" (+{len(names) - 1})" if len(names) > 1 else "")
            loc = f"{head}, {cn}" if cn else head
        elif cid:
            loc = location.name_for_city(cid) or f"city {cid}"
        else:
            loc = self.path.replace("/realestate/", "").strip("/") or "?"
        bits = [f"📍 {loc}"]
        if "minRooms" in self.params:
            hi = self.params.get("maxRooms", self.params["minRooms"])
            bits.append(f"🛏 {self.params['minRooms']}-{hi} rooms")
        if "price" in self.params:
            lo, _, hi = self.params["price"].partition("-")
            lo_i, hi_i = int(lo or 0), int(hi or 0)
            if lo_i and hi_i < 100000000:
                bits.append(f"💰 {lo_i:,}-{hi_i:,}₪")
            elif hi_i < 100000000:
                bits.append(f"💰 ≤{hi_i:,}₪")
            elif lo_i:
                bits.append(f"💰 ≥{lo_i:,}₪")
        for param, label in AMENITY_LABELS.items():
            if self.params.get(param) == "1":
                bits.append(label)
        return "  ".join(bits)


def _int(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s))


# Keywords that end a city/hood name when several commands share one message.
_STOP = re.compile(
    r"(?:\brooms?\b|\bprice\b|\bbalcon|\bparking\b|\belevator\b|\bac\b|\bmamad\b|"
    r"\bgo\b|\bsearch\b|\bnow\b|\bcity\b|\bhood\b|\bneighbou?rhood\b)|"
    r"חדר|מחיר|מרפסת|חני|מעלית|מזגן|ממ|שכונה|עיר", re.IGNORECASE)


def _cut(rest: str) -> Optional[str]:
    """Trim a captured place name at the next command keyword."""
    piece = _STOP.split(rest.strip(), maxsplit=1)[0].strip()
    return piece or None


def _amenities(low: str) -> List[Tuple[str, bool]]:
    """Detect amenity mentions and whether they're being added or removed."""
    out: List[Tuple[str, bool]] = []
    for name, pat in _AMENITY_PATTERNS.items():
        m = re.search(pat, low)
        if not m:
            continue
        pre = low[max(0, m.start() - 14):m.start()]
        out.append((name, not bool(_NEG_BEFORE.search(pre))))
    return out


def parse_command(text: str) -> Dict[str, object]:
    """Return a dict describing what the message asked for."""
    t = (text or "").strip()
    low = t.lower()
    res: Dict[str, object] = {
        "help": False, "status": False, "url": None, "city": None, "hood": None,
        "rooms": None, "price": None, "amenities": [], "search": False,
        "unknown": False,
    }

    if "yad2.co.il" in low:
        m = re.search(r"https?://\S+", t)
        if m:
            res["url"] = m.group(0)
            res["search"] = True
            return res

    if low in ("help", "?", "h", "menu", "start", "עזרה"):
        res["help"] = True
        return res
    if low in ("status", "filter", "filters", "current", "מצב"):
        res["status"] = True
        return res

    # --- city / neighborhood (names; resolved to IDs by the caller) ---
    mh = re.search(r"(?:\bhood\b|\bneighbou?rhood\b|שכונה)[\s:\-]+(.+)$", t, re.I)
    if mh:
        res["hood"] = _cut(mh.group(1))
    mc = re.search(r"(?:\bcity\b|עיר)[\s:\-]+(.+)$", t, re.I)
    if mc:
        res["city"] = _cut(mc.group(1))

    # --- rooms ---
    rm = re.search(r"(?:rooms?|חדר(?:ים)?)\D{0,3}(\d+(?:\.\d+)?)(?:\s*(?:[-–]|to)\s*"
                   r"(\d+(?:\.\d+)?))?", low)
    if not rm:
        rm = re.search(r"(\d+(?:\.\d+)?)(?:\s*[-–]\s*(\d+(?:\.\d+)?))?\s*(?:rooms?|חדר)",
                       low)
    if rm:
        lo = rm.group(1)
        hi = rm.group(2) or lo
        res["rooms"] = (lo, hi)

    # --- price ---
    price: Optional[Tuple[Optional[int], Optional[int]]] = None
    m = re.search(r"(?:up to|under|below|max|עד|<=?)\s*([\d,]+)", low)
    if m:
        price = (None, _int(m.group(1)))
    if price is None:
        m = re.search(r"(?:over|above|from|min|>=?)\s*([\d,]+)", low)
        if m:
            price = (_int(m.group(1)), None)
    if price is None:
        m = re.search(r"(?:price|מחיר)?\D{0,3}([\d,]{4,})\s*(?:[-–]|to)\s*([\d,]{4,})",
                      low)
        if m:
            price = (_int(m.group(1)), _int(m.group(2)))
    if price is None:
        m = re.search(r"(?:price|מחיר)\D{0,3}([\d,]{4,})", low)
        if m:
            price = (None, _int(m.group(1)))
    if price is not None:
        res["price"] = price

    res["amenities"] = _amenities(low)

    if any(w in low.split() for w in ("go", "search", "run", "find", "now",
                                      "list", "show", "listings")) \
            or "חפש" in low:
        res["search"] = True
    if (res["rooms"] or res["price"] or res["url"] or res["amenities"]
            or res["city"] or res["hood"]):
        res["search"] = True
    if not (res["rooms"] or res["price"] or res["url"] or res["amenities"]
            or res["city"] or res["hood"] or res["search"]):
        res["unknown"] = True
    return res
