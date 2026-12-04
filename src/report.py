"""Daily bargain reports: top-scored Tel Aviv buy listings → Telegram.

Each report fetches its whole market slice (not just new listings — this is
a digest, not an alert), scores everything, and sends the top-N bargain
scores to the admin Telegram chat.

Run:  py -m src.report                    # all reports
      py -m src.report premium            # one report by key
      py -m src.report --dry-run          # print instead of sending

Scheduled via run-report.bat + Windows Task Scheduler.
"""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from dotenv import load_dotenv

from .notifier import format_listing
from .yad2_playwright import Yad2PlaywrightClient

log = logging.getLogger("yad2report")

# bBox for center+north Tel Aviv so the 200-listing feed cap is spent there
# (southern edge ~Neve Tzedek; Jaffa's coast falls west/south of it).
TLV_BBOX = "&bBox=32.052,34.755,32.155,34.850&zoom=12"
FORSALE = "https://www.yad2.co.il/realestate/forsale?topArea=2&area=1&city=5000"

# Premium = penthouse/roof (top floor) or private home, matched against
# additionalDetails.property.text.
PREMIUM_TYPES = ("פנטהאוז", "דירת גג", "בית פרטי", "קוטג'")

# Optional narrowing of a premium report to one property type:
# yad2 property param (5=בית פרטי/קוטג', 6=גג/פנטהאוז), text matches, label.
PROPERTY_CHOICES = {
    "house": ("5", ("בית פרטי", "קוטג'"), "private home"),
    "penthouse": ("6", ("פנטהאוז", "דירת גג"), "penthouse"),
}

# South TLV / Jaffa exclusions ("center + north only"). Matched as substrings
# against the neighborhood text; "יפו" also catches צפון יפו, יפו ג'/ד' etc.
SOUTH_HOODS = (
    "יפו", "עג'מי", "אג'מי", "צהלון", "גבעת עלייה", "המושבה האמריקאית",
    "פלורנטין", "שפירא", "נווה שאנן", "שכונת התקווה", "התקווה",
    "התקוה", "בית יעקב", "נווה צה\"ל", "עזרא",
    "כפר שלם", "קריית שלום", "קרית שלום", "יד אליהו", "נווה עופר", "דקר",
    "תל כביר", "אבו כביר", "נווה ברבור", "לבנה",
)
# Geometry fallback for listings with odd/missing neighborhood text. The
# south boundary is higher east of the Ayalon (lon > ~34.788), where the
# Hatikva / Ezra / Yad Eliyahu / Kfar Shalem block reaches lat ~32.06.
MIN_CENTER_LAT = 32.052
MIN_CENTER_LAT_EAST = 32.063
AYALON_LON = 34.788


def _is_center_north(lst) -> bool:
    hood = lst.neighborhood or ""
    if any(h in hood for h in SOUTH_HOODS):
        return False
    coords = ((lst.raw or {}).get("address") or {}).get("coords") or {}
    lat, lon = coords.get("lat"), coords.get("lon")
    if isinstance(lat, (int, float)):
        east = isinstance(lon, (int, float)) and lon > AYALON_LON
        return lat >= (MIN_CENTER_LAT_EAST if east else MIN_CENTER_LAT)
    return bool(hood)          # no coords, unknown-but-not-south hood: keep


@dataclass
class Report:
    key: str
    name: str
    url: str
    top_n: int
    min_price: int
    max_price: Optional[int] = None
    keep: Optional[Callable] = None      # extra client-side listing filter
    city_text: str = "תל אביב"           # keep listings whose city contains this
    geo: Optional[Callable] = None       # area filter (e.g. center+north TLV)
    min_parking: Optional[int] = None    # drop picks with a known lower count
    daily: bool = True                   # included in the scheduled no-args run


