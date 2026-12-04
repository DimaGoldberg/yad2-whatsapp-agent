"""Interactive WhatsApp bot with a freemium model.

Free tier   — search Yad2 on demand from chat (set filters, get current matches).
Premium tier — additionally receives an automatic WhatsApp alert the moment a
               NEW listing matches their saved filters.

Inbound messages are read by polling Twilio's Messages API (no public webhook /
tunnel needed). A background monitor pass runs every `poll_interval_seconds` and
pushes new matches to premium subscribers.

Payments are stubbed: `subscribe` shows a (placeholder) payment link, and the
admin (the owner's number) activates premium with `grant <phone> [days]`.
Wire a real payment provider's webhook to `SubscriberStore.grant_premium` later.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Dict, List

from . import location
from .commands import ActiveSearch, parse_command
from .config import Config
from .notifier import WhatsAppNotifier
from .store import SeenStore
from .subscribers import SubscriberStore
from .yad2 import Listing, Yad2Blocked

log = logging.getLogger("yad2bot.chat")

INBOUND_POLL_S = 8
RESULT_LIMIT = 8

# Placeholder commerce copy — replace with your real pricing / payment link.
PREMIUM_PRICE = "₪29 / month"
PAYMENT_LINK = "https://example.com/pay"   # TODO: real Stripe/PayPal link

HELP = (
    "🤖 *Yad2 bot* — send me:\n"
    "• `rooms 3-4`\n"
    "• `price up to 7000`  (or `4000-7000`)\n"
    "• amenities: `balcony`, `parking`, `elevator`, `ac`, `mamad`\n"
    "   (say `no parking` to remove one)\n"
    "• `city רמת גן` — set city\n"
    "• `hood פלורנטין` — set neighborhood\n"
    "• `list` / `go` — show current matching listings\n"
    "• `report modiin 8` / `report tlv` — premium bargain report "
    "(count optional)\n"
    "   add `rent` for rentals (≤₪12k, same premium filters); buy is the "
    "default\n"
    "   add `house` or `penthouse` to pick one type, e.g. "
    "`report tlv penthouse 5`\n"
    "   add `all` to see every match, e.g. `report modiin rent all`\n"
    "• `plan` — your membership · `upgrade` — go premium\n"
    "• `status` — show current filters · `clear` — reset them · `help`"
)

# Chat-requestable reports (premium only — the user just names the city).
REPORT_ALIASES = {
    "modiin": "modiin-premium",
    "tlv": "premium",
}
# Property-type words -> PROPERTY_CHOICES keys in src/report.py.
PROPERTY_ALIASES = {
    "house": "house", "home": "house", "private": "house", "cottage": "house",
    "penthouse": "penthouse", "roof": "penthouse",
}
MAX_REPORT_COUNT = 20


def run_chat(cfg: Config, client, notifier) -> None:
    tc = notifier.client                 # Twilio, for reading WhatsApp inbound
    telegram = getattr(notifier, "telegram", None)
    base_url = cfg.searches[0].search_url

    admins = {cfg.twilio.to}             # the owner's number acts as admin
    if cfg.telegram_admin:
        admins.add(cfg.telegram_admin)

    subs = SubscriberStore()
    seen_store = SeenStore()          # per-subscriber dedup for premium alerts
    active_cache: Dict[str, ActiveSearch] = {}
    pending: Dict[str, list] = {}     # sender -> neighborhood choices awaiting pick

    def active_for(phone: str) -> ActiveSearch:
        if phone not in active_cache:
            sub = subs.ensure(phone)
            active_cache[phone] = ActiveSearch(sub.filters_url or base_url)
        return active_cache[phone]

    # Ignore messages that already exist (e.g. the sandbox "join").
    processed = set()
    for m in tc.messages.list(to=cfg.twilio.from_, limit=50):
        if (m.direction or "").startswith("inbound"):
            processed.add(m.sid)
    log.info("Seeded %d existing WhatsApp inbound messages.", len(processed))
    if telegram:
        log.info("Seeded %d pending Telegram updates.", telegram.seed())
    log.info("Bot ready. Admins=%s. Ctrl+C to stop.", sorted(admins))

    def handle_inbound(sender: str, body: str) -> None:
        log.info("Inbound from %s: %r", sender, body)

        # First Telegram sender becomes admin when TELEGRAM_ADMIN_CHAT_ID is
        # unset — lets the owner bootstrap by just messaging the bot.
        if sender.startswith("tg:") and telegram \
                and not telegram.default_chat_id:
            telegram.default_chat_id = sender[len("tg:"):]
            admins.add(sender)
            log.warning("Adopted %s as Telegram admin. Add "
                        "TELEGRAM_ADMIN_CHAT_ID=%s to .env to make this "
                        "permanent.", sender, sender[len("tg:"):])

        low = body.lower().strip()
        # Telegram-style commands: "/help" -> "help" ("/start" greets).
        if low.startswith("/"):
            low = low[1:]
            body = body[1:]

        is_new = subs.get(sender) is None
        subs.ensure(sender)
        if is_new or low == "start":
            notifier.send_text(f"👋 Welcome to *Yad2 bot*!\n\n{HELP}",
                               to=sender)
            if low == "start":
                return
        if low in ("clear", "reset", "clear filters", "reset filters"):
            subs.set_filters(sender, None)
            active_cache.pop(sender, None)
            pending.pop(sender, None)
            notifier.send_text(
                "🧹 Filters cleared — auto-alerts for your saved search "
                "are off. Send new filters (e.g. `city מודיעין`, "
                "`rooms 4-6`) to start again.", to=sender)
            return
        _handle(body, active_for(sender), subs, client, notifier,
                sender, admins, pending)

    next_monitor = 0.0
    while True:
        # 1) WhatsApp inbound (Twilio Messages API).
        try:
            msgs = tc.messages.list(to=cfg.twilio.from_, limit=25)
        except Exception as exc:
            log.exception("WhatsApp inbound poll failed: %s", exc)
            msgs = []

        for m in reversed(msgs):  # oldest first
            if m.sid in processed or not (m.direction or "").startswith("inbound"):
                continue
            processed.add(m.sid)
            handle_inbound(m.from_, (m.body or "").strip())

        # 1b) Telegram inbound (getUpdates).
        if telegram:
            for sender, body in telegram.poll_inbound():
                handle_inbound(sender, body)

        # 2) Premium monitor pass (push new matches to paying subscribers).
        if time.time() >= next_monitor:
            _monitor_premium(cfg, client, notifier, subs, seen_store)
            # Also poll the owner's config.yaml searches (alerts go to the
            # owner via the notifier's default route). Lazy import to avoid
            # a bot<->chat cycle.
            from .bot import run_once
            run_once(cfg, client, seen_store, notifier)
            next_monitor = time.time() + cfg.poll_interval_seconds

        time.sleep(INBOUND_POLL_S)


# --------------------------------------------------------------------------- #
# Inbound command handling
# --------------------------------------------------------------------------- #
MAX_HOOD_CHOICES = 8


def _handle(body: str, active: ActiveSearch, subs: SubscriberStore, client,
            notifier, sender: str, admins: set,
            pending: Dict[str, list]) -> None:
    low = body.lower().strip()

    # --- resolve a pending neighborhood choice (user replied with numbers) ---
    if sender in pending:
        picks = _parse_selection(body, len(pending[sender]))
        if picks is not None:
            chosen = [pending[sender][i] for i in picks]
            del pending[sender]
            active.set_hoods(chosen)
            subs.set_filters(sender, active.build_url())
            _search_and_reply(active, client, notifier, sender, subs, hint=True)
            return
        pending.pop(sender, None)  # non-numeric reply: user moved on

    # --- on-demand bargain reports: "report modiin [count]" ---
    tokens = low.split()
    if tokens[:1] == ["report"]:
        _handle_report(tokens[1:], client, notifier, sender)
        return

    # --- membership commands ---
    if low in ("plan", "my plan", "account", "membership"):
        notifier.send_text(_plan_text(subs, sender, active), to=sender)
        return
    if low in ("subscribe", "upgrade", "premium", "buy", "go premium"):
        notifier.send_text(
            f"⭐ *Premium* — {PREMIUM_PRICE}\n"
            "Get an instant WhatsApp alert the moment a new listing matches "
            "your filters (not just when you search).\n\n"
            f"Pay here: {PAYMENT_LINK}\n"
            "After paying you'll be activated automatically.", to=sender)
        return
    if low.split()[:1] == ["grant"]:
        _handle_grant(low, subs, notifier, sender, admins)
        return

    # --- filter commands ---
    r = parse_command(body)
    if r["help"]:
        notifier.send_text(HELP, to=sender)
        return
    if r["status"]:
        notifier.send_text(f"Current filter:\n{active.summary()}", to=sender)
        return

    if r["url"]:
        active.set_url(str(r["url"]))
    if r["rooms"]:
        active.set_rooms(*r["rooms"])          # type: ignore[arg-type]
    if r["price"]:
        active.set_price(*r["price"])          # type: ignore[arg-type]
    for name, on in r["amenities"]:            # type: ignore[union-attr]
        active.set_amenity(name, on)

    # City by name (autocomplete usually returns exactly one city).
    if r["city"]:
        loc = _resolve(client, str(r["city"]))
        city = location.pick_city(loc, location.normalize_query(str(r["city"]))) \
            if loc else None
        if not city:
            notifier.send_text(
                f"📍 Couldn't find city “{r['city']}”. Try Hebrew, "
                "e.g. `city רמת גן`.", to=sender)
            return
        active.set_city(city)

    # Neighborhood by name — may match several; let the user choose.
    if r["hood"]:
        loc = _resolve(client, str(r["hood"]))
        hoods = (loc.get("hoods") if loc else None) or []
        if not hoods:
            notifier.send_text(
                f"📍 Couldn't find neighborhood “{r['hood']}”. Try Hebrew, "
                "e.g. `hood פלורנטין`.", to=sender)
            return
        if _set_or_ask_hoods(str(r["hood"]), hoods, active, subs, sender,
                             pending, notifier):
            return  # asked the user to choose

    changed = bool(r["url"] or r["rooms"] or r["price"] or r["amenities"]
                   or r["city"] or r["hood"])

    # Bare place name (no keyword) — treat unrecognized text as a location.
    if r["unknown"] and not r["search"]:
        if _looks_like_place(body):
            status = _apply_location(body, active, subs, sender, pending,
                                     client, notifier)
            if status == "ask":
                return
            if status == "set":
                subs.set_filters(sender, active.build_url())
                _search_and_reply(active, client, notifier, sender, subs, hint=True)
                return
        notifier.send_text("🤔 Didn't get that. Send `help` for options.", to=sender)
        return

    if changed:
        subs.set_filters(sender, active.build_url())

    _search_and_reply(active, client, notifier, sender, subs, hint=changed)


def _handle_report(args: list, client, notifier, sender: str) -> None:
    """On-demand digest: `report <name> [house|penthouse] [count]`."""
    from .report import build_report, report_by_key

    usage = ("Usage: `report <name> [rent|buy] [house|penthouse] "
             "[count|all]` — names: "
             + ", ".join(f"`{a}`" for a in sorted(set(REPORT_ALIASES))))
    key = REPORT_ALIASES.get(args[0]) if args else None
    if key is None:
        notifier.send_text(usage, to=sender)
        return

    # Remaining words: rent/buy, a count / `all`, a property type — any order.
    top_n = prop_choice = None
    show_all = False
    for a in args[1:]:
        if a.isdigit():
            top_n = max(1, min(MAX_REPORT_COUNT, int(a)))
        elif a in ("all", "everything"):
            show_all = True
        elif a in ("rent", "rental", "rentals"):
            key += "-rent"
        elif a in ("buy", "sale", "forsale"):
            pass                              # buy is the default
        elif a in PROPERTY_ALIASES:
            prop_choice = PROPERTY_ALIASES[a]
        else:
            notifier.send_text(usage, to=sender)
            return
    rep = report_by_key(key)
    if rep is None:
        notifier.send_text(usage, to=sender)
        return

    what = f" · {prop_choice} only" if prop_choice else ""
    scope = "all matches" if show_all else f"top {top_n or rep.top_n}"
    notifier.send_text(
        f"⏳ Running *{rep.name}*{what} ({scope}) — "
        "takes ~half a minute…", to=sender)
    try:
        header, bodies = build_report(client, rep, top_n=top_n,
                                      prop_choice=prop_choice,
                                      all_listings=show_all)
    except Yad2Blocked:
        notifier.send_text("⚠️ Yad2 blocked that request — try again in a "
                           "moment.", to=sender)
        return
    except Exception as exc:
        log.exception("report %s failed: %s", rep.key, exc)
        notifier.send_text("⚠️ Report failed — try again.", to=sender)
        return
    if not bodies:
        notifier.send_text(f"{header}\n\nNo matches right now.", to=sender)
        return
    notifier.send_text(header, to=sender)
    for b in bodies:
        notifier.send_text(b, to=sender)


def _set_or_ask_hoods(query: str, hoods: list, active: ActiveSearch,
                      subs: SubscriberStore, sender: str, pending: Dict[str, list],
                      notifier: WhatsAppNotifier) -> bool:
    """Apply a single hood, or ask the user to choose. Returns True if asked."""
    if len(hoods) == 1:
        active.set_hood(hoods[0])
        return False
    choices = hoods[:MAX_HOOD_CHOICES]
    pending[sender] = choices
    subs.set_filters(sender, active.build_url())  # save other filters meanwhile
    lines = [f"📍 “{query}” matches several areas — reply with a number "
             "(or several, e.g. `1,3`):"]
    for i, h in enumerate(choices, 1):
        lines.append(f"{i}. {h.get('fullTitleText')}")
    notifier.send_text("\n".join(lines), to=sender)
    return True


def _looks_like_place(text: str) -> bool:
    """Heuristic: Hebrew text, or a known English city alias."""
    if re.search("[֐-׿]", text):  # any Hebrew character
        return True
    return location.normalize_query(text) != text.strip()


def _apply_location(query: str, active: ActiveSearch, subs: SubscriberStore,
                    sender: str, pending: Dict[str, list], client,
                    notifier: WhatsAppNotifier) -> str:
    """Resolve a bare place name: set a city, or ask among neighborhoods.

    Returns 'set', 'ask', or 'notfound'. A non-empty `cities` list means the
    query names a whole city; otherwise matching `hoods` are a sub-area.
    """
    loc = _resolve(client, query)
    if not loc:
        return "notfound"
    city = location.pick_city(loc, location.normalize_query(query))
    if city:
        active.set_city(city)
        return "set"
    hoods = loc.get("hoods") or []
    if not hoods:
        return "notfound"
    return "ask" if _set_or_ask_hoods(query, hoods, active, subs, sender,
                                      pending, notifier) else "set"


def _parse_selection(body: str, n: int):
    """Parse '1' / '1,3' / '2 4' into 0-based indices, or None if not numeric."""
    s = body.strip()
    if not re.fullmatch(r"[\d\s,]+", s):
        return None
    idxs = []
    for tok in re.split(r"[\s,]+", s):
        if tok.isdigit() and 1 <= int(tok) <= n:
            idxs.append(int(tok) - 1)
    return idxs or None


def _filter_to_city(listings, city_param):
    """Yad2's feed is bounding-box driven and ignores the city param
    server-side, so metro neighbors leak in — keep only listings whose
    address city matches the selected city's name.
    """
    if not city_param:
        return listings
    name = location.name_for_city(city_param)
    if not name:
        log.warning("No cached name for city id %s — skipping city filter.",
                    city_param)
        return listings
    return [l for l in listings
            if l.city and (name in l.city or l.city in name)]


def _filter_to_neighborhood(listings, neighborhood_param):
    """Yad2's feed doesn't filter by neighborhood server-side (it's bounding-box
    driven), so keep only listings whose neighborhood text matches the selected
    hood name(s). No selection (or unknown names) -> return all unchanged.
    """
    if not neighborhood_param:
        return listings
    firsts = []
    for hid in neighborhood_param.split(","):
        name = location.name_for_hood(hid.strip())
        if name:
            firsts.append(name.split(",")[0].strip())
    if not firsts:
        return listings
    return [l for l in listings
            if any(f and f in (l.neighborhood or "") for f in firsts)]


def _search_and_reply(active: ActiveSearch, client, notifier: WhatsAppNotifier,
                      sender: str, subs: SubscriberStore, hint: bool = False) -> None:
    try:
        listings = client.fetch(active.build_url())
    except Yad2Blocked:
        notifier.send_text("⚠️ Yad2 blocked that request — try again in a moment.",
                           to=sender)
        return
    except Exception as exc:
        log.exception("Fetch failed: %s", exc)
        notifier.send_text("⚠️ Search failed — try again.", to=sender)
        return
    listings = _filter_to_city(listings, active.params.get("city"))
    listings = _filter_to_neighborhood(listings, active.params.get("neighborhood"))
    text = _format_results(active, listings)
    if hint and not subs.ensure(sender).is_premium():
        text += ("\n\n⭐ Want an alert the *moment* a new match is posted? "
                 "Send `upgrade`.")
    notifier.send_text(text, to=sender)


def _resolve(client, query: str):
    """City/hood name -> autocomplete JSON, using the on-disk cache first."""
    nq = location.normalize_query(query)
    cached = location.cached_result(nq)
    if cached is not None:
        return cached
    try:
        result = client.autocomplete(nq)
    except Exception as exc:
        log.exception("autocomplete failed for %r: %s", query, exc)
        return None
    if result:
        location.store_result(nq, result)
    return result


def _handle_grant(low: str, subs: SubscriberStore, notifier,
                  sender: str, admins: set) -> None:
    if sender not in admins:
        notifier.send_text("Only the admin can do that.", to=sender)
        return
    parts = low.split()
    if len(parts) < 2:
        notifier.send_text("Usage: grant <phone|tg:id|me> [days]", to=sender)
        return
    if parts[1] == "me":
        target = sender
    elif parts[1].startswith(("whatsapp:", "tg:")):
        target = parts[1]
    else:
        target = "whatsapp:+" + parts[1].lstrip("+")
    days = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 30
    until = subs.grant_premium(target, days)
    when = datetime.fromtimestamp(until).strftime("%Y-%m-%d")
    notifier.send_text(f"✅ Granted premium to {target} until {when}.", to=sender)
    notifier.send_text(
        f"⭐ You're now *Premium* until {when}! You'll get instant alerts "
        "when new listings match your filters.", to=target)


# --------------------------------------------------------------------------- #
# Premium monitor
# --------------------------------------------------------------------------- #
def _monitor_premium(cfg: Config, client, notifier: WhatsAppNotifier,
                     subs: SubscriberStore, seen_store: SeenStore) -> None:
    premium = subs.premium_with_filters()
    if not premium:
        return
    log.info("Monitor pass: %d premium subscriber(s).", len(premium))
    for sub in premium:
        first_run = seen_store.count(sub.phone) == 0
        try:
            listings = client.fetch(sub.filters_url)  # type: ignore[arg-type]
        except Yad2Blocked:
            log.warning("Monitor: Yad2 blocked for %s", sub.phone)
            continue
        except Exception as exc:
            log.exception("Monitor fetch failed for %s: %s", sub.phone, exc)
            continue

        # Yad2 doesn't filter by city/neighborhood server-side — enforce locally.
        params = ActiveSearch(sub.filters_url).params
        listings = _filter_to_city(listings, params.get("city"))
        listings = _filter_to_neighborhood(listings, params.get("neighborhood"))

        new = [l for l in listings if not seen_store.is_seen(sub.phone, l.id)]
        sent = 0
        for l in new:
            if first_run:
                seen_store.mark_seen(sub.phone, l.id)  # seed silently
                continue
            if sent >= cfg.max_alerts_per_poll:
                break
            # Only mark seen once the alert actually went out — otherwise a
            # quota/send failure would lose this listing permanently.
            if notifier.send_text(_format_alert(l), to=sub.phone):
                seen_store.mark_seen(sub.phone, l.id)
                sent += 1
            else:
                log.warning("Monitor: send failed for %s — will retry next pass.",
                            sub.phone)
                break
        if new:
            log.info("Monitor: %s had %d new%s, alerted %d",
                     sub.phone, len(new), " (seeded)" if first_run else "", sent)


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
def _plan_text(subs: SubscriberStore, phone: str, active: ActiveSearch) -> str:
    sub = subs.ensure(phone)
    if sub.is_premium():
        when = datetime.fromtimestamp(sub.premium_until).strftime("%Y-%m-%d")
        tier = f"⭐ Premium (until {when}) — auto-alerts ON"
    else:
        tier = "Free — on-demand search only. Send `upgrade` for auto-alerts."
    return f"*Your plan*\n{tier}\n\n*Filters*\n{active.summary()}"


def _listing_line(l: Listing) -> str:
    meta = []
    if l.price:
        meta.append(l.price)
    if l.rooms:
        meta.append(f"{l.rooms}r")
    if l.size:
        meta.append(f"{l.size}m²")
    block = l.address or l.title or "listing"
    if meta:
        block += "\n   " + " · ".join(meta)
    if l.url:
        block += f"\n   {l.url}"
    return block


def _format_alert(l: Listing) -> str:
    return "🔔 *New match!*\n" + _listing_line(l)


def _format_results(active: ActiveSearch, listings: List[Listing]) -> str:
    header = f"🔎 {active.summary()}"
    if not listings:
        return header + "\n\nNo matches right now."
    shown = listings[:RESULT_LIMIT]
    lines = [f"{header}\nFound {len(listings)}, showing {len(shown)}:"]
    for i, l in enumerate(shown, 1):
        lines.append(f"\n{i}. {_listing_line(l)}")
    return "".join(lines)
