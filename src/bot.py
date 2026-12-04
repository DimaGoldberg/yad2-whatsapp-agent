"""Main polling loop: check each Yad2 search, alert on new listings."""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

from .config import Config, load_config
from .notifier import RouterNotifier, WhatsAppNotifier
from .store import SeenStore
from .yad2 import Yad2Blocked, Yad2Client

log = logging.getLogger("yad2bot")


def _build_client(cfg: Config):
    if cfg.fetcher == "playwright":
        from .yad2_playwright import Yad2PlaywrightClient
        log.info("Using Playwright fetcher (headless=%s, channel=%s)",
                 cfg.headless, cfg.channel or "chromium")
        return Yad2PlaywrightClient(headless=cfg.headless, channel=cfg.channel)
    log.info("Using plain-HTTP API fetcher")
    return Yad2Client(cookie=os.getenv("YAD2_COOKIE"))


def run_once(cfg: Config, client: Yad2Client, store: SeenStore,
             notifier: WhatsAppNotifier, dry_run: bool = False) -> None:
    for search in cfg.searches:
        first_run = store.count(search.name) == 0
        try:
            listings = client.fetch(search.search_url)
        except Yad2Blocked as exc:
            log.warning("[%s] blocked: %s", search.name, exc)
            continue
        except Exception as exc:  # network errors etc. — keep the loop alive
            log.exception("[%s] fetch failed: %s", search.name, exc)
            continue

        if search.filter_city:
            before = len(listings)
            listings = [l for l in listings
                        if l.city and search.filter_city in l.city]
            log.info("[%s] city filter %r kept %d of %d",
                     search.name, search.filter_city, len(listings), before)

        new = [l for l in listings if not store.is_seen(search.name, l.id)]
        log.info("[%s] %d listings, %d new%s",
                 search.name, len(listings), len(new),
                 " (first run)" if first_run else "")

        should_notify = (not first_run) or cfg.notify_on_first_run
        sent = 0
        for lst in new:
            store.mark_seen(search.name, lst.id)
            if not should_notify:
                continue
            if sent >= cfg.max_alerts_per_poll:
                log.info("[%s] hit max_alerts_per_poll, deferring rest", search.name)
                break
            if dry_run:
                log.info("[DRY RUN] would send: %s | %s | %s",
                         lst.address, lst.price, lst.url)
            else:
                try:
                    notifier.send_listing(search.name, lst)
                except Exception as exc:
                    log.exception("Failed to send WhatsApp for %s: %s", lst.id, exc)
            sent += 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Yad2 -> WhatsApp apartment bot")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--once", action="store_true",
                        help="Run a single poll then exit (good for cron).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Don't send WhatsApp; just log what would be sent.")
    parser.add_argument("--test", action="store_true",
                        help="Fetch the first search and send ONE WhatsApp "
                             "message (newest listing) to verify the pipeline.")
    parser.add_argument("--chat", action="store_true",
                        help="Interactive mode: user sets filters via WhatsApp, "
                             "bot replies with matching listings.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    # Listings/logs contain Hebrew; force UTF-8 so Windows consoles (cp1252)
    # don't crash when logging an address.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8")
            except Exception:
                pass

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    cfg = load_config(args.config)
    client = _build_client(cfg)
    store = SeenStore()

    telegram = None
    if cfg.telegram_token:
        from .telegram import TelegramNotifier
        telegram = TelegramNotifier(cfg.telegram_token,
                                    default_chat_id=cfg.telegram_admin)
        me = telegram.me()
        if me:
            log.info("Telegram enabled: @%s (admin chat: %s)",
                     me.get("username"), cfg.telegram_admin or "unset — "
                     "first sender becomes admin")
        else:
            log.error("Telegram token invalid — running WhatsApp-only.")
            telegram = None
    notifier = RouterNotifier(WhatsAppNotifier(cfg.twilio), telegram)

    log.info("Loaded %d search(es). Poll interval: %ds. Dry run: %s",
             len(cfg.searches), cfg.poll_interval_seconds, args.dry_run)

    if args.chat:
        from .chat import run_chat
        run_chat(cfg, client, notifier)
        return

    if args.test:
        search = cfg.searches[0]
        log.info("[TEST] Fetching %r ...", search.name)
        listings = client.fetch(search.search_url)
        if not listings:
            log.error("[TEST] No listings fetched — nothing to send.")
            return
        log.info("[TEST] Sending 1 of %d listings to %s",
                 len(listings), cfg.twilio.to)
        notifier.send_listing(search.name, listings[0])
        log.info("[TEST] Sent. Check your WhatsApp.")
        return

    if args.once:
        run_once(cfg, client, store, notifier, dry_run=args.dry_run)
        return

    while True:
        run_once(cfg, client, store, notifier, dry_run=args.dry_run)
        time.sleep(cfg.poll_interval_seconds)


if __name__ == "__main__":
    main()
