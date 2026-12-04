"""Bargain score (0-100) for Yad2 listings — embedded in every alert message.

The score answers "how much of a bargain is this asking price?" by comparing
the listing's price per m² against what a comparable property *should* cost:

  1. Benchmark model (sale listings): start from a researched ₪/m² benchmark
     for the listing's neighborhood (city average as fallback), then adjust it
     for everything the Yad2 feed tells us about the property — size, floor
     and elevator, condition, property type, parking / ממ"ד / balcony /
     storage tags, and private vs. agency ad (agency ≈ 2% buyer fee).
     ratio = expected ₪/m² / asking ₪/m²  →  55 + (ratio − 1) × 250,
     so asking exactly the model price ≈ 55, 10% below market ≈ 80,
     20% below ≈ 95+, 10% above ≈ 30.
  2. Peer percentile: where the listing's ₪/m² sits among the other listings
     fetched in the same search and city (cheaper than most peers → higher).

  Sale score = 65% benchmark + 35% peers (benchmark-only when the batch is
  small). Rent listings get a peers-only score — the benchmark table below
  is calibrated for sale prices, not rents.

Benchmarks are mid-2025 asking/deal levels (₪/m², second-hand apartments):
Tel Aviv per-neighborhood figures from ynet's neighborhood price map
(Deutsche Bank / deal data, updated 07/2025; citywide avg ≈ 60k, from
Neve Tzedek ≈ 89k down to Kfar Shalem ≈ 31k) and Madlan area pages;
Modi'in ≈ 29k avg with smaller flats trading higher per m². They are
calibration constants, not live data — refresh them every few months.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Benchmarks: ₪ per m² (sale, second-hand apartment, mid-2025).
# Keys are matched as substrings against the listing's neighborhood text,
# longest key first, so "רמת אביב החדשה" wins over "רמת אביב".
# --------------------------------------------------------------------------- #
NEIGHBORHOOD_PPM = {
    "תל אביב יפו": {
        "נווה צדק": 89_000,
        "נופי ים": 85_000,
        "שדה דב": 81_000,
        "כרם התימנים": 76_000,
        "פארק צמרת": 70_000,
        "שיכון בבלי": 69_000,
        "בבלי": 69_000,
        "הצפון החדש": 68_000,
        "הצפון הישן": 67_000,
        "לב תל אביב": 66_000,
        "לב העיר": 66_000,
        "כוכב הצפון": 62_000,
        "הגוש הגדול": 62_000,
        "רמת אביב החדשה": 60_000,
        "מונטיפיורי": 58_000,
        "נחלת יצחק": 55_000,
        "נווה אביבים": 55_000,
        "רמת אביב": 55_000,
        "תל ברוך": 53_000,
        "יפו העתיקה": 55_000,
        "נמל יפו": 55_000,
        "ביצרון": 52_000,
        "אפקה": 52_000,
        "הדר יוסף": 46_000,
        "רמת החייל": 47_000,
        "המשתלה": 48_000,
        "נווה שרת": 40_000,
        "פלורנטין": 48_000,
        "מעוז אביב": 45_000,
        "צפון יפו": 48_000,
        "המושבה האמריקאית": 48_000,
        "אג'מי": 45_000,
        "יד אליהו": 40_000,
        "שפירא": 37_000,
        "יפו ג'": 37_000,
        "צהלון": 37_000,
        "יפו ד'": 36_500,
        "נווה שאנן": 36_000,
        "נווה עופר": 35_000,
        "דקר": 34_000,
        "קריית שלום": 33_000,
        "קרית שלום": 33_000,     # spelling variant seen in the live feed
        "התקווה": 32_000,
        "עזרא": 32_000,
        "כפר שלם": 31_000,
    },
    "מודיעין מכבים רעות": {
        "נופים": 31_000,
        "מורשת": 31_000,
        "בוכמן": 30_000,
        "הציפורים": 30_000,
        "אבני חן": 29_000,
        "כרמים": 29_000,
        "שבטים": 29_000,
        "המע\"ר": 29_000,
        "קייזר": 29_000,
        "משואה": 28_000,
        "ענבה": 28_000,
        "המגינים": 28_000,
        "שמשוני": 27_000,
        "מכבים": 27_000,
        "רעות": 27_000,
    },
}

# Fallback when the neighborhood isn't in the table (matched as substring
# against the listing's city text).
CITY_DEFAULT_PPM = {
    "תל אביב": 60_000,
    "מודיעין": 29_000,
}

# Smaller apartments trade at a higher ₪/m² (Modi'in 2023: 2 rooms ≈ 38.5k,
# 4 rooms ≈ 28.5k). Benchmarks reflect a ~90 m² apartment; scale gently.
REF_SQM = 90.0
SIZE_ELASTICITY = 0.10

# additionalDetails.propertyCondition.id — Yad2's condition filter values.
CONDITION_FACTOR = {
    1: 1.12,   # חדש מקבלן (never lived in)
    2: 1.08,   # חדש (a few years old)
    3: 1.05,   # משופץ
    4: 1.00,   # במצב שמור
    5: 0.85,   # דרוש שיפוץ
    6: 1.00,   # לא צוין
}

# additionalDetails.property.text — premium over a plain apartment's ₪/m².
PROPERTY_FACTOR = {
    "בית פרטי": 1.30,
    "קוטג'": 1.25,
    "דו משפחתי": 1.20,
    "פנטהאוז": 1.15,
    "דירת גג": 1.10,
    "מיני פנטהאוז": 1.08,
    "דירת גן": 1.07,
    "טריפלקס": 1.05,
    "דופלקס": 1.04,
    "דירה": 1.00,
    "סטודיו": 1.00,
    "לופט": 1.00,
}

# tags[].name substrings → what the amenity is worth on the expected price.
TAG_FACTOR = {
    "חניה כפולה": 1.07,
    "חניה": 1.05,
    "ממ\"ד": 1.04,
    "מרפסת": 1.03,
    "מעלית": 1.02,
    "מחסן": 1.01,
}

# Sanity bounds — outside these, the "listing" is a parking spot, a typo,
# or a scam and the score would be nonsense.
SALE_PRICE_RANGE = (300_000, 100_000_000)
RENT_PRICE_RANGE = (1_500, 100_000)
SQM_RANGE = (15, 1_500)

PEER_MIN = 6          # need this many same-city listings for a peer score
BLEND_PEERS = 0.35    # peer weight in the sale-score blend


def annotate_scores(listings: List[Any], search_url: str) -> None:
    """Compute a bargain score for each listing in a fetched batch.

    Mutates each listing, setting `.score` (int 0-100 or None) and
    `.score_line` (ready-to-send message line or None). The whole batch is
    needed at once so listings can be ranked against their peers.
    """
    category = "forsale" if "forsale" in search_url.lower() else "rent"
    listings = [l for l in listings if l is not None]
    facts = [_facts(lst) for lst in listings]

    # Peer pool: ₪/m² of every valid, comparable listing in the same city.
    ppm_by_city: Dict[str, List[float]] = {}
    for f in facts:
        if f and f["ppm"] and f["city"]:
            if category == "forsale" and not _sale_scoreable(f):
                continue
            ppm_by_city.setdefault(f["city"], []).append(f["ppm"])

    calibration = _batch_calibration(facts) if category == "forsale" else 1.0

    for lst, f in zip(listings, facts):
        score = line = None
        try:
            if f and f["ppm"]:
                peers = ppm_by_city.get(f["city"] or "", [])
                if category == "forsale":
                    score, line = _score_sale(f, peers, calibration)
                else:
                    score, line = _score_rent(f, peers)
        except Exception:                          # never break the alert loop
            log.exception("scoring failed for %s", getattr(lst, "id", "?"))
        lst.score, lst.score_line = score, line

    # Every fetch passes through here — the one choke point where asking
    # prices can be logged over time (yad2 keeps no public price history).
    try:
        from .prices import get_store
        get_store().record_many(
            (lst.id, f["price"]) for lst, f in zip(listings, facts) if f)
    except Exception:
        log.exception("price logging failed")


# --------------------------------------------------------------------------- #
def _sale_scoreable(f: Dict[str, Any]) -> bool:
    """Only score residential types the model understands. Land, whole
    buildings, parking spots etc. would be nonsense against an apartment
    ₪/m² benchmark (they dominated the top scores in live testing)."""
    lo, hi = SALE_PRICE_RANGE
    if not lo <= f["price"] <= hi:
        return False
    prop = f["property"] or ""
    if not any(name in prop for name in PROPERTY_FACTOR):
        return False
    house = any(k in prop for k in ("בית פרטי", "קוטג'", "דו משפחתי"))
    return f["sqm"] <= (1_000 if house else 400)


def _batch_calibration(facts: List[Optional[Dict[str, Any]]]) -> float:
    """Median expected/asking ratio of the batch, used to recenter scores.

    The benchmark table is a static snapshot; asking prices move. Anchoring
    the batch median at "fairly priced" (score ≈ 55) keeps the score meaning
    "a bargain relative to what's on the market right now" even as the
    benchmarks age. Clamped so a small/skewed batch can't overcorrect.
    """
    ratios = sorted(
        _expected_ppm(f)[0] / f["ppm"]
        for f in facts if f and f["ppm"] and _sale_scoreable(f)
    )
    if len(ratios) < 10:
        return 1.0
    return min(max(ratios[len(ratios) // 2], 0.80), 1.30)


def _score_sale(f: Dict[str, Any], peers: List[float], calibration: float):
    if not _sale_scoreable(f):
        return None, None

    expected_ppm, bench_note = _expected_ppm(f)
    expected_ppm /= calibration
    ratio = expected_ppm / f["ppm"]
    bench_score = _clamp(55 + (ratio - 1) * 250)

    peer_score = _peer_score(f["ppm"], peers)
    if peer_score is not None:
        score = round((1 - BLEND_PEERS) * bench_score + BLEND_PEERS * peer_score)
    else:
        score = round(bench_score)
    score = int(_clamp(score))

    line = (f"🎯 Bargain score: *{score}/100* — ₪{f['ppm']:,.0f}/m² "
            f"vs ~₪{expected_ppm:,.0f}/m² expected ({bench_note})")
    return score, line


def _score_rent(f: Dict[str, Any], peers: List[float]):
    lo, hi = RENT_PRICE_RANGE
    if not lo <= f["price"] <= hi:
        return None, None
    peer_score = _peer_score(f["ppm"], peers)
    if peer_score is None:
        return None, None
    score = int(_clamp(round(peer_score)))
    line = (f"🎯 Deal score: *{score}/100* — ₪{f['ppm']:,.0f}/m² "
            f"vs similar rentals in this search")
    return score, line


def _expected_ppm(f: Dict[str, Any]):
    """Model the ₪/m² this property *should* ask, given everything we know."""
    base, note = _benchmark(f["city"], f["neighborhood"])

    factor = (REF_SQM / f["sqm"]) ** SIZE_ELASTICITY
    factor = min(max(factor, 0.85), 1.18)

    factor *= CONDITION_FACTOR.get(f["condition"], 1.00)

    prop = f["property"] or ""
    for name, mult in PROPERTY_FACTOR.items():
        if name in prop:
            factor *= mult
            break

    matched = set()
    for tag in f["tags"]:
        for name, mult in TAG_FACTOR.items():
            # longest-first dict order: "חניה כפולה" claims "חניה" too
            if name in tag and not any(name in m or m in name for m in matched):
                factor *= mult
                matched.add(name)
                break

    factor *= _floor_factor(f["floor"], has_elevator=any("מעלית" in t
                                                         for t in f["tags"]))
    if f["agency"]:
        factor *= 0.98        # buyer typically owes ~2% agency fee on top

    return base * factor, note


def _floor_factor(floor: Optional[int], has_elevator: bool) -> float:
    """High floors are a premium with an elevator, a liability without."""
    if floor is None:
        return 1.0
    if floor <= 0:
        return 0.97           # ground floor (garden premium lives in PROPERTY_FACTOR)
    if floor <= 2:
        return 1.0
    if has_elevator:
        return 1.01 if floor <= 4 else 1.02
    return 0.96 if floor <= 4 else 0.90


def _benchmark(city: Optional[str], neighborhood: Optional[str]):
    """Look up the ₪/m² benchmark; returns (value, note-for-message)."""
    city = city or ""
    table = None
    for known, hoods in NEIGHBORHOOD_PPM.items():
        if city and (city in known or known in city):
            table = hoods
            break
    if table and neighborhood:
        # Longest key first so the most specific neighborhood name wins.
        for name in sorted(table, key=len, reverse=True):
            if name in neighborhood:
                return table[name], name
    for name, ppm in CITY_DEFAULT_PPM.items():
        if name in city:
            return ppm, f"{name} avg"
    # Unknown city: national-ish urban default; the peer blend does the rest.
    return 35_000, "area avg"


def _peer_score(ppm: float, peers: List[float]) -> Optional[float]:
    """Percentile of listings in this batch that are pricier per m²."""
    others = [p for p in peers if p != ppm] or peers
    if len(peers) < PEER_MIN:
        return None
    pricier = sum(1 for p in others if p > ppm)
    equal = sum(1 for p in others if p == ppm)
    return 100.0 * (pricier + 0.5 * equal) / len(others)


# --------------------------------------------------------------------------- #
def _facts(lst: Any) -> Optional[Dict[str, Any]]:
    """Extract everything scoreable from a Listing's raw feed item."""
    raw = getattr(lst, "raw", None)
    if not isinstance(raw, dict):
        return None

    price = raw.get("price")
    if not isinstance(price, (int, float)) or price <= 0:
        return None

    details = raw.get("additionalDetails") or {}
    meta = raw.get("metaData") or {}
    sqm = details.get("squareMeter") or meta.get("squareMeterBuild")
    if not isinstance(sqm, (int, float)) or not SQM_RANGE[0] <= sqm <= SQM_RANGE[1]:
        return None

    addr = raw.get("address") or {}
    floor = ((addr.get("house") or {}).get("floor"))
    condition = (details.get("propertyCondition") or {}).get("id")

    return {
        "price": float(price),
        "sqm": float(sqm),
        "ppm": float(price) / float(sqm),
        "city": _text(addr.get("city")),
        "neighborhood": _text(addr.get("neighborhood")),
        "floor": floor if isinstance(floor, int) else None,
        "condition": condition,
        "property": _text(details.get("property")),
        "tags": [t.get("name", "") for t in raw.get("tags") or []
                 if isinstance(t, dict)],
        "agency": raw.get("adType") == "commercial",
    }


def _text(node: Any) -> Optional[str]:
    if isinstance(node, dict):
        return node.get("text") or node.get("name")
    if isinstance(node, str):
        return node or None
    return None


def _clamp(x: float, lo: float = 1, hi: float = 99) -> float:
    return max(lo, min(hi, x))
