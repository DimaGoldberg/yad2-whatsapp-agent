"""Navigate a filtered Yad2 page and capture the exact feed API requests it
makes (full URLs + response sizes + sample neighborhoods), so we can see the
real API contract and whether location filtering is actually sent.

    $env:YAD2_CHANNEL="chrome"; py tests/probe_capture.py
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.yad2 import _extract_items
from src.yad2_playwright import _import_playwright

PROFILE_DIR = os.getenv("YAD2_PROFILE_DIR", ".browser_profile")
PAGE = ("https://www.yad2.co.il/realestate/rent?city=5000&neighborhood=1490"
        "&minRooms=4&maxRooms=4&price=0-11000")


def main():
    captured = []
    sync_playwright, using_patchright = _import_playwright()
    with sync_playwright() as p:
        kw = dict(user_data_dir=PROFILE_DIR, headless=False,
                  locale="he-IL", timezone_id="Asia/Jerusalem")
        if using_patchright:
            kw["no_viewport"] = True
        if os.getenv("YAD2_CHANNEL"):
            kw["channel"] = os.getenv("YAD2_CHANNEL")
        ctx = p.chromium.launch_persistent_context(**kw)
        page = ctx.new_page()

        def on_response(resp):
            u = resp.url
            if "realestate-feed" not in u and "feed-search" not in u:
                return
            rec = {"url": u, "status": resp.status}
            try:
                if "application/json" in (resp.headers.get("content-type") or ""):
                    body = resp.json()
                    items = _extract_items(body)
                    rec["item_count"] = len(items)
                    hoods = []
                    for it in items[:60]:
                        n = (it.get("address") or {}).get("neighborhood")
                        hoods.append(n.get("text") if isinstance(n, dict) else n)
                    rec["neighborhoods"] = hoods
            except Exception as e:
                rec["parse_error"] = str(e)
            captured.append(rec)

        page.on("response", on_response)
        page.goto(PAGE, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(9000)  # let XHRs fire
        ctx.close()

    from collections import Counter
    for rec in captured:
        print("\n", rec["url"][:160])
        print("   status=%s items=%s" % (rec.get("status"), rec.get("item_count")))
        if rec.get("neighborhoods"):
            print("   neighborhoods:", dict(Counter(rec["neighborhoods"])))
    with open("capture_probe.json", "w", encoding="utf-8") as fh:
        json.dump(captured, fh, ensure_ascii=False, indent=2)
    print(f"\nCaptured {len(captured)} feed requests -> capture_probe.json")


if __name__ == "__main__":
    main()
