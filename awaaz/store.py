"""SQLite storage for Awaaz: sessions, bookings, reference counter.

One row per customer in `sessions` holds the conversation state and
the fields collected so far (as JSON), with a last-activity timestamp;
a session idle longer than the TTL is treated as gone, so a customer
who walks away mid-booking restarts cleanly on their next message.

Completed bookings go to `bookings`, including the transcript of the
customer's original request (for voice bookings, what Whisper heard).

All queries are parameterized — no string-built SQL anywhere.
"""

from __future__ import annotations

import json
import sqlite3
import time

REFERENCE_BASE = 1001  # first reference: <PREFIX>-1001 (AWZ-1001)


class Store:
    """A tiny SQLite-backed store. One instance per database file."""

    def __init__(self, db_path: str, ttl_seconds: int = 30 * 60):
        self.db_path = db_path
        self.ttl_seconds = ttl_seconds
        self.init_db()

    # -- plumbing ------------------------------------------------------

    def _db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        with self._db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    customer_id TEXT PRIMARY KEY,
                    state       TEXT NOT NULL,
                    data        TEXT NOT NULL,
                    updated_at  REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookings (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    reference     TEXT UNIQUE NOT NULL,
                    customer_id   TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    phone         TEXT NOT NULL,
                    service       TEXT NOT NULL,
                    price         INTEGER,
                    slot          TEXT NOT NULL,
                    transcript    TEXT NOT NULL DEFAULT '',
                    status        TEXT NOT NULL DEFAULT 'confirmed',
                    created_at    REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key   TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)",
                ("next_reference", REFERENCE_BASE),
            )

    # -- sessions --------------------------------------------------------

    def load_session(self, customer_id: str) -> tuple[str, dict] | None:
        """Return (state, data), or None if absent/expired (TTL idle)."""
        with self._db() as conn:
            row = conn.execute(
                "SELECT state, data, updated_at FROM sessions "
                "WHERE customer_id = ?",
                (customer_id,),
            ).fetchone()
        if row is None:
            return None
        if time.time() - row["updated_at"] > self.ttl_seconds:
            self.delete_session(customer_id)
            return None
        return row["state"], json.loads(row["data"])

    def save_session(self, customer_id: str, state: str,
                     data: dict) -> None:
        with self._db() as conn:
            conn.execute(
                """
                INSERT INTO sessions (customer_id, state, data, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(customer_id) DO UPDATE SET
                    state = excluded.state,
                    data = excluded.data,
                    updated_at = excluded.updated_at
                """,
                (customer_id, state, json.dumps(data), time.time()),
            )

    def delete_session(self, customer_id: str) -> None:
        with self._db() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE customer_id = ?",
                (customer_id,),
            )

    # -- bookings --------------------------------------------------------

    def reserve_reference(self, prefix: str) -> str:
        """Atomically take the next booking reference, e.g. AWZ-1001."""
        with self._db() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?",
                ("next_reference",),
            ).fetchone()
            number = row["value"]
            conn.execute(
                "UPDATE meta SET value = ? WHERE key = ?",
                (number + 1, "next_reference"),
            )
        return f"{prefix}-{number}"

    def save_booking(self, booking: dict) -> None:
        """Insert a completed booking. Expects keys: reference,
        customer_id, name, phone, service, price, slot, transcript."""
        with self._db() as conn:
            conn.execute(
                """
                INSERT INTO bookings
                    (reference, customer_id, customer_name, phone,
                     service, price, slot, transcript, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?)
                """,
                (
                    booking["reference"],
                    booking["customer_id"],
                    booking["name"],
                    booking["phone"],
                    booking["service"],
                    booking.get("price"),
                    booking["slot"],
                    booking.get("transcript", ""),
                    time.time(),
                ),
            )

    def get_booking(self, reference: str) -> sqlite3.Row | None:
        with self._db() as conn:
            return conn.execute(
                "SELECT * FROM bookings WHERE reference = ?",
                (reference,),
            ).fetchone()

    def latest_booking(self, customer_id: str) -> sqlite3.Row | None:
        """The customer's most recent confirmed booking, if any."""
        with self._db() as conn:
            return conn.execute(
                "SELECT * FROM bookings WHERE customer_id = ? "
                "AND status = 'confirmed' "
                "ORDER BY id DESC LIMIT 1",
                (customer_id,),
            ).fetchone()

    def cancel_booking(self, reference: str) -> bool:
        """Mark a confirmed booking cancelled. True if one changed."""
        with self._db() as conn:
            cur = conn.execute(
                "UPDATE bookings SET status = 'cancelled' "
                "WHERE reference = ? AND status = 'confirmed'",
                (reference,),
            )
            return cur.rowcount > 0

    def all_bookings(self) -> list[sqlite3.Row]:
        with self._db() as conn:
            return conn.execute(
                "SELECT * FROM bookings ORDER BY id"
            ).fetchall()
