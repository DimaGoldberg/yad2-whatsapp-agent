"""Send WhatsApp messages via Twilio, plus transport-agnostic helpers."""
from __future__ import annotations

import logging

from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException

from .config import TwilioConfig
from .yad2 import Listing

log = logging.getLogger(__name__)


def format_listing(search_name: str, lst: Listing) -> str:
    """One alert message for a listing (shared by all messengers)."""
    lines = [f"🏠 *{search_name}*"]
    if getattr(lst, "score_line", None):
        lines.append(lst.score_line)
    if lst.title:
        lines.append(lst.title)
    if lst.address:
        lines.append(f"📍 {lst.address}")
    if lst.neighborhood and lst.neighborhood not in (lst.address or ""):
        lines.append(f"🗺 {lst.neighborhood}")
    bits = []
    if lst.price:
        bits.append(f"💰 {lst.price}")
    if lst.rooms:
        bits.append(f"🛏 {lst.rooms} rooms")
    if lst.size:
        bits.append(f"📐 {lst.size} m²")
    if lst.floor:
        bits.append(f"🏢 floor {lst.floor}")
    if bits:
        lines.append("  ".join(bits))
    if lst.agency:
        lines.append(f"🏢 {lst.agency}")
    if lst.url:
        lines.append(lst.url)
    return "\n".join(lines)


class WhatsAppNotifier:
    def __init__(self, cfg: TwilioConfig) -> None:
        self._cfg = cfg
        self._client = Client(cfg.account_sid, cfg.auth_token)

    @property
    def client(self) -> Client:
        """The underlying Twilio client (reused for reading inbound)."""
        return self._client

    # Twilio error codes worth naming.
    DAILY_LIMIT = 63038  # trial account exceeded daily message limit

    def send_listing(self, search_name: str, listing: Listing, to: str = None) -> bool:
        return self._send(self._format(search_name, listing), to)

    def send_text(self, text: str, to: str = None) -> bool:
        return self._send(text, to)

    def _send(self, body: str, to: str = None) -> bool:
        """Send a WhatsApp message. Returns True on success, False on failure
        (logged, never raised) so callers/loops don't crash on quota or errors.
        """
        dest = to or self._cfg.to
        try:
            msg = self._client.messages.create(
                from_=self._cfg.from_, to=dest, body=body)
            log.info("Sent WhatsApp message %s to %s", msg.sid, dest)
            return True
        except TwilioRestException as exc:
            if exc.code == self.DAILY_LIMIT:
                log.error("Twilio DAILY MESSAGE LIMIT reached (63038) — sends "
                          "paused until the quota resets (~24h). Skipped %s.", dest)
            else:
                log.error("Twilio send to %s failed (code %s): %s",
                          dest, exc.code, exc.msg)
            return False
        except Exception as exc:
            log.exception("Unexpected send failure to %s: %s", dest, exc)
            return False

    @staticmethod
    def _format(search_name: str, lst: Listing) -> str:
        return format_listing(search_name, lst)


class RouterNotifier:
    """Route messages to WhatsApp or Telegram by the recipient's id prefix.

    Recipients look like "whatsapp:+9725..." (Twilio) or "tg:12345" (Telegram).
    With no recipient (owner alerts from config searches), Telegram is
    preferred when it knows a chat id — the Twilio trial's daily cap makes
    WhatsApp unreliable — otherwise WhatsApp.
    """

    def __init__(self, whatsapp: WhatsAppNotifier, telegram=None) -> None:
        self.whatsapp = whatsapp
        self.telegram = telegram

    @property
    def client(self) -> Client:
        """The underlying Twilio client (reused for reading inbound)."""
        return self.whatsapp.client

    def _for(self, to):
        if to is None:
            if self.telegram is not None and self.telegram.default_chat_id:
                return self.telegram
            return self.whatsapp
        if str(to).startswith("tg:"):
            if self.telegram is None:
                log.warning("Telegram recipient %s but Telegram is not "
                            "configured — dropping message.", to)
                return None
            return self.telegram
        return self.whatsapp

    def send_text(self, text: str, to: str = None) -> bool:
        transport = self._for(to)
        return transport.send_text(text, to=to) if transport else False

    def send_listing(self, search_name: str, listing: Listing,
                     to: str = None) -> bool:
        transport = self._for(to)
        return transport.send_listing(search_name, listing, to=to) \
            if transport else False
