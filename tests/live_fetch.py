"""Manual live check: fetch one search via Playwright, print results.

Usage:
    py tests/live_fetch.py "<yad2 search url>"
    YAD2_HEADLESS=0 py tests/live_fetch.py "<url>"   # show the browser
"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.yad2_playwright import Yad2PlaywrightClient

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")

URL = sys.argv[1] if len(sys.argv) > 1 else (
    "https://www.yad2.co.il/realestate/rent/tel-aviv-area?"
    "minRooms=4&maxRooms=4&imageOnly=1&parking=1&elevator=1&airConditioner=1"
    "&balcony=1&shelter=1&zoom=14&area=1&city=5000&neighborhood=195"
)

headless = os.getenv("YAD2_HEADLESS", "1") not in ("0", "false", "False")
client = Yad2PlaywrightClient(headless=headless)
listings = client.fetch(URL)

print(f"\n=== {len(listings)} listings ===")
for l in listings[:10]:
    print(f"- [{l.id}] {l.address or '?'} | {l.price or '?'} | "
          f"{l.rooms or '?'} rooms | {l.url}")
