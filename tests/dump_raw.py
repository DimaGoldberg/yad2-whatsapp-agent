"""Explore Yad2's payloads to locate where real listings live.

Reuses the saved .browser_profile (clearance cookie).
Writes:
  - next_data.json : the full __NEXT_DATA__ blob
  - feeds.json     : all captured JSON XHR responses ({url, body})
and prints the JSON path(s) to any object that has a "price" key.

    $env:YAD2_CHANNEL="chrome"; py tests/dump_raw.py
"""
import json
import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from patchright.sync_api import sync_playwright
except ImportError:
    from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else (
    "https://www.yad2.co.il/realestate/rent/tel-aviv-area?"
    "minRooms=4&maxRooms=4&imageOnly=1&parking=1&elevator=1&airConditioner=1"
    "&balcony=1&shelter=1&zoom=14&area=1&city=5000&neighborhood=195"
)
PROFILE_DIR = os.getenv("YAD2_PROFILE_DIR", ".browser_profile")


def find_price_paths(node, path="$", hits=None, max_hits=8):
    """Return JSON paths to objects containing a 'price'-ish key."""
    if hits is None:
        hits = []
    if len(hits) >= max_hits:
        return hits
    if isinstance(node, dict):
        if any(k.lower() == "price" for k in node.keys()):
            hits.append((path, sorted(node.keys())))
        for k, v in node.items():
            find_price_paths(v, f"{path}.{k}", hits, max_hits)
    elif isinstance(node, list):
        for i, v in enumerate(node[:3]):  # first few of each list is enough
            find_price_paths(v, f"{path}[{i}]", hits, max_hits)
    return hits


captured = []
with sync_playwright() as p:
    kwargs = dict(user_data_dir=PROFILE_DIR, headless=False,
                  locale="he-IL", timezone_id="Asia/Jerusalem", no_viewport=True)
    if os.getenv("YAD2_CHANNEL"):
        kwargs["channel"] = os.getenv("YAD2_CHANNEL")
    ctx = p.chromium.launch_persistent_context(**kwargs)
    page = ctx.new_page()

    def on_response(r):
        try:
            ct = r.headers.get("content-type") or ""
            if "application/json" in ct and "yad2" in r.url:
                captured.append({"url": r.url, "body": r.json()})
        except Exception:
            pass
    page.on("response", on_response)

    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    print("Loaded. Waiting 12s for XHRs to settle...")
    page.wait_for_timeout(12000)

    # Full __NEXT_DATA__
    next_data = None
    el = page.query_selector("#__NEXT_DATA__")
    if el:
        try:
            next_data = json.loads(el.text_content() or "{}")
        except Exception:
            next_data = None
    with open("next_data.json", "w", encoding="utf-8") as fh:
        json.dump(next_data or {"note": "no __NEXT_DATA__"}, fh,
                  ensure_ascii=False, indent=2)
    with open("feeds.json", "w", encoding="utf-8") as fh:
        json.dump(captured, fh, ensure_ascii=False, indent=2)

    print(f"\nCaptured {len(captured)} JSON responses:")
    for c in captured:
        print("  -", c["url"][:120])

    print("\nPrice-bearing paths in __NEXT_DATA__:")
    for path, keys in find_price_paths(next_data):
        print(f"  {path}\n     keys={keys}")

    print("\nPrice-bearing paths in captured feeds:")
    for path, keys in find_price_paths(captured):
        print(f"  {path}\n     keys={keys}")

    print("\nFiles written: next_data.json, feeds.json")
    ctx.close()
