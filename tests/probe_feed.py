"""Probe Yad2's internal real-estate feed API directly (from the browser),
to find an endpoint that actually honors city/neighborhood filtering.

    $env:YAD2_CHANNEL="chrome"; py tests/probe_feed.py
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.yad2_playwright import _FETCH_JS, _import_playwright

PROFILE_DIR = os.getenv("YAD2_PROFILE_DIR", ".browser_profile")

# Location params for אזורי חן (hood 1490) in Tel Aviv, 4 rooms, <=11000.
QS = "city=5000&neighborhood=1490&minRooms=4&maxRooms=4&price=0-11000"
BASE = "https://gw.yad2.co.il/realestate-feed/rent/"
CANDIDATES = [BASE + p + "?" + QS for p in ("map", "feed", "markers", "")]


def summarize(body):
    """Return (count, sample_neighborhoods) by hunting for listing-ish lists."""
    from src.yad2 import _extract_items
    items = _extract_items(body) if isinstance(body, (dict, list)) else []
    hoods = []
    for it in items[:60]:
        addr = it.get("address") or {}
        n = addr.get("neighborhood")
        if isinstance(n, dict):
            n = n.get("text")
        hoods.append(n)
    return len(items), hoods


def main():
    out = {}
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
        page.goto("https://www.yad2.co.il/realestate/rent",
                  wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        for url in CANDIDATES:
            res = page.evaluate(_FETCH_JS, url)
            entry = {"status": res.get("status"), "ok": res.get("ok"),
                     "error": res.get("error")}
            if res.get("ok") and isinstance(res.get("body"), (dict, list)):
                cnt, hoods = summarize(res["body"])
                entry["item_count"] = cnt
                entry["sample_neighborhoods"] = hoods[:20]
                if isinstance(res["body"], dict):
                    entry["top_keys"] = list(res["body"].keys())
            out[url] = entry
            print(f"\n{url}\n  status={entry['status']} items={entry.get('item_count')}")
            print("  neighborhoods:", entry.get("sample_neighborhoods"))
        ctx.close()
    with open("feed_probe.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print("\nWrote feed_probe.json")


if __name__ == "__main__":
    main()
