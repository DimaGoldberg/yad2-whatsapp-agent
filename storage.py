"""
storage.py - SQLite-backed store for seen listing IDs.
Prevents sending duplicate alerts across polling cycles.
"""

import os
import sqlite3
from pathlib import Path

_db_env = os.environ.get("DB_PATH")
DB_PATH = Path(_db_env) if _db_env else Path(__file__).parent / "seen_listings.db"


def _connect():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS seen_listings "
        "(id TEXT PRIMARY KEY, seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.commit()
    return conn


def filter_new(listing_ids):
    if not listing_ids:
        return []
    with _connect() as conn:
        placeholders = ",".join("?" * len(listing_ids))
        rows = conn.execute(
            "SELECT id FROM seen_listings WHERE id IN ({})".format(placeholders),
            listing_ids,
        ).fetchall()
    seen = {row[0] for row in rows}
    return [lid for lid in listing_ids if lid not in seen]


def mark_seen(listing_ids):
    if not listing_ids:
        return
    with _connect() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO seen_listings (id) VALUES (?)",
            [(lid,) for lid in listing_ids],
        )
        conn.commit()


def seen_count():
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM seen_listings").fetchone()[0]