REPORTS = [
    # The buyer's own search: budget + must-have features in the URL
    # (minRooms/maxRooms=4, parking=2 → 2+ spots, shelter=1 → ממ"ד,
    # balcony=1 → מרפסת).
    Report(
        key="standard",
        name="TLV center+north · ≤₪5.5M · 4 rooms · 2 parking · ממ\"ד · balcony",
        url=(FORSALE + "&price=2000000-5500000"
             "&minRooms=4&maxRooms=4&parking=2&shelter=1&balcony=1" + TLV_BBOX),
        top_n=10,
        min_price=2_000_000,
        max_price=5_500_000,
        geo=lambda l: _is_center_north(l),
        min_parking=2,
    ),
    # Premium segment: penthouse (top floor) or private home, ≥2 parking
    # spots, same budget cap. property=6 גג/פנטהאוז, property=5 בית פרטי/קוטג'.
    Report(
        key="premium",
        name="TLV center+north premium ≤₪5.5M · penthouse / private home "
             "· 2+ parking",
        url=(FORSALE + "&property=5,6&price=2500000-5500000&parking=2"
             + TLV_BBOX),
        top_n=5,
        min_price=2_500_000,             # below this, premium ads are junk/scams
        max_price=5_500_000,
        keep=lambda l: any(t in (_prop_text(l) or "") for t in PREMIUM_TYPES),
        geo=lambda l: _is_center_north(l),
        min_parking=2,
    ),
    # Modi'in premium: penthouse (top floor) or private home/cottage,
    # ≥2 parking spots, ≤₪5M. city=1200 = מודיעין מכבים רעות.
    Report(
        key="modiin-premium",
        name="Modiin premium ≤₪5M · penthouse / private home · 2+ parking",
        url=("https://www.yad2.co.il/realestate/forsale?topArea=100&area=8"
             "&city=1200&property=5,6&price=1500000-5000000&parking=2"
             "&bBox=31.850,34.940,31.940,35.050&zoom=12"),
        top_n=5,
        min_price=1_500_000,
        max_price=5_000_000,
        keep=lambda l: any(t in (_prop_text(l) or "") for t in PREMIUM_TYPES),
        city_text="מודיעין",
        min_parking=2,
    ),
    # ------------------------------------------------------------------ #
    # RENT twins of the premium reports: same areas and premium filters
    # (penthouse / private home, verified 2+ parking), rent ≤₪12k.
    # On-demand only (daily=False) — `report tlv rent`, `report modiin rent`.
    # ------------------------------------------------------------------ #
    Report(
        key="premium-rent",
        name="TLV center+north premium RENT ≤₪12k · penthouse / private home"
             " · 2+ parking",
        url=("https://www.yad2.co.il/realestate/rent?topArea=2&area=1"
             "&city=5000&property=5,6&price=3000-12000&parking=2" + TLV_BBOX),
        top_n=5,
        min_price=3_000,
        max_price=12_000,
        keep=lambda l: any(t in (_prop_text(l) or "") for t in PREMIUM_TYPES),
        geo=lambda l: _is_center_north(l),
        min_parking=2,
        daily=False,
    ),
    Report(
        key="modiin-premium-rent",
        name="Modiin premium RENT ≤₪12k · penthouse / private home"
             " · 2+ parking",
        url=("https://www.yad2.co.il/realestate/rent?topArea=100&area=8"
             "&city=1200&property=5,6&price=2000-12000&parking=2"
             "&bBox=31.850,34.940,31.940,35.050&zoom=12"),
        top_n=5,
        min_price=2_000,
        max_price=12_000,
        keep=lambda l: any(t in (_prop_text(l) or "") for t in PREMIUM_TYPES),
        city_text="מודיעין",
        min_parking=2,
        daily=False,
    ),
]


def _prop_text(lst) -> Optional[str]:
    details = (lst.raw or {}).get("additionalDetails") or {}
    prop = details.get("property")
    return prop.get("text") if isinstance(prop, dict) else prop


def _in_budget(lst, rep: Report) -> bool:
    price = (lst.raw or {}).get("price")
    if not isinstance(price, (int, float)):
        return False
    return price >= rep.min_price and \
        (rep.max_price is None or price <= rep.max_price)


def report_by_key(key: str) -> Optional[Report]:
    return next((r for r in REPORTS if r.key == key), None)


def _dedup(listings):
    """Drop duplicate listings.

    The feed repeats items across buckets (promoted/platinum + regular), and
    the same property is sometimes posted under several tokens (multiple
    agents). Key on the token AND on the property's identity
    (price, size, rooms, street+house / neighborhood).
    """
    seen = set()
    out = []
    for l in listings:
        raw = l.raw or {}
        addr = raw.get("address") or {}
        street = addr.get("street")
        street = (street.get("text") if isinstance(street, dict) else street) or ""
        house = (addr.get("house") or {}).get("number") or ""
        details = raw.get("additionalDetails") or {}
        place = f"{street}|{house}" if street else (l.neighborhood or "")
        keys = [("id", l.id),
                ("prop", raw.get("price"), details.get("squareMeter"),
                 details.get("roomsCount"), place)]
        # Same price + size + exact map position = same property, even when
        # the duplicate ads disagree on rooms (seen live: 4 vs 6 rooms).
        coords = addr.get("coords") or {}
        lat, lon = coords.get("lat"), coords.get("lon")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            keys.append(("geo", raw.get("price"), details.get("squareMeter"),
                         round(lat, 5), round(lon, 5)))
        if any(k in seen for k in keys):
            continue
        seen.update(keys)
        out.append(l)
    return out


