"""Persistent record of listing IDs we've already seen, so we don't re-alert.

Uses a small SQLite database keyed by (search_name, listing_id).
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing


class SeenStore:
    def __init__(self, path: str = "seen.db") -> None:
        self.path = path
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen (
                    search_name TEXT NOT NULL,
                    listing_id  TEXT NOT NULL,
                    first_seen  REAL NOT NULL,
                    PRIMARY KEY (search_name, listing_id)
                )
                """
            )
            conn.commit()

    def is_seen(self, search_name: str, listing_id: str) -> bool:
        with closing(sqlite3.connect(self.path)) as conn:
            cur = conn.execute(
                "SELECT 1 FROM seen WHERE search_name = ? AND listing_id = ?",
                (search_name, listing_id),
            )
            return cur.fetchone() is not None

    def mark_seen(self, search_name: str, listing_id: str) -> None:
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO seen (search_name, listing_id, first_seen) "
                "VALUES (?, ?, ?)",
                (search_name, listing_id, time.time()),
            )
            conn.commit()

    def count(self, search_name: str) -> int:
        with closing(sqlite3.connect(self.path)) as conn:
            cur = conn.execute(
                "SELECT COUNT(*) FROM seen WHERE search_name = ?", (search_name,)
            )
            return int(cur.fetchone()[0])
