"""
main.py — Entry point for the yad2 WhatsApp alert agent.

Usage:
    python main.py              # Run the scheduler (polls yad2 on interval)
    python main.py --once       # Run once and exit (good for cron/testing)
    python main.py --dry-run    # Fetch listings but don't send WhatsApp messages
"""

import argparse
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from apscheduler.schedulers.blocking import BlockingScheduler

import yad2_client
import storage
import whatsapp

load_dotenv()

CONFIG_PATH = Path(__file__).parent / "filters.yaml"


def load_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_check(filters: dict, alert_cfg: dict, dry_run: bool = False) -> None:
    print("[agent] Checking yad2 for new listings...")

    listings = yad2_client.fetch_listings(filters)
    if not listings:
        print("[agent] No listings returned from yad2.")
        return

    all_ids = [l["id"] for l in listings]
    new_ids = storage.filter_new(all_ids)

    if not new_ids:
        print(f"[agent] {len(listings)} listings fetched, 0 new.")
        return

    new_listings = [l for l in listings if l["id"] in set(new_ids)]
    max_batch = alert_cfg.get("max_per_batch", 5)
    to_send = new_listings[:max_batch]

    print(f"[agent] {len(new_listings)} new listing(s) found, sending {len(to_send)}.")

    if dry_run:
        for l in to_send:
            print(f"  [DRY RUN] {l['address']} | {l['rooms']} rooms | ₪{l['price']}")
            print(f"            {l['url']}\n")
    else:
        whatsapp.send_listings(to_send)

    # Mark ALL fetched as seen (not just sent), to avoid backlog buildup
    storage.mark_seen(all_ids)
    print(f"[agent] Done. Total seen in DB: {storage.seen_count()}")


def main():
    parser = argparse.ArgumentParser(description="yad2 WhatsApp alert agent")
    parser.add_argument("--once", action="store_true", help="Run once and exit")
    parser.add_argument("--dry-run", action="store_true", help="Don't send WhatsApp messages")
    args = parser.parse_args()

    # Validate required env vars (unless dry-run)
    if not args.dry_run:
        required = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "TWILIO_TO"]
        missing = [v for v in required if not os.environ.get(v)]
        if missing:
            print(f"[error] Missing environment variables: {', '.join(missing)}")
            print("        Copy .env.example → .env and fill in your credentials.")
            sys.exit(1)

    config = load_config()
    filters = config["search"]
    alert_cfg = config.get("alert", {})
    interval_min = int(os.environ.get("POLL_INTERVAL_MINUTES", 15))

    if args.once or args.dry_run:
        run_check(filters, alert_cfg, dry_run=args.dry_run)
        return

    print(f"[agent] Starting scheduler — polling every {interval_min} minutes.")
    print(f"[agent] Filters: {filters}")

    # Send a startup notification
    try:
        whatsapp.send_text(
            f"🤖 yad2 Agent started!\n"
            f"Checking every {interval_min} min for apartments in city {filters.get('city')}.\n"
            f"Price: ₪{filters.get('price_min', '?')}–₪{filters.get('price_max', '?')}, "
            f"Rooms: {filters.get('rooms_min', '?')}–{filters.get('rooms_max', '?')}"
        )
    except Exception as e:
        print(f"[agent] Startup notification failed: {e}")

    scheduler = BlockingScheduler(timezone="Asia/Jerusalem")
    scheduler.add_job(
        run_check,
        "interval",
        minutes=interval_min,
        args=[filters, alert_cfg],
        id="yad2_check",
        next_run_time=__import__("datetime").datetime.now(),  # run immediately on start
    )

    try:
        scheduler.start()
    except KeyboardInterrupt:
        print("\n[agent] Stopped.")


if __name__ == "__main__":
    main()