TELEGRAM_CHUNK = 3200          # stay under Telegram's 4096-char message cap


def build_report(client, rep: Report, top_n: Optional[int] = None,
                 prop_choice: Optional[str] = None,
                 all_listings: bool = False):
    """Fetch + score one report's market slice; return (header, bodies).

    prop_choice ("house" / "penthouse") narrows a premium report to one
    property type — both in the yad2 search itself and client-side.
    all_listings=True returns every match instead of the top-N, formatted
    compactly and chunked into a few messages instead of one per listing.
    """
    url, name, only_types = rep.url, rep.name, None
    if prop_choice:
        param, only_types, label = PROPERTY_CHOICES[prop_choice]
        url = url.replace("property=5,6", f"property={param}")
        name = f"{name} · {label} only"

    listings = client.fetch(url)          # scoring runs inside fetch
    in_city = [l for l in listings if l.city and rep.city_text in l.city]
    # Rent scores are peer-percentile based and need >=6 comparables; with
    # strict premium filters the pool is often smaller, so rent reports also
    # accept unscored listings (ranked last) instead of coming back empty.
    is_rent = "/rent" in rep.url
    picks = [l for l in in_city if _in_budget(l, rep)
             and (l.score is not None or is_rent)
             and (rep.geo is None or rep.geo(l))
             and (rep.keep is None or rep.keep(l))
             and (only_types is None or
                  any(t in (_prop_text(l) or "") for t in only_types))]
    picks.sort(key=lambda l: -(l.score if l.score is not None else -1))
    picks = _dedup(picks)

    # The map feed's markers are thin — pull full item JSON (parking count,
    # amenities) for the candidates. Keep a buffer beyond top-N so the
    # min_parking filter below can't leave the report short.
    limit = None if all_listings else (top_n or rep.top_n)
    if limit is not None:
        picks = picks[:max(limit * 2, limit + 5)]
    try:
        if hasattr(client, "fetch_item_details"):
            details = client.fetch_item_details([l.id for l in picks])
            for l in picks:
                if l.raw is not None and l.id in details:
                    l.raw["_item"] = details[l.id]
    except Exception:
        log.exception("item enrichment failed — sending without it")

    if rep.min_parking:
        # The search URL asks yad2 for parking>=N but the feed doesn't
        # enforce it reliably (seen live: matches with no parking data at
        # all) — so require a verified count from the item JSON. Only when
        # enrichment itself failed do we fall back to trusting the URL.
        def _enough_parking(l):
            item = (l.raw or {}).get("_item")
            if not item:
                return True
            p = (item.get("additionalDetails") or {}).get("parkingSpacesCount")
            if not isinstance(p, (int, float)):
                # Sale ads reliably fill the count, so an absent one means
                # unverified -> drop. Rent ads almost never fill it (checked
                # live: 13/15 empty) -> trust the URL's parking filter.
                return is_rent
            return p >= rep.min_parking
        picks = [l for l in picks if _enough_parking(l)]
    if limit is not None:
        picks = picks[:limit]
    log.info("[%s%s] fetched=%d in_city=%d picks=%d%s",
             rep.key, f"/{prop_choice}" if prop_choice else "",
             len(listings), len(in_city), len(picks),
             " (all)" if all_listings else "")

    shared = f"all {len(picks)}" if all_listings else f"top {len(picks)}"
    header = (f"📊 *{name}*\n"
              f"🔎 Found {len(in_city)} listings on the market · "
              f"sharing {shared}")
    if all_listings:
        return header, _compact_chunks(picks)
    return header, [_with_extras(format_listing(name, l), l) for l in picks]


def _price_change(l):
    """(initial price, % change) when the price moved since first recorded."""
    raw = l.raw or {}
    current = raw.get("price")
    if not isinstance(current, (int, float)):
        return None
    try:
        from .prices import get_store
        initial = get_store().initial(l.id)
    except Exception:
        return None
    if initial is None or initial == current:
        return None
    return initial, round(100 * (current - initial) / initial)


def _days_listed(l) -> Optional[int]:
    """Days since the ad was created (from enriched item JSON)."""
    dates = ((l.raw or {}).get("_item") or {}).get("dates") or {}
    created = dates.get("createdAt")
    if not created:
        return None
    try:
        dt = datetime.fromisoformat(str(created))
    except ValueError:
        return None
    return max(0, (datetime.now() - dt).days)


