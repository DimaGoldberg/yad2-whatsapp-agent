"""Fetch Yad2 listings by driving a real Chromium browser (Playwright).

This is the robust fallback when the plain-HTTP JSON client gets blocked by
PerimeterX (redirect to validate.perfdrive.com / a challenge page). A real
browser executes the anti-bot JavaScript challenge, so the page loads its data
normally. We capture that data two ways and parse whichever has listings:

  1. Network capture: any response from gw.yad2.co.il/realestate-feed/* that
     the page itself loads (this carries valid PerimeterX cookies).
  2. __NEXT_DATA__: Yad2 is a Next.js app; server-rendered listings are
     embedded in the page's __NEXT_DATA__ <script> JSON.

A persistent browser profile (user_data_dir) keeps PerimeterX cookies between
runs, which dramatically reduces re-challenges. If you still get blocked, run
once with YAD2_HEADLESS=0 and solve the captcha by hand — the solved cookie is
stored in the profile and reused.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List

from .yad2 import Listing, Yad2Blocked, _extract_items

log = logging.getLogger(__name__)

PROFILE_DIR = os.getenv("YAD2_PROFILE_DIR", ".browser_profile")

# Injected before any page script runs, to hide the usual automation tells that
# Radware / PerimeterX fingerprint on. We deliberately do NOT override the
# user-agent: Playwright's real UA already matches the bundled Chromium, and a
# mismatch is itself a detection signal.
STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['he-IL', 'he', 'en-US', 'en']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
window.chrome = window.chrome || {runtime: {}};
const origQuery = window.navigator.permissions && window.navigator.permissions.query;
if (origQuery) {
  window.navigator.permissions.query = (p) => (
    p && p.name === 'notifications'
      ? Promise.resolve({state: Notification.permission})
      : origQuery(p)
  );
}
"""

# JS run in the page to fetch a same-origin-authorized URL and return its JSON.
_FETCH_JS = """
async (url) => {
  try {
    const r = await fetch(url, { headers: { 'accept': 'application/json' } });
    const t = await r.text();
    let body; try { body = JSON.parse(t); } catch { body = t.slice(0, 300); }
    return { ok: r.ok, status: r.status, body };
  } catch (e) { return { ok: false, error: String(e) }; }
}
"""


def _import_playwright():
    """Prefer Patchright (defeats Radware); fall back to plain Playwright."""
    try:
        from patchright.sync_api import sync_playwright
        return sync_playwright, True
    except ImportError:
        from playwright.sync_api import sync_playwright
        return sync_playwright, False


