"""Track asking prices over time.

Yad2 exposes no price history anywhere in its public JSON (checked the item
API and the item page __NEXT_DATA__ — only the current price and a search
band). So the bot records every price it sees per listing token, at every
fetch; "initial price" in reports is the earliest price we recorded. History
starts accumulating the day this module ships — older changes are unknowable.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from typing import Optional

_STORE: Optional["PriceStore"] = None


def get_store() -> "PriceStore":
    global _STORE
    if _STORE is None:
        _STORE = PriceStore()
    return _STORE


class PriceStore:
    def __init__(self, path: str = "prices.db") -> None:
        self.path = path
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS price_log (
                    token TEXT NOT NULL,
                    price REAL NOT NULL,
                    seen  REAL NOT NULL,
                    PRIMARY KEY (token, price)
                )
                """
            )
            conn.commit()

    def record_many(self, pairs) -> None:
        """pairs: iterable of (token, price). New (token, price) rows only."""
        now = time.time()
        rows = [(str(t), float(p), now) for t, p in pairs
                if t and isinstance(p, (int, float)) and p > 0]
        if not rows:
            return
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO price_log (token, price, seen) "
                "VALUES (?, ?, ?)", rows)
            conn.commit()

    def initial(self, token: str) -> Optional[float]:
        """The earliest price we ever recorded for this token."""
        with closing(sqlite3.connect(self.path)) as conn:
            cur = conn.execute(
                "SELECT price FROM price_log WHERE token = ? "
                "ORDER BY seen ASC, price DESC LIMIT 1", (str(token),))
            row = cur.fetchone()
            return float(row[0]) if row else None
