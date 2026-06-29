"""
yad2_client.py - Fetches apartment listings from yad2 by scraping __NEXT_DATA__.
"""

import json
import re
import requests
from bs4 import BeautifulSoup

YAD2_BASE = "https://www.yad2.co.il/realestate/rent"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "he-IL,he;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "sec-ch-ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

CITY_SLUGS = {
    5000: "tel-aviv-area",
    7900: "jerusalem",
    8600: "haifa",
    8300: "rishon-lezion",
    6300: "petah-tikva",
}

CITY_AREAS = {
    5000: 1,
    7900: 2,
    8600: 4,
}


def build_url(filters):
    city = filters.get("city", 5000)
    slug = CITY_SLUGS.get(city, "")
    base = "{}/{}".format(YAD2_BASE, slug) if slug else YAD2_BASE

    params = []
    area = CITY_AREAS.get(city)
    if area:
        params.append("area={}".format(area))
    params.append("city={}".format(city))
    params.append("priceOnly=1")

    if filters.get("price_min"):
        params.append("minPrice={}".format(filters["price_min"]))
    if filters.get("price_max"):
        params.append("maxPrice={}".format(filters["price_max"]))
    if filters.get("rooms_min"):
        params.append("minRooms={}".format(filters["rooms_min"]))
    if filters.get("rooms_max"):
        params.append("maxRooms={}".format(filters["rooms_max"]))

    return "{}?{}".format(base, "&".join(params))


def _extract_next_data(html):
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", {"id": "__NEXT_DATA__"})
    if not tag:
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
        if not m:
            return None
        return json.loads(m.group(1))
    return json.loads(tag.string)


def _parse_item(item):
    addr = item.get("address", {})
    city = addr.get("city", {}).get("text", "")
    neighborhood = addr.get("neighborhood", {}).get("text", "")
    street = addr.get("street", {}).get("text", "")
    house = addr.get("house", {})
    floor = house.get("floor", "")
    house_num = house.get("number", "")

    address_parts = [p for p in [street, str(house_num) if house_num else "", neighborhood, city] if p]
    address = ", ".join(address_parts)

    details = item.get("additionalDetails", {})
    rooms = details.get("roomsCount", "")
    sqm = details.get("squareMeter", "")
    price = item.get("price", "")
    token = item.get("token", "")
    url = "https://www.yad2.co.il/item/{}".format(token)

    meta = item.get("metaData", {})
    image_url = meta.get("coverImage") or (meta.get("images", [None])[0] if meta.get("images") else None)

    prop_type = details.get("property", {}).get("text", "דירה")
    title = "{} ב{}".format(prop_type, neighborhood or city)

    return {
        "id": token,
        "title": title,
        "description": "{} | {} חדרים | {} מ\"ר".format(address, rooms, sqm),
        "price": str(price),
        "rooms": str(rooms),
        "floor": str(floor),
        "address": address,
        "url": url,
        "image_url": image_url,
    }


def fetch_listings(filters):
    url = build_url(filters)
    print("[yad2] Fetching: {}".format(url))

    session = requests.Session()
    session.headers.update(HEADERS)

    try:
        resp = session.get(url, timeout=20)
        print("[yad2] Response: {} ({} bytes)".format(resp.status_code, len(resp.content)))

        if resp.status_code != 200:
            print("[yad2] Non-200: {}".format(resp.text[:500]))
            return []
        if not resp.content:
            print("[yad2] Empty response body.")
            return []
    except requests.RequestException as e:
        print("[yad2] Request failed: {}".format(e))
        return []

    # Diagnose what we actually got
    snippet = resp.text[:800].replace("\n", " ")
    print("[yad2] Response snippet: {}".format(snippet))

    next_data = _extract_next_data(resp.text)
    if not next_data:
        print("[yad2] __NEXT_DATA__ not found — likely a bot-challenge page.")
        return []

    feed = next_data.get("props", {}).get("pageProps", {}).get("feed", {})
    if not feed:
        print("[yad2] No feed in pageProps. pageProps keys: {}".format(
            list(next_data.get("props", {}).get("pageProps", {}).keys())))
        return []

    raw = (feed.get("private") or []) + (feed.get("agency") or [])
    print("[yad2] Found {} listings (private + agency).".format(len(raw)))

    listings = []
    for item in raw:
        try:
            listings.append(_parse_item(item))
        except Exception as e:
            print("[yad2] Skipping item: {}".format(e))

    return listings


if __name__ == "__main__":
    sample_filters = {
        "city": 5000,
        "price_min": 4000,
        "price_max": 8000,
        "rooms_min": 2,
        "rooms_max": 4,
    }
    results = fetch_listings(sample_filters)
    print("Fetched {} listings".format(len(results)))
    for r in results[:3]:
        print("  [{}] {} | {} rooms | {} ILS | {}".format(
            r["id"], r["address"], r["rooms"], r["price"], r["url"]))
