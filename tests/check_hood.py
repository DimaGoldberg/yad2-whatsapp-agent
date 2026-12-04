"""Fetch the saved filter and report each listing's neighborhood + ad type,
so we can see whether out-of-hood results are leaking (and why).

    $env:YAD2_CHANNEL="chrome"; py tests/check_hood.py
    $env:YAD2_CHANNEL="chrome"; py tests/check_hood.py "<url>"
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.yad2_playwright import Yad2PlaywrightClient

DEFAULT = ("https://www.yad2.co.il/realestate/rent?city=5000&area=1&topArea=2"
           "&neighborhood=1490&minRooms=4&maxRooms=4&price=0-11000")
url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT

headless = os.getenv("YAD2_HEADLESS", "0") not in ("0", "false", "False")
client = Yad2PlaywrightClient(headless=headless, channel=os.getenv("YAD2_CHANNEL"))
listings = client.fetch(url)

rows = []
for l in listings:
    raw = l.raw or {}
    addr = raw.get("address") or {}
    hood = (addr.get("neighborhood") or {}).get("text")
    rows.append({
        "adType": raw.get("adType"),
        "neighborhood": hood,
        "address": l.address,
        "rooms": l.rooms,
        "price": l.price,
        "url": l.url,
    })

print(f"\n=== {len(rows)} listings for the saved filter ===")
for r in rows:
    print(f"  [{r['adType'] or '?':10}] {r['neighborhood'] or '?'} | "
          f"{r['address']} | {r['rooms']}r {r['price']}")

with open("hood_check.json", "w", encoding="utf-8") as fh:
    json.dump({"url": url, "rows": rows}, fh, ensure_ascii=False, indent=2)
print("\nWrote hood_check.json")
