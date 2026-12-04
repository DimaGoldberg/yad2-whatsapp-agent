"""Load and validate configuration from config.yaml and the environment."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional

import yaml
from dotenv import load_dotenv


@dataclass
class Search:
    name: str
    search_url: str
    # Yad2's map feed is bounding-box driven and returns metro-wide results;
    # when set, keep only listings whose address city contains this text.
    filter_city: Optional[str] = None


@dataclass
class TwilioConfig:
    account_sid: str
    auth_token: str
    from_: str
    to: str


@dataclass
class Config:
    poll_interval_seconds: int
    max_alerts_per_poll: int
    notify_on_first_run: bool
    fetcher: str  # "playwright" (default, robust) or "api"
    headless: bool
    channel: Optional[str]
    searches: List[Search]
    twilio: TwilioConfig = field(default=None)  # type: ignore
    # Telegram is enabled when TELEGRAM_BOT_TOKEN is set in the environment.
    telegram_token: Optional[str] = None
    telegram_admin: Optional[str] = None  # "tg:<chat_id>" of the owner


def _require_env(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise SystemExit(
            f"Missing required environment variable {key!r}. "
            f"Copy .env.example to .env and fill it in."
        )
    return val


def load_config(path: str = "config.yaml") -> Config:
    load_dotenv()

    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)

    searches = [
        Search(name=s["name"], search_url=s["search_url"],
               filter_city=s.get("filter_city"))
        for s in raw.get("searches", [])
    ]
    if not searches:
        raise SystemExit("No searches defined in config.yaml.")

    twilio = TwilioConfig(
        account_sid=_require_env("TWILIO_ACCOUNT_SID"),
        auth_token=_require_env("TWILIO_AUTH_TOKEN"),
        from_=_require_env("TWILIO_FROM"),
        to=_require_env("TWILIO_TO"),
    )

    fetcher = str(raw.get("fetcher", "playwright")).lower()
    if fetcher not in ("playwright", "api"):
        raise SystemExit(f"Invalid fetcher {fetcher!r}; use 'playwright' or 'api'.")

    browser = raw.get("browser") or {}
    # Env vars override config, so quick experiments don't need file edits.
    headless_env = os.getenv("YAD2_HEADLESS")
    headless = (headless_env not in ("0", "false", "False")) if headless_env \
        else bool(browser.get("headless", False))
    channel = os.getenv("YAD2_CHANNEL") or browser.get("channel")

    tg_admin = os.getenv("TELEGRAM_ADMIN_CHAT_ID")
    if tg_admin and not tg_admin.startswith("tg:"):
        tg_admin = f"tg:{tg_admin}"

    return Config(
        poll_interval_seconds=int(raw.get("poll_interval_seconds", 300)),
        max_alerts_per_poll=int(raw.get("max_alerts_per_poll", 10)),
        notify_on_first_run=bool(raw.get("notify_on_first_run", False)),
        fetcher=fetcher,
        headless=headless,
        channel=channel,
        searches=searches,
        twilio=twilio,
        telegram_token=os.getenv("TELEGRAM_BOT_TOKEN") or None,
        telegram_admin=tg_admin,
    )
