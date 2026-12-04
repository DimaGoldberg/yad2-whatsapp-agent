"""Offline smoke tests for the Yad2 parsing logic (no network)."""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.yad2 import _extract_items, _parse_search_url, Listing


def test_parse_search_url():
    cat, params = _parse_search_url(
        "https://www.yad2.co.il/realestate/rent?city=5000&rooms=3-3&price=4000-7000"
    )
    assert cat == "rent"
    assert params == {"city": "5000", "rooms": "3-3", "price": "4000-7000"}

    cat2, _ = _parse_search_url("https://www.yad2.co.il/realestate/forsale?city=6300")
    assert cat2 == "forsale"


SAMPLE_MARKERS = {
    "data": {
        "markers": [
            {
                "token": "abc123",
                "price": 6500,
                "address": {
                    "street": {"text": "Dizengoff"},
                    "house": {"number": 50},
                    "city": {"text": "Tel Aviv"},
                },
                "additionalDetails": {"roomsCount": 3, "squareMeter": 75},
                "title": "Lovely 3 room",
            },
            {
                "token": "def456",
                "price": 7000,
                "address": {"city": {"text": "Tel Aviv"}},
            },
        ]
    }
}

SAMPLE_LEGACY = {
    "data": {
        "feed": {
            "feed_items": [
                {
                    "id": "999",
                    "Price": "8,000 ₪",
                    "row_1": "Givatayim",
                    "rooms_text": "4",
                    "square_meters": "90",
                }
            ]
        }
    }
}


def test_extract_markers():
    items = _extract_items(SAMPLE_MARKERS)
    assert len(items) == 2
    l = Listing.from_raw(items[0])
    assert l.id == "abc123"
    assert "6,500" in l.price
    assert "Dizengoff" in l.address
    assert l.url == "https://www.yad2.co.il/item/abc123"


def test_extract_legacy():
    items = _extract_items(SAMPLE_LEGACY)
    assert len(items) == 1
    l = Listing.from_raw(items[0])
    assert l.id == "999"
    assert l.price == "8,000 ₪"
    assert l.address == "Givatayim"


def test_fallback_recursive():
    weird = {"x": {"y": {"results": [
        {"orderId": 1, "price": 100, "address": "somewhere"},
        {"orderId": 2, "price": 200, "address": "elsewhere"},
    ]}}}
    items = _extract_items(weird)
    assert len(items) == 2


if __name__ == "__main__":
    test_parse_search_url()
    test_extract_markers()
    test_extract_legacy()
    test_fallback_recursive()
    print("All tests passed")
