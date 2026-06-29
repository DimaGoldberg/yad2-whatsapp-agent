"""
yad2_client.py - Fetches apartment listings from yad2 internal JSON API.
"""

import time
import requests

YAD2_BASE = "https://gw.yad2.co.il/feed-search-legacy"
YAD2_HOME = "https://www.yad2.co.il/"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "he-IL,he;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": "https://www.yad2.co.il/realestate/rent",
    "Origin": "https://www.yad2.co.il",
    "Connection": "keep-alive",
    "sec-ch-ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
}


def _make_session():
    """Create a session with cookies from visiting yad2 homepage first."""
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        resp = session.get(YAD2_HOME, timeout=15)
        print("[yad2] Session warm-up: {}".format(resp.status_code))
        time.sleep(1)
    except requests.RequestException as e:
        print("[yad2] Warm-up failed (continuing anyway): {}".format(e))
    return session


def build_params(filters):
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
    params["page"] = 1
    params["Order"] = 3
    return params


def fetch_listings(filters):
    category = filters.get("category", "realestate/rent")
    url = "{}/{}".format(YAD2_BASE, category)
    params = build_params(filters)
    session = _make_session()

    try:
        resp = session.get(url, params=params, timeout=15)
        print("[yad2] API response: {} ({} bytes)".format(resp.status_code, len(resp.content)))

        if resp.status_code != 200:
            print("[yad2] Non-200 body: {}".format(resp.text[:500]))
            return []

        if not resp.content:
            print("[yad2] Empty response — yad2 may be blocking this IP.")
            return []

    except requests.RequestException as e:
        print("[yad2] Request failed: {}".format(e))
        return []

    try:
        data = resp.json()
    except Exception as e:
        print("[yad2] JSON parse error: {}".format(e))
        print("[yad2] Raw response: {}".format(resp.text[:500]))
        return []

    feed = data.get("data", {}).get("feed", {}).get("feed_items", [])
    print("[yad2] Feed items: {}".format(len(feed)))

    listings = []
    for item in feed:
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
        yad2_url = "https://www.yad2.co.il/item/{}".format(link_token)

        images = item.get("images_urls", []) or item.get("images", [])
        image_url = images[0] if images else None

        title = item.get("title_1", item.get("title", ""))
        subtitle = item.get("title_2", "")
        description = "{} - {}".format(title, subtitle).strip(" -")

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
    sample_filters = {
        "category": "realestate/rent",
        "city": 5000,
        "price_min": 4000,
        "price_max": 8000,
        "rooms_min": 2,
        "rooms_max": 4,
    }
    results = fetch_listings(sample_filters)
    print("Fetched {} listings".format(len(results)))
    for r in results[:3]:
        print("  [{}] {} | {} rooms | {} | {}".format(
            r["id"], r["address"], r["rooms"], r["price"], r["url"]))
