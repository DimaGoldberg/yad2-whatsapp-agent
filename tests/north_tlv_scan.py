"""One-off scan: North Tel Aviv for-sale up to ~4.5M, scored, top picks → Telegram.

Run from the repo root:  .venv\\Scripts\\python.exe tests\\north_tlv_scan.py [--send]
Without --send it only prints what it would send.
"""
import io
import logging
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

from src.notifier import format_listing
from src.yad2_playwright import Yad2PlaywrightClient

logging.basicConfig(level=logging.WARNING)

SEARCH_NAME = "North TLV ≤ ₪4.7M · 4 rooms · 2 parking · ממ\"ד · balcony"
MAX_PRICE = 4_700_000          # "approximately 4.5M" + a little headroom
MIN_PRICE = 2_000_000
TOP_N = 10

# Price-filtered city search, focused on a north-TLV bounding box (the map
# feed honors bBox; without it the 200-listing cap is spent city-wide).
# parking=2 → 2+ parking spots, shelter=1 → ממ"ד, balcony=1 → מרפסת.
URL = ("https://www.yad2.co.il/realestate/forsale?topArea=2&area=1&city=5000"
       f"&price={MIN_PRICE}-{MAX_PRICE}"
       "&minRooms=4&maxRooms=4&parking=2&shelter=1&balcony=1"
       "&bBox=32.078,34.755,32.155,34.820&zoom=13")

NORTH_HOODS = (
    "הצפון הישן", "הצפון החדש", "כוכב הצפון", "בבלי", "נווה אביבים",
    "רמת אביב", "אפקה", "נאות אפקה", "הדר יוסף", "רמת החייל", "תל ברוך",
    "מעוז אביב", "הגוש הגדול", "נופי ים", "שדה דב", "ל' החדשה", "אזורי חן",
    "צהלה", "גני צהלה", "רביבים", "נווה שרת", "המשתלה", "תכנית ל",
)
MIN_NORTH_LAT = 32.085         # fallback when the neighborhood text is odd


def is_north(lst) -> bool:
    hood = lst.neighborhood or ""
    if any(h in hood for h in NORTH_HOODS):
        return True
    coords = ((lst.raw or {}).get("address") or {}).get("coords") or {}
    lat = coords.get("lat")
    return isinstance(lat, (int, float)) and lat >= MIN_NORTH_LAT


def in_budget(lst) -> bool:
    price = (lst.raw or {}).get("price")
    return isinstance(price, (int, float)) and MIN_PRICE <= price <= MAX_PRICE


def main() -> None:
    send = "--send" in sys.argv

    client = Yad2PlaywrightClient(headless=False, channel="chrome")
    listings = client.fetch(URL)          # scoring runs inside fetch
    tlv = [l for l in listings if l.city and "תל אביב" in l.city]
    picks = [l for l in tlv if in_budget(l) and is_north(l)
             and l.score is not None]
    picks.sort(key=lambda l: -l.score)
    picks = picks[:TOP_N]

    print(f"fetched={len(listings)} tlv={len(tlv)} north+budget scored={len(picks)}")
    header = (f"🔎 *{SEARCH_NAME}* — top {len(picks)} bargains right now "
              f"(scanned {len(tlv)} Tel Aviv listings)")
    print(header)
    bodies = [format_listing(SEARCH_NAME, l) for l in picks]
    for b in bodies:
        print("-" * 50)
        print(b)

    if not picks:
        print("\nNo matching listings — nothing to send.")
        return
    if not send:
        print("\n(dry run — pass --send to deliver to Telegram)")
        return

    load_dotenv()
    from src.telegram import TelegramNotifier
    tg = TelegramNotifier(os.environ["TELEGRAM_BOT_TOKEN"],
                          default_chat_id=os.getenv("TELEGRAM_ADMIN_CHAT_ID"))
    ok = tg.send_text(header)
    sent = sum(tg.send_text(b) for b in bodies)
    print(f"\nTelegram: header={'ok' if ok else 'FAILED'}, "
          f"{sent}/{len(bodies)} listings sent")


if __name__ == "__main__":
    main()
