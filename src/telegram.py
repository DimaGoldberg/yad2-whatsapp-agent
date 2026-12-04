"""Send and receive Telegram messages via the Bot API.

No webhook needed: inbound is read with getUpdates polling, mirroring how the
Twilio side polls the Messages API. Sender ids are namespaced as "tg:<chat_id>"
so they can share SubscriberStore/SeenStore with "whatsapp:+..." ids.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

import requests

from .yad2 import Listing

log = logging.getLogger(__name__)

PREFIX = "tg:"


def _chat_id(value: Optional[str]) -> Optional[str]:
    """Normalize 'tg:12345' / '12345' -> '12345'."""
    if not value:
        return None
    return value[len(PREFIX):] if value.startswith(PREFIX) else value


class TelegramNotifier:
    def __init__(self, token: str, default_chat_id: Optional[str] = None) -> None:
        self._token = token
        self.default_chat_id = _chat_id(default_chat_id)
        self._offset: Optional[int] = None
        self._session = requests.Session()

    def _api(self, method: str, **params):
        url = f"https://api.telegram.org/bot{self._token}/{method}"
        try:
            resp = self._session.post(url, json=params, timeout=20)
            data = resp.json()
        except Exception as exc:
            log.error("Telegram %s failed: %s", method, exc)
            return None
        if not data.get("ok"):
            log.error("Telegram %s error %s: %s", method,
                      data.get("error_code"), data.get("description"))
            return None
        return data.get("result")

    def me(self) -> Optional[dict]:
        """getMe — used at startup to validate the token."""
        return self._api("getMe")

    # ------------------------------------------------------------------ #
    # Inbound
    # ------------------------------------------------------------------ #
    def seed(self) -> int:
        """Skip updates that arrived while the bot was down (matches the
        WhatsApp side, which seeds existing inbound messages)."""
        updates = self._api("getUpdates", timeout=0) or []
        if updates:
            self._offset = updates[-1]["update_id"] + 1
        return len(updates)

    def poll_inbound(self) -> List[Tuple[str, str]]:
        """Return new [(sender, body)] since the last poll."""
        params = {"timeout": 0, "allowed_updates": ["message"]}
        if self._offset is not None:
            params["offset"] = self._offset
        updates = self._api("getUpdates", **params)
        if updates is None:
            return []
        out = []
        for u in updates:
            self._offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat = (msg.get("chat") or {}).get("id")
            text = (msg.get("text") or "").strip()
            if chat is None or not text:
                continue
            out.append((f"{PREFIX}{chat}", text))
        return out

    # ------------------------------------------------------------------ #
    # Outbound
    # ------------------------------------------------------------------ #
    def send_listing(self, search_name: str, listing: Listing,
                     to: str = None) -> bool:
        from .notifier import format_listing
        return self.send_text(format_listing(search_name, listing), to)

    def send_text(self, text: str, to: str = None) -> bool:
        chat = _chat_id(to) or self.default_chat_id
        if chat is None:
            log.warning("Telegram send skipped: no chat id (set "
                        "TELEGRAM_ADMIN_CHAT_ID or message the bot first).")
            return False
        # Same *bold* markers as WhatsApp render fine in legacy Markdown; if a
        # listing contains characters that break parsing, retry as plain text.
        res = self._api("sendMessage", chat_id=chat, text=text,
                        parse_mode="Markdown", disable_web_page_preview=False)
        if res is None:
            res = self._api("sendMessage", chat_id=chat, text=text)
        if res is not None:
            log.info("Sent Telegram message to %s%s", PREFIX, chat)
            return True
        return False
