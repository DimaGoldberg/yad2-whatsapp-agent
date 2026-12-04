"""Fetch real-estate listings from Yad2.

Yad2 is protected by anti-bot tooling (PerimeterX). This client talks to the
site's internal JSON gateway (gw.yad2.co.il) the same way the website's own
front-end does, using the query parameters taken from a normal search URL.

If Yad2 changes its API shape (it happens), the two things you may need to
adjust are:
  * GATEWAY_BASE / the endpoint path built in `fetch`
  * `_extract_items` and `Listing.from_raw` field mapping

To diagnose: open your search on yad2.co.il, open the browser DevTools
"Network" tab, filter by "Fetch/XHR", and look at the request to
gw.yad2.co.il — its URL and JSON response tell you exactly what to use here.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import requests

log = logging.getLogger(__name__)

GATEWAY_BASE = "https://gw.yad2.co.il/realestate-feed"
ITEM_URL = "https://www.yad2.co.il/item/{token}"

# Look like a real browser. A fresh, real cookie (copied from your browser)
# may be required when PerimeterX is being aggressive; see README.
DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://www.yad2.co.il",
    "Referer": "https://www.yad2.co.il/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


@dataclass
class Listing:
    id: str
    title: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    neighborhood: Optional[str] = None
    price: Optional[str] = None
    rooms: Optional[str] = None
    size: Optional[str] = None
    floor: Optional[str] = None
    agency: Optional[str] = None
    image: Optional[str] = None
    url: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None
    # Filled in by scoring.annotate_scores after a batch is fetched.
    score: Optional[int] = None
    score_line: Optional[str] = None

    @classmethod
    def from_raw(cls, item: Dict[str, Any]) -> Optional["Listing"]:
        token = _first(item, ["token", "orderId", "id", "adNumber", "link_token"])
        if token is None:
            return None
        token = str(token)

        # Current Yad2 shape: nested address / additionalDetails / metaData.
        details = item.get("additionalDetails") or {}
        meta = item.get("metaData") or {}
        prop = (details.get("property") or {}).get("text")

        rooms = _deep_first(item, ["roomsCount", "rooms", "Rooms_text",
                                   "rooms_text", "room"])
        size = _deep_first(item, ["squareMeter", "square_meters",
                                  "SquareMeter", "size"])
        title = _first(item, ["title", "title_1", "title_2", "heading",
                              "subtitle"]) or prop

        agency = None
        customer = item.get("customer")
        if isinstance(customer, dict):
            agency = customer.get("agencyName")

        return cls(
            id=token,
            title=_clean(title),
            address=_build_address(item),
            city=_clean(_addr_field(item, "city")),
            neighborhood=_clean(_addr_field(item, "neighborhood")),
            price=_format_price(_first(item, ["price", "Price"])),
            rooms=_clean(rooms),
            size=_clean(size),
            floor=_clean(_addr_field(item, "house", "floor")),
            agency=_clean(agency),
            image=_clean(meta.get("coverImage")),
            url=ITEM_URL.format(token=token),
            raw=item,
        )


class Yad2Client:
    def __init__(self, cookie: Optional[str] = None, timeout: int = 30) -> None:
        self._session = requests.Session()
        self._session.headers.update(DEFAULT_HEADERS)
        if cookie:
            self._session.headers["Cookie"] = cookie
        self._timeout = timeout

    def fetch(self, search_url: str) -> List[Listing]:
        category, params = _parse_search_url(search_url)
        endpoint = f"{GATEWAY_BASE}/{category}/map"

        log.debug("GET %s params=%s", endpoint, params)
        resp = self._session.get(endpoint, params=params, timeout=self._timeout)

        if resp.status_code == 403 or "PerimeterX" in resp.text[:2000]:
            raise Yad2Blocked(
                "Yad2 returned a block/captcha page (403 / PerimeterX). "
                "Provide a fresh YAD2_COOKIE from your browser, slow down "
                "polling, or switch to the Playwright approach (see README)."
            )
        resp.raise_for_status()

        try:
            data = resp.json()
        except ValueError:
            raise Yad2Blocked(
                "Yad2 did not return JSON (likely a challenge page). "
                "See README troubleshooting."
            )

        items = _extract_items(data)
        listings: List[Listing] = []
        for it in items:
            lst = Listing.from_raw(it)
            if lst is not None:
                listings.append(lst)
        log.info("Fetched %d listings from %s", len(listings), category)
        from .scoring import annotate_scores
        annotate_scores(listings, search_url)
        return listings


class Yad2Blocked(RuntimeError):
    """Raised when Yad2 serves an anti-bot challenge instead of data."""


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def _parse_search_url(search_url: str):
    """Return (category, query_params_dict) from a yad2 search URL.

    e.g. https://www.yad2.co.il/realestate/rent?city=5000&rooms=3-3
         -> ("rent", {"city": "5000", "rooms": "3-3"})
    """
    parsed = urlparse(search_url)
    path = parsed.path.lower()
    if "forsale" in path:
        category = "forsale"
    elif "rent" in path:
        category = "rent"
    else:
        # Default; adjust if you search a different section.
        category = "rent"

    # parse_qs gives lists; flatten to single values for requests.
    params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    return category, params


def _extract_items(data: Any) -> List[Dict[str, Any]]:
    """Find the list of listing objects inside Yad2's JSON, defensively.

    Tries known locations first, then falls back to a recursive search for
    the largest list of dicts that look like listings.
    """
    # Current Yad2 shape: listings live under the Next.js feed, split into
    # buckets (private / agency / and sometimes promoted tiers). Concatenate
    # every list bucket found under .../pageProps/feed.
    feed = _dig(data, ("props", "pageProps", "feed"))
    if isinstance(feed, dict):
        items: List[Dict[str, Any]] = []
        for value in feed.values():
            if isinstance(value, list):
                items.extend(x for x in value if isinstance(x, dict))
        if items:
            return items

    # Older/alternate shapes seen across Yad2 API versions.
    known_paths = [
        ("data", "markers"),
        ("data", "feed", "feed_items"),
        ("data", "feed_items"),
        ("markers",),
        ("feed", "feed_items"),
    ]
    for path in known_paths:
        node = _dig(data, path)
        if isinstance(node, list) and node:
            return [x for x in node if isinstance(x, dict)]

    # Fallback: recursively find the longest list of listing-like dicts.
    # Require price/address (not just a title) so we don't grab filter
    # dropdowns or other id+title lookup lists.
    best: List[Dict[str, Any]] = []

    def looks_like_listing(d: Dict[str, Any]) -> bool:
        keys = set(d.keys())
        has_id = bool(keys & {"token", "orderId", "id", "adNumber", "link_token"})
        has_info = bool(keys & {"price", "Price", "address", "row_1"})
        return has_id and has_info

    def walk(node: Any) -> None:
        nonlocal best
        if isinstance(node, list):
            dicts = [x for x in node if isinstance(x, dict)]
            if dicts and sum(looks_like_listing(d) for d in dicts) >= max(1, len(dicts) // 2):
                if len(dicts) > len(best):
                    best = dicts
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(data)
    return best


def _dig(node: Any, path) -> Any:
    """Walk a dict path, returning None if any key is missing."""
    for key in path:
        if isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return None
    return node


def _addr_field(item: Dict[str, Any], *keys) -> Optional[Any]:
    """Read address.<k1>[.<k2>...] returning the .text/.name/leaf value."""
    node = _dig(item, ("address",) + keys)
    if isinstance(node, dict):
        return node.get("text") or node.get("name") or node.get("number")
    return node


def _first(item: Dict[str, Any], keys: List[str]) -> Optional[Any]:
    for k in keys:
        if k in item and item[k] not in (None, "", []):
            return item[k]
    return None


def _deep_first(item: Dict[str, Any], keys: List[str]) -> Optional[Any]:
    """Like _first but also peeks one level into nested dicts."""
    val = _first(item, keys)
    if val is not None:
        return val
    for v in item.values():
        if isinstance(v, dict):
            nested = _first(v, keys)
            if nested is not None:
                return nested
    return None


def _build_address(item: Dict[str, Any]) -> Optional[str]:
    addr = item.get("address")
    if isinstance(addr, dict):
        street = _text(addr.get("street"))
        house_num = _dig(addr, ("house", "number"))
        city = _text(addr.get("city"))
        line = None
        if street:
            line = f"{street} {house_num}".strip() if house_num else street
        # Prefer "street, city"; fall back to neighborhood/area for map ads.
        tail = city or _text(addr.get("neighborhood")) or _text(addr.get("area"))
        parts = [p for p in (line, tail) if p]
        if parts:
            return ", ".join(parts)
    if isinstance(addr, str) and addr:
        return addr
    # Older flat shape.
    flat = _first(item, ["row_1", "title_1", "neighborhood", "city"])
    return _clean(flat)


def _text(node: Any) -> Optional[str]:
    if isinstance(node, dict):
        return node.get("text") or node.get("name")
    if isinstance(node, str):
        return node or None
    return None


def _format_price(price: Any) -> Optional[str]:
    if price is None:
        return None
    if isinstance(price, (int, float)):
        return f"{int(price):,} ₪"
    s = str(price).strip()
    return s or None


def _clean(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    return s or None
