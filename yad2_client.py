"""
yad2_client.py — Fetches apartment listings from yad2's internal JSON API.
"""

import requests
from typing import Optional

YAD2_BASE = "https://gw.yad2.co.il/feed-search-legacy"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "he-IL,he;q=0.9,en;q=0.8",
    "Referer": "https://www.yad2.co.il/",
    "Origin": "https://www.yad2.co.il",
}


def build_params(filters: dict) -> dict:
    """Convert filters.yaml search block into yad2 query params."""
    params = {}

    if filters.get("price_min"):
        params["price"] = filters["price_min"]
    if filters.get("price_max"):
        params["price_max"] = filters["price_max"]
    if filters.get("rooms_min"):
        params["rooms"] = filters["rooms_min"]
    if filters.get("rooms_max"):
        params["rooms_max"] = filters["rooms_max"]
    if filters.get("city"):
        params["city"] = filters["city"]
    if filters.get("neighborhoods"):
        params["neighborhood"] = ",".join(str(n) for n in filters["neighborhoods"])
    if filters.get("floor_min") is not None:
        params["floor_from"] = filters["floor_min"]
    if filters.get("floor_max") is not None:
        params["floor_till"] = filters["floor_max"]
    if filters.get("sqm_min") is not None:
        params["squaremeter_from"] = filters["sqm_min"]
    if filters.get("sqm_max") is not None:
        params["squaremeter_till"] = filters["sqm_max"]
    if filters.get("parking"):
        params["parking"] = 1
    if filters.get("elevator"):
        params["elevator"] = 1

    # Always fetch page 1, sorted by newest first
    params["page"] = 1
    params["Order"] = 3  # 3 = newest first

    return params


def fetch_listings(filters: dict) -> list[dict]:
    """
    Fetch listings from yad2 and return a list of normalized listing dicts.
    Each dict contains: id, title, price, rooms, floor, city, neighborhood,
    address, url, image_url, description.
    """
    category = filters.get("category", "realestate/rent")
    url = f"{YAD2_BASE}/{category}"
    params = build_params(filters)

    try:
        resp = requests.get(url, headers=HEADERS, params=params, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"[yad2] Request failed: {e}")
        return []

    data = resp.json()

    # yad2 wraps results in data.feed.feed_items
    feed = data.get("data", {}).get("feed", {}).get("feed_items", [])

    listings = []
    for item in feed:
        # Skip promoted/banner items
        if item.get("type") not in ("ad", None) and "id" not in item:
            continue

        listing_id = item.get("id") or item.get("link_token")
        if not listing_id:
            continue

        price = item.get("price", "")
        rooms = item.get("Rooms", item.get("rooms", ""))
        floor = item.get("floor", "")
        city = item.get("city", "")
        neighborhood = item.get("neighborhood", "")
        street = item.get("street", "")
        street_num = item.get("StreetNumber", item.get("street_number", ""))
        address_parts = [p for p in [street, street_num, neighborhood, city] if p]
        address = ", ".join(str(p) for p in address_parts)

        link_token = item.get("link_token", listing_id)
        yad2_url = f"https://www.yad2.co.il/item/{link_token}"

        images = item.get("images_urls", []) or item.get("images", [])
        image_url = images[0] if images else None

        title = item.get("title_1", item.get("title", "דירה להשכרה"))
        subtitle = item.get("title_2", "")
        description = f"{title} — {subtitle}".strip(" —")

        listings.append({
            "id": str(listing_id),
            "title": title,
            "description": description,
            "price": str(price),
            "rooms": str(rooms),
            "floor": str(floor),
            "address": address,
            "url": yad2_url,
            "image_url": image_url,
        })

    return listings


if __name__ == "__main__":
    # Quick smoke test — prints first 3 listings for Tel Aviv rentals
    sample_filters = {
        "category": "realestate/rent",
        "city": 5000,
        "price_min": 4000,
        "price_max": 8000,
        "rooms_min": 2,
        "rooms_max": 4,
    }
    results = fetch_listings(sample_filters)
    print(f"Fetched {len(results)} listings")
    for r in results[:3]:
        print(f"  [{r['id']}] {r['address']} | {r['rooms']} rooms | ₪{r['price']} | {r['url']}")
