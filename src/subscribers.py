"""Persistent subscriber records: tier, saved filters, premium expiry.

This is the data layer for the freemium model:
  * free    — can search on demand via chat.
  * premium — additionally gets automatic WhatsApp alerts the moment a NEW
              listing matches their saved filters.

Per-subscriber dedup of already-alerted listings is handled by SeenStore,
namespaced by the subscriber's phone number.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Subscriber:
    phone: str
    tier: str
    filters_url: Optional[str]
    premium_until: Optional[float]
    created: float

    def is_premium(self, now: Optional[float] = None) -> bool:
        if self.tier != "premium" or not self.premium_until:
            return False
        return self.premium_until > (now if now is not None else time.time())


class SubscriberStore:
    def __init__(self, path: str = "subscribers.db") -> None:
        self.path = path
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS subscribers (
                    phone         TEXT PRIMARY KEY,
                    tier          TEXT NOT NULL DEFAULT 'free',
                    filters_url   TEXT,
                    premium_until REAL,
                    created       REAL NOT NULL
                )
                """
            )
            conn.commit()

    def _row(self, row) -> Subscriber:
        return Subscriber(phone=row[0], tier=row[1], filters_url=row[2],
                          premium_until=row[3], created=row[4])

    def get(self, phone: str) -> Optional[Subscriber]:
        with closing(sqlite3.connect(self.path)) as conn:
            cur = conn.execute("SELECT * FROM subscribers WHERE phone = ?", (phone,))
            row = cur.fetchone()
            return self._row(row) if row else None

    def ensure(self, phone: str) -> Subscriber:
        sub = self.get(phone)
        if sub:
            return sub
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO subscribers (phone, tier, created) "
                "VALUES (?, 'free', ?)",
                (phone, time.time()),
            )
            conn.commit()
        return self.get(phone)  # type: ignore[return-value]

    def set_filters(self, phone: str, filters_url: Optional[str]) -> None:
        self.ensure(phone)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("UPDATE subscribers SET filters_url = ? WHERE phone = ?",
                         (filters_url, phone))
            conn.commit()

    def grant_premium(self, phone: str, days: int) -> float:
        """Grant/extend premium; returns the new expiry epoch."""
        sub = self.ensure(phone)
        base = max(sub.premium_until or 0.0, time.time())
        until = base + days * 86400
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "UPDATE subscribers SET tier = 'premium', premium_until = ? "
                "WHERE phone = ?", (until, phone))
            conn.commit()
        return until

    def premium_with_filters(self) -> List[Subscriber]:
        now = time.time()
        with closing(sqlite3.connect(self.path)) as conn:
            cur = conn.execute(
                "SELECT * FROM subscribers WHERE tier = 'premium' "
                "AND premium_until > ? AND filters_url IS NOT NULL", (now,))
            return [self._row(r) for r in cur.fetchall()]
