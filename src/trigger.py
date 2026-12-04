"""Tiny always-on Telegram listener: the admin sends `run` -> one bot poll.

Runs with no browser and no Twilio traffic; the heavy work happens in a
`python -m src.bot --once` subprocess (which opens headed Chrome briefly and
sends any new-listing alerts itself). Meant to run at logon via the Startup
shortcut, alongside the twice-daily scheduled tasks.

NOTE: don't run this at the same time as chat mode (`--chat`) — both would
poll Telegram getUpdates and conflict (409).
"""
from __future__ import annotations

import logging
import re
import subprocess
import sys
import time

from .config import load_config
from .telegram import TelegramNotifier

log = logging.getLogger("yad2bot.trigger")

POLL_S = 4
RUN_TRIGGERS = {"run", "check", "poll", "now"}       # alert-new poll
SHOW_TRIGGERS = {"list", "show", "go", "search"}     # display current matches
RUN_TIMEOUT_S = 600
SHOW_LIMIT = 8


def _run_once(tg: TelegramNotifier, sender: str) -> None:
    tg.send_text("🔎 Checking Yad2 now — new matches arrive as alerts…",
                 to=sender)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "src.bot", "--once"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=RUN_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        tg.send_text("⚠️ Check timed out — Yad2 may be slow; try again.",
                     to=sender)
        return
    out = (proc.stdout or "") + (proc.stderr or "")
    m = re.search(r"(\d+) listings, (\d+) new", out)
    if proc.returncode != 0:
        log.error("run-once failed (%s):\n%s", proc.returncode, out[-2000:])
        tg.send_text("⚠️ Check failed — see bot.log on the PC.", to=sender)
    elif m:
        total, new = m.group(1), m.group(2)
        tg.send_text(f"✅ Done: {total} matching listing(s), {new} new.",
                     to=sender)
    else:
        tg.send_text("✅ Check finished.", to=sender)


def _show_listings(cfg, tg: TelegramNotifier, sender: str) -> None:
    """Fetch and display the CURRENT matches for the config searches —
    everything on the board right now, not just what's new."""
    from .bot import _build_client
    tg.send_text("🔎 Fetching current listings…", to=sender)
    client = _build_client(cfg)
    for search in cfg.searches:
        try:
            listings = client.fetch(search.search_url)
        except Exception as exc:
            log.exception("Show fetch failed for %s: %s", search.name, exc)
            tg.send_text(f"⚠️ Fetch failed for {search.name} — try again.",
                         to=sender)
            continue
        if search.filter_city:
            listings = [l for l in listings
                        if l.city and search.filter_city in l.city]
        lines = [f"🏠 *{search.name}* — {len(listings)} current match(es):"]
        for l in listings[:SHOW_LIMIT]:
            bits = [b for b in (
                l.title,
                f"{l.rooms} rooms" if l.rooms else None,
                l.price,
                l.address,
            ) if b]
            entry = "• " + " · ".join(bits)
            if l.url:
                entry += f"\n  {l.url}"
            lines.append(entry)
        if len(listings) > SHOW_LIMIT:
            lines.append(f"…and {len(listings) - SHOW_LIMIT} more on Yad2.")
        tg.send_text("\n".join(lines), to=sender)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = load_config()
    if not (cfg.telegram_token and cfg.telegram_admin):
        raise SystemExit("Trigger listener needs TELEGRAM_BOT_TOKEN and "
                         "TELEGRAM_ADMIN_CHAT_ID in .env")
    tg = TelegramNotifier(cfg.telegram_token, cfg.telegram_admin)
    me = tg.me()
    if not me:
        raise SystemExit("Telegram token rejected.")
    tg.seed()
    log.info("Trigger listener ready on @%s — send `run` from %s.",
             me.get("username"), cfg.telegram_admin)

    while True:
        for sender, body in tg.poll_inbound():
            if sender != cfg.telegram_admin:
                log.info("Ignoring non-admin message from %s", sender)
                continue
            word = body.lower().strip().lstrip("/")
            tokens = word.split()
            if tokens[:1] == ["report"]:
                # Bargain-score digests (src/report.py), same command as
                # chat mode: `report modiin [house|penthouse] [count|all]`.
                log.info("Report %r from %s", body, sender)
                from .bot import _build_client
                from .chat import _handle_report
                _handle_report(tokens[1:], _build_client(cfg), tg, sender)
            elif word in RUN_TRIGGERS:
                log.info("Trigger %r from %s", word, sender)
                _run_once(tg, sender)
            elif word in SHOW_TRIGGERS:
                log.info("Show %r from %s", word, sender)
                _show_listings(cfg, tg, sender)
            else:
                tg.send_text("🤖 Alert bot is in scheduled mode (09:00 & "
                             "19:00).\n• `list` — show current listings\n"
                             "• `run` — check for new ones now\n"
                             "• `report modiin [house|penthouse] [count|all]`"
                             " / `report tlv …` — bargain-score digest",
                             to=sender)
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
