"""
whatsapp.py — Send WhatsApp messages via Twilio.
"""

import os
from twilio.rest import Client


def _client() -> Client:
    return Client(
        os.environ["TWILIO_ACCOUNT_SID"],
        os.environ["TWILIO_AUTH_TOKEN"],
    )


def format_listing(listing: dict) -> str:
    """Format a single listing into a WhatsApp-friendly message."""
    price = f"₪{listing['price']}" if listing["price"] else "מחיר לא צוין"
    rooms = f"{listing['rooms']} חדרים" if listing["rooms"] else ""
    floor = f"קומה {listing['floor']}" if listing["floor"] else ""
    details = " | ".join(part for part in [rooms, floor] if part)

    lines = [
        f"🏠 *{listing['title']}*",
        f"📍 {listing['address']}",
        f"💰 {price}",
    ]
    if details:
        lines.append(f"ℹ️ {details}")
    lines.append(f"🔗 {listing['url']}")

    return "\n".join(lines)


def send_listings(listings: list[dict]) -> None:
    """Send one WhatsApp message per listing."""
    client = _client()
    from_number = os.environ["TWILIO_FROM"]
    to_number = os.environ["TWILIO_TO"]

    for listing in listings:
        body = format_listing(listing)
        try:
            msg = client.messages.create(
                body=body,
                from_=from_number,
                to=to_number,
            )
            print(f"[whatsapp] Sent listing {listing['id']} → {msg.sid}")
        except Exception as e:
            print(f"[whatsapp] Failed to send listing {listing['id']}: {e}")


def send_text(text: str) -> None:
    """Send a plain text WhatsApp message (for status/debug notifications)."""
    client = _client()
    client.messages.create(
        body=text,
        from_=os.environ["TWILIO_FROM"],
        to=os.environ["TWILIO_TO"],
    )
