"""Diagnostics: what does Yad2 actually return to our browser?"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else (
    "https://www.yad2.co.il/realestate/rent/tel-aviv-area?"
    "minRooms=4&maxRooms=4&imageOnly=1&parking=1&elevator=1&airConditioner=1"
    "&balcony=1&shelter=1&zoom=14&area=1&city=5000&neighborhood=195"
)
headless = os.getenv("YAD2_HEADLESS", "1") not in ("0", "false", "False")

feed_urls = []
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=".browser_profile", headless=headless,
        locale="he-IL", viewport={"width": 1366, "height": 900},
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
        args=["--disable-blink-features=AutomationControlled"],
    )
    page = ctx.new_page()
    page.on("response", lambda r: feed_urls.append((r.status, r.url))
            if ("yad2" in r.url and ("feed" in r.url or "api" in r.url)) else None)

    page.goto(URL, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(6000)

    print("FINAL URL:", page.url)
    print("TITLE    :", page.title())

    nd = page.eval_on_selector("#__NEXT_DATA__", "el => el.textContent",
                               ) if page.query_selector("#__NEXT_DATA__") else None
    if nd:
        data = json.loads(nd)
        print("NEXT_DATA top keys:", list(data.keys()))
        pp = data.get("props", {}).get("pageProps", {})
        print("pageProps keys    :", list(pp.keys())[:30])
    else:
        print("NO __NEXT_DATA__ found")

    print("\nFEED-ish responses seen:")
    for status, u in feed_urls[:40]:
        print(f"  {status}  {u[:140]}")

    body = page.content()
    print("\nBODY LENGTH:", len(body))
    low = body.lower()
    for kw in ("perimeterx", "perfdrive", "captcha", "px-captcha",
               "are you a human", "feed-item", "feeditem"):
        if kw in low:
            print("  contains:", kw)

    page.screenshot(path="debug_page.png", full_page=False)
    print("\nScreenshot saved: debug_page.png")
    ctx.close()