class Yad2PlaywrightClient:
    def __init__(self, headless: bool = True, channel: str = None,
                 nav_timeout_ms: int = 45000) -> None:
        self._headless = headless
        self._channel = channel
        self._nav_timeout = nav_timeout_ms

    def _new_context(self, p, using_patchright: bool):
        launch_kwargs = dict(
            user_data_dir=PROFILE_DIR,
            headless=self._headless,
            locale="he-IL",
            timezone_id="Asia/Jerusalem",
        )
        if not using_patchright:
            # These help vanilla Playwright a little; Patchright handles stealth
            # itself and extra flags/injection can *hurt* it.
            launch_kwargs["viewport"] = {"width": 1366, "height": 900}
            launch_kwargs["args"] = [
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
            ]
        else:
            launch_kwargs["no_viewport"] = True
        # Optionally drive the user's real Google Chrome (channel="chrome"),
        # which passes Radware more reliably than bundled Chromium.
        channel = self._channel or os.getenv("YAD2_CHANNEL")
        if channel:
            launch_kwargs["channel"] = channel
        context = p.chromium.launch_persistent_context(**launch_kwargs)
        if not using_patchright:
            context.add_init_script(STEALTH_JS)
        return context

    def autocomplete(self, query: str) -> Optional[Dict[str, Any]]:
        """Resolve a place name via Yad2's address-autocomplete API.

        Returns the parsed JSON ({cities, hoods, areas, ...}) or None.
        """
        from urllib.parse import quote
        sync_playwright, using_patchright = _import_playwright()
        endpoint = "https://gw.yad2.co.il/address-autocomplete/realestate/v2?text="
        with sync_playwright() as p:
            context = self._new_context(p, using_patchright)
            page = context.new_page()
            try:
                page.goto("https://www.yad2.co.il/realestate/rent",
                          wait_until="domcontentloaded", timeout=self._nav_timeout)
                self._wait_for_content(page)  # let the challenge clear
                result = page.evaluate(_FETCH_JS, endpoint + quote(query))
            finally:
                context.close()
        if isinstance(result, dict) and result.get("ok") \
                and isinstance(result.get("body"), dict):
            return result["body"]
        log.warning("autocomplete(%r) returned no JSON: %s", query, result)
        return None

    ITEM_API = "https://gw.yad2.co.il/realestate-item/{token}"

    def fetch_item_details(self, tokens: List[str]) -> Dict[str, Dict[str, Any]]:
        """Full per-item JSON (parkingSpacesCount, inProperty amenities, …).

        The map feed's markers are thin (most carry no tags), so reports
        enrich their picks here: one browser session, then a fast
        same-origin gateway fetch per token. Returns {token: data}.
        """
        if not tokens:
            return {}
        sync_playwright, using_patchright = _import_playwright()
        out: Dict[str, Dict[str, Any]] = {}
        with sync_playwright() as p:
            context = self._new_context(p, using_patchright)
            page = context.new_page()
            try:
                page.goto("https://www.yad2.co.il/realestate/forsale",
                          wait_until="domcontentloaded",
                          timeout=self._nav_timeout)
                self._wait_for_content(page)
                for t in tokens:
                    try:
                        res = page.evaluate(_FETCH_JS,
                                            self.ITEM_API.format(token=t))
                    except Exception:
                        continue
                    body = res.get("body") if isinstance(res, dict) else None
                    if isinstance(body, dict) \
                            and isinstance(body.get("data"), dict):
                        out[t] = body["data"]
            finally:
                context.close()
        log.info("Fetched item details for %d/%d tokens", len(out), len(tokens))
        return out

    def fetch(self, search_url: str) -> List[Listing]:
        sync_playwright, using_patchright = _import_playwright()
        captured: List[Dict[str, Any]] = []

        with sync_playwright() as p:
            context = self._new_context(p, using_patchright)
            page = context.new_page()

            def on_response(resp) -> None:
                if "realestate-feed" not in resp.url:
                    return
                try:
                    if "application/json" in (resp.headers.get("content-type") or ""):
                        captured.append(resp.json())
                except Exception:
                    pass

            page.on("response", on_response)

            blocked = False
            try:
                page.goto(search_url, wait_until="domcontentloaded",
                          timeout=self._nav_timeout)
                blocked = self._wait_for_content(page)
                next_data = self._read_next_data(page)
            finally:
                body = ""
                title = ""
                try:
                    body = page.content()
                    title = page.title()
                except Exception:
                    pass
                context.close()

        # Prefer captured network JSON; fall back to embedded __NEXT_DATA__.
        listings = self._parse_first_nonempty(captured)
        if not listings and next_data:
            listings = self._to_listings(_extract_items(next_data))

        if not listings:
            low = (body + " " + title).lower()
            if blocked or any(k in low for k in
                              ("perimeterx", "perfdrive", "radware", "captcha")):
                raise Yad2Blocked(
                    "Yad2 served an anti-bot challenge (Radware/PerimeterX). "
                    "Headless browsers are often detected. Fix: run once with "
                    "YAD2_HEADLESS=0 on a machine with a display, let the page "
                    "load fully (solve a captcha if shown); the clearance cookie "
                    "is saved in the browser profile and reused afterwards."
                )
            log.warning("No listings parsed. Yad2's data shape may have changed; "
                        "see README 'If parsing returns 0 listings'.")
        log.info("Playwright fetched %d listings", len(listings))
        from .scoring import annotate_scores
        annotate_scores(listings, search_url)
        return listings

    # ------------------------------------------------------------------ #
    def _wait_for_content(self, page, total_ms: int = 20000) -> bool:
        """Wait for real listing content, letting a JS challenge auto-clear.

        Returns True if the page still looks like an anti-bot challenge.
        """
        selectors = ('[data-testid="feed-item"]', "[data-nagish]",
                     "div[class*='feed']", "#__NEXT_DATA__")
        waited = 0
        step = 1000
        while waited < total_ms:
            title = ""
            try:
                title = (page.title() or "").lower()
            except Exception:
                pass
            challenged = ("radware" in title or "moment" in title
                          or "just a" in title)
            if not challenged:
                for sel in selectors:
                    try:
                        if page.query_selector(sel):
                            return False
                    except Exception:
                        pass
            page.wait_for_timeout(step)
            waited += step
        # Timed out; report whether we're still stuck on a challenge title.
        try:
            return "radware" in (page.title() or "").lower()
        except Exception:
            return False

    @staticmethod
    def _read_next_data(page):
        try:
            txt = page.eval_on_selector(
                "#__NEXT_DATA__", "el => el.textContent"
            )
            return json.loads(txt) if txt else None
        except Exception:
            return None

    def _parse_first_nonempty(self, payloads: List[Dict[str, Any]]) -> List[Listing]:
        for data in payloads:
            listings = self._to_listings(_extract_items(data))
            if listings:
                return listings
        return []

    @staticmethod
    def _to_listings(items: List[Dict[str, Any]]) -> List[Listing]:
        out: List[Listing] = []
        for it in items:
            lst = Listing.from_raw(it)
            if lst is not None:
                out.append(lst)
        return out
