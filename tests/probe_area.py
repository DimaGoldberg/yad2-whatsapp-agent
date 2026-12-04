"""Probe Yad2's address-autocomplete API to learn how areas/cities map to IDs.

Runs inside the authenticated browser (so it passes Radware), calls a few
candidate autocomplete endpoints with sample queries, and saves whatever
returns JSON to area_probe.json for inspection.

    $env:YAD2_CHANNEL="chrome"; py tests/probe_area.py
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from patchright.sync_api import sync_playwright
except ImportError:
    from playwright.sync_api import sync_playwright

PROFILE_DIR = os.getenv("YAD2_PROFILE_DIR", ".browser_profile")

CANDIDATES = [
    "https://gw.yad2.co.il/address-autocomplete/realestate/v2?text=",
    "https://gw.yad2.co.il/address-autocomplete/realestate/v1?text=",
    "https://gw.yad2.co.il/address-autocomplete/realestate?text=",
    "https://gw.yad2.co.il/address_autocomplete/realestate/v2?text=",
]
# Queries can be passed on the command line, else a default sample set is used.
QUERIES = sys.argv[1:] or ["תל אביב", "ירושלים", "חיפה", "רמת גן",
                           "רמת אביב", "פלורנטין"]

# JS that fetches a URL from the page origin and returns {ok,status,body|error}.
FETCH_JS = """
async (url) => {
  try {
    const r = await fetch(url, { headers: { 'accept': 'application/json' } });
    const t = await r.text();
    let body; try { body = JSON.parse(t); } catch { body = t.slice(0, 400); }
    return { ok: r.ok, status: r.status, body };
  } catch (e) { return { ok: false, error: String(e) }; }
}
"""


def main():
    out = {"working_endpoint": None, "samples": {}, "candidate_status": {}}
    with sync_playwright() as p:
        kw = dict(user_data_dir=PROFILE_DIR, headless=False,
                  locale="he-IL", timezone_id="Asia/Jerusalem", no_viewport=True)
        if os.getenv("YAD2_CHANNEL"):
            kw["channel"] = os.getenv("YAD2_CHANNEL")
        ctx = p.chromium.launch_persistent_context(**kw)
        page = ctx.new_page()
        page.goto("https://www.yad2.co.il/realestate/rent",
                  wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)  # let the challenge clear

        # Find a working endpoint using the first query.
        for base in CANDIDATES:
            res = page.evaluate(FETCH_JS, base + QUERIES[0])
            out["candidate_status"][base] = {"ok": res.get("ok"),
                                             "status": res.get("status"),
                                             "error": res.get("error")}
            print(f"{base}\n   -> ok={res.get('ok')} status={res.get('status')} "
                  f"err={res.get('error')}")
            if res.get("ok") and isinstance(res.get("body"), (dict, list)):
                out["working_endpoint"] = base
                break

        if out["working_endpoint"]:
            base = out["working_endpoint"]
            print(f"\n✓ Working endpoint: {base}\nSampling queries...")
            for q in QUERIES:
                res = page.evaluate(FETCH_JS, base + q)
                out["samples"][q] = res.get("body")
        else:
            print("\n✗ No candidate endpoint worked. Falling back to network capture:")
            print("  Type a city into the Yad2 location box; watch DevTools Network.")

        ctx.close()

    with open("area_probe.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print("\nWrote area_probe.json")


if __name__ == "__main__":
    main()
