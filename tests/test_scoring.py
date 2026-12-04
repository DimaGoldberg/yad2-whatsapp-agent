"""Offline tests for the bargain score (no network)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.scoring import annotate_scores, _benchmark
from src.yad2 import Listing, _extract_items

SALE_URL = "https://www.yad2.co.il/realestate/forsale?city=5000"
RENT_URL = "https://www.yad2.co.il/realestate/rent?city=5000"


def _sale_item(token, price, sqm, floor=2, hood="פלורנטין", tags=(),
               condition=4, prop="דירה", ad_type="private"):
    return {
        "token": token,
        "price": price,
        "adType": ad_type,
        "address": {
            "city": {"text": "תל אביב יפו"},
            "neighborhood": {"text": hood},
            "street": {"text": "רחוב"},
            "house": {"number": 1, "floor": floor},
        },
        "additionalDetails": {
            "property": {"text": prop},
            "roomsCount": 3,
            "squareMeter": sqm,
            "propertyCondition": {"id": condition},
        },
        "tags": [{"name": t, "id": i, "priority": 1}
                 for i, t in enumerate(tags)],
    }


def _listings(items):
    return [l for l in (Listing.from_raw(it) for it in items) if l is not None]


def test_sale_ordering_and_range():
    # Florentin benchmark ≈ 48k ₪/m². 80 m² fair ≈ 3.85M.
    batch = _listings([
        _sale_item("cheap", 2_900_000, 80),          # ~36k/m² — bargain
        _sale_item("fair", 3_850_000, 80),           # ~48k/m² — market
        _sale_item("rip", 5_200_000, 80),            # ~65k/m² — overpriced
    ] + [_sale_item(f"p{i}", 3_800_000 + i * 50_000, 80) for i in range(5)])
    annotate_scores(batch, SALE_URL)
    cheap, fair, rip = batch[0], batch[1], batch[2]
    assert all(l.score is not None for l in (cheap, fair, rip))
    assert cheap.score > fair.score > rip.score
    assert cheap.score >= 75, cheap.score
    assert rip.score <= 30, rip.score
    assert 30 <= fair.score <= 70, fair.score
    assert "Bargain score" in cheap.score_line
    assert "פלורנטין" in cheap.score_line


def test_amenities_raise_expected_price():
    # Same price/size: the one WITH parking+elevator+mamad should score
    # higher (its expected value is higher, so it's more of a bargain).
    batch = _listings([
        _sale_item("bare", 3_500_000, 80),
        _sale_item("full", 3_500_000, 80, floor=5,
                   tags=("חניה", "מעלית", "ממ\"ד", "מרפסת")),
    ])
    annotate_scores(batch, SALE_URL)
    assert batch[1].score > batch[0].score


def test_condition_and_floor_penalties():
    batch = _listings([
        _sale_item("reno", 3_500_000, 80, condition=5),        # needs work
        _sale_item("new", 3_500_000, 80, condition=1),         # from contractor
        _sale_item("walkup5", 3_500_000, 80, floor=5),         # no elevator
    ])
    annotate_scores(batch, SALE_URL)
    assert batch[1].score > batch[0].score
    assert batch[1].score > batch[2].score


def test_unknown_hood_falls_back_to_city_average():
    val, note = _benchmark("תל אביב יפו", "שכונה שלא קיימת")
    assert val == 60_000 and "avg" in note
    val, note = _benchmark("מודיעין מכבים רעות", "בוכמן")
    assert val == 30_000 and note == "בוכמן"


def test_garbage_is_not_scored():
    batch = _listings([
        _sale_item("parking-spot", 150_000, 12),     # too cheap/small
        {"token": "no-sqm", "price": 3_000_000,
         "address": {"city": {"text": "תל אביב יפו"}}},
    ])
    annotate_scores(batch, SALE_URL)
    assert all(l.score is None and l.score_line is None for l in batch)


def test_rent_is_peer_only():
    items = [_sale_item(f"r{i}", 6_000 + i * 500, 75) for i in range(8)]
    batch = _listings(items)
    annotate_scores(batch, RENT_URL)
    assert batch[0].score > batch[-1].score          # cheapest scores best
    assert "Deal score" in batch[0].score_line


def test_real_capture_smoke():
    """Annotate the real captured __NEXT_DATA__ payload without crashing."""
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "next_data.json")
    if not os.path.exists(path):
        print("  (skipped: next_data.json not present)")
        return
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    batch = _listings(_extract_items(data))
    assert batch, "capture parsed to zero listings"
    annotate_scores(batch, RENT_URL)
    scored = [l for l in batch if l.score is not None]
    print(f"  (capture: {len(scored)}/{len(batch)} scored, "
          f"e.g. {scored[0].score_line if scored else 'n/a'})")


if __name__ == "__main__":
    test_sale_ordering_and_range()
    test_amenities_raise_expected_price()
    test_condition_and_floor_penalties()
    test_unknown_hood_falls_back_to_city_average()
    test_garbage_is_not_scored()
    test_rent_is_peer_only()
    test_real_capture_smoke()
    print("All scoring tests passed")