def _with_extras(body: str, l) -> str:
    """Insert days-listed / initial-price lines just above the listing URL."""
    extras = []
    days = _days_listed(l)
    if days is not None:
        extras.append("🗓 Listed today" if days == 0
                      else f"🗓 Listed {days} days ago")
    change = _price_change(l)
    if change:
        initial, pct = change
        arrow = "⬇️" if pct < 0 else "⬆️"
        extras.append(f"🏷 Initial price: {initial:,.0f} ₪ ({arrow} {pct:+d}%)")
    if not extras:
        return body
    lines = body.split("\n")
    at = len(lines) - 1 if lines and lines[-1].startswith("http") else len(lines)
    lines[at:at] = extras
    return "\n".join(lines)


def _parking_and_storage(l):
    """(parking spaces, has storage) from enriched item JSON, else tags."""
    raw = l.raw or {}
    item = raw.get("_item") or {}
    details = item.get("additionalDetails") or {}
    amenities = {**details, **(item.get("inProperty") or {})}
    tags = [t.get("name", "") for t in raw.get("tags") or []
            if isinstance(t, dict)]

    parking = details.get("parkingSpacesCount")
    if not isinstance(parking, (int, float)) or parking < 0:
        if any("חניה כפולה" in t for t in tags):
            parking = 2
        elif amenities.get("includeParking") or any("חניה" in t for t in tags):
            parking = 1
        else:
            parking = 0
    storage = any(v and any(w in k.lower() for w in
                            ("warehouse", "storage", "storeroom"))
                  for k, v in amenities.items()) \
        or any("מחסן" in t for t in tags)
    return int(parking), storage


def _compact_chunks(picks) -> list:
    """Every listing in a short 3-line block, packed into few messages."""
    blocks = []
    for l in picks:
        parking, storage = _parking_and_storage(l)
        days = _days_listed(l)
        change = _price_change(l)
        drop = None
        if change:
            initial, pct = change
            drop = f"{'⬇️' if pct < 0 else '⬆️'}{pct:+d}% מ-{initial:,.0f}"
        score = f"*{l.score}/100*" if l.score is not None else "—"
        meta = " · ".join(x for x in (
            l.price, drop,
            f"{l.size}m²" if l.size else None,
            f"{l.rooms}r" if l.rooms else None,
            f"fl{l.floor}" if l.floor else None,
            f"🅿️×{parking}" if parking else None,
            "מחסן" if storage else None,
            ("📅 new" if days == 0 else f"📅 {days}d")
            if days is not None else None) if x)
        where = l.address or ""
        if l.neighborhood and l.neighborhood not in where:
            where = f"{where} ({l.neighborhood})" if where else l.neighborhood
        blocks.append(f"🎯 {score} · {meta}\n📍 {where}\n{l.url}")

    chunks, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 2 > TELEGRAM_CHUNK:
            chunks.append(cur)
            cur = b
        else:
            cur = f"{cur}\n\n{b}" if cur else b
    if cur:
        chunks.append(cur)
    return chunks


def main() -> None:
    # Hebrew content vs Windows cp1252 consoles.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8")
            except Exception:
                pass
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    dry = "--dry-run" in sys.argv
    keys = [a for a in sys.argv[1:] if not a.startswith("-")]
    # No keys -> the scheduled daily set; rent reports are on-demand only.
    reports = [r for r in REPORTS if r.key in keys] if keys \
        else [r for r in REPORTS if r.daily]
    if not reports:
        raise SystemExit(f"Unknown report {keys!r}; "
                         f"available: {[r.key for r in REPORTS]}")

    tg = None
    if not dry:
        load_dotenv()
        token = os.getenv("TELEGRAM_BOT_TOKEN")
        if not token:
            raise SystemExit("TELEGRAM_BOT_TOKEN missing from .env")
        from .telegram import TelegramNotifier
        tg = TelegramNotifier(token,
                              default_chat_id=os.getenv("TELEGRAM_ADMIN_CHAT_ID"))

    client = Yad2PlaywrightClient(headless=False, channel="chrome")
    for rep in reports:
        header, bodies = build_report(client, rep)
        if not bodies:
            log.warning("[%s] no scored listings matched — skipped", rep.key)
            continue
        if dry:
            print(header)
            for b in bodies:
                print("-" * 50)
                print(b)
            continue
        tg.send_text(header)
        sent = sum(tg.send_text(b) for b in bodies)
        log.info("[%s] report sent: %d/%d listings", rep.key, sent, len(bodies))


if __name__ == "__main__":
    main()
