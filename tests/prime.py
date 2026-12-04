"""Interactive: open a visible browser, let YOU clear the Yad2 challenge.

Run this once (headed). A Chrome window opens on your Yad2 search. If Radware
shows a captcha / "verify you are human", solve it in the window. The script
polls until real listing data appears, tells you what it sees, and keeps the
browser profile so the clearance cookie is reused by the bot afterwards.

    py tests/prime.py
    py tests/prime.py "<your yad2 search url>"

Uses YAD2_CHANNEL if set (e.g. YAD2_CHANNEL=chrome to use real Chrome).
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
    print("(using patchright backend)")
    USING_PATCHRIGHT = True
except ImportError:
    from playwright.sync_api import sync_playwright
    USING_PATCHRIGHT = False

from src.yad2 import _extract_items, Listing

URL = sys.argv[1] if len(sys.argv) > 1 else (
    "https://www.yad2.co.il/realestate/rent/tel-aviv-area?"
    "minRooms=4&maxRooms=4&imageOnly=1&parking=1&elevator=1&airConditioner=1"
    "&balcony=1&shelter=1&zoom=14&area=1&city=5000&neighborhood=195"
)
PROFILE_DIR = os.getenv("YAD2_PROFILE_DIR", ".browser_profile")

captured = []

with sync_playwright() as p:
    kwargs = dict(
        user_data_dir=PROFILE_DIR, headless=False,
        locale="he-IL", timezone_id="Asia/Jerusalem",
    )
    if USING_PATCHRIGHT:
        kwargs["no_viewport"] = True
    else:
        kwargs["viewport"] = {"width": 1366, "height": 900}
        kwargs["args"] = ["--disable-blink-features=AutomationControlled"]
    if os.getenv("YAD2_CHANNEL"):
        kwargs["channel"] = os.getenv("YAD2_CHANNEL")
    ctx = p.chromium.launch_persistent_context(**kwargs)
    page = ctx.new_page()

    def on_response(r):
        if "realestate-feed" in r.url:
            try:
                if "application/json" in (r.headers.get("content-type") or ""):
                    captured.append(r.json())
                    print(f"  [captured feed response] {r.status} {r.url[:90]}")
            except Exception:
                pass
    page.on("response", on_response)

    print(f"Opening: {URL}")
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    print("Window is open. If you see a captcha / 'verify you are human',")
    print("solve it in the browser window now. Watching for listings...\n")

    deadline = time.time() + 180
    found = None
    while time.time() < deadline:
        try:
            title = page.title()
        except Exception:
            title = "?"
        # Try embedded data.
        items = []
        for data in captured:
            items = _extract_items(data)
            if items:
                break
        if not items:
            nd_el = page.query_selector("#__NEXT_DATA__")
            if nd_el:
                try:
                    nd = json.loads(nd_el.text_content() or "{}")
                    items = _extract_items(nd)
                except Exception:
                    items = []
        listings = [x for x in (Listing.from_raw(i) for i in items) if x]
        safe_title = (title or "").encode("ascii", "replace").decode()
        print(f"  t+{int(time.time()-deadline+180):>3}s  title={safe_title[:40]!r:42}  "
              f"listings_found={len(listings)}")
        if listings:
            found = listings
            break
        time.sleep(5)

    if found:
        print(f"\n[SUCCESS] {len(found)} listings parsed. Sample:")
        for l in found[:5]:
            print(f"   [{l.id}] {l.address} | {l.price} | {l.rooms} rooms")
        print("\nThe clearance cookie is saved. You can close the window.")
    else:
        print("\n[FAILED] No listings after 3 min. Screenshot -> prime_debug.png")
        try:
            page.screenshot(path="prime_debug.png")
        except Exception:
            pass
        print("Tell Claude what you saw in the window (captcha? blank? listings?).")

    try:
        input("\nPress Enter here to close the browser...")
    except EOFError:
        pass
    ctx.close()
