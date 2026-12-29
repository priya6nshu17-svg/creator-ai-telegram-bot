"""SQLite storage layer for the Creator AI Agent Telegram Bot."""

from __future__ import annotations

import csv
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path(os.getenv("DB_PATH", "data/creator_bot.db"))


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    """Create tables if they do not exist."""
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS clients (
                chat_id INTEGER PRIMARY KEY,
                name TEXT DEFAULT '',
                username TEXT DEFAULT '',
                ig_handle TEXT DEFAULT '',
                niche TEXT DEFAULT '',
                audience TEXT DEFAULT '',
                tone TEXT DEFAULT 'friendly, simple, engaging',
                goal TEXT DEFAULT 'grow followers and land brand collabs',
                competitors TEXT DEFAULT '',
                weekly_plan TEXT DEFAULT '',
                sunday_research TEXT DEFAULT '',
                wednesday_insights TEXT DEFAULT '',
                last_brand_email TEXT DEFAULT '',
                active INTEGER DEFAULT 1,
                updated_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS brands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                niche TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                added_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS client_brands_sent (
                chat_id INTEGER NOT NULL,
                brand_id INTEGER NOT NULL,
                sent_at TEXT NOT NULL,
                PRIMARY KEY (chat_id, brand_id),
                FOREIGN KEY (chat_id) REFERENCES clients(chat_id) ON DELETE CASCADE,
                FOREIGN KEY (brand_id) REFERENCES brands(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (chat_id) REFERENCES clients(chat_id) ON DELETE CASCADE
            );
            """
        )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def upsert_client(chat_id: int, name: str = "", username: str = "") -> dict[str, Any]:
    with _connect() as conn:
        existing = conn.execute(
            "SELECT * FROM clients WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE clients SET name = ?, username = ?, updated_at = ? WHERE chat_id = ?",
                (name or existing["name"], username or existing["username"], _now_iso(), chat_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO clients (chat_id, name, username, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (chat_id, name, username, _now_iso()),
            )
        row = conn.execute(
            "SELECT * FROM clients WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return dict(row)


def get_client(chat_id: int) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM clients WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return dict(row) if row else None


def get_all_clients(active_only: bool = True) -> list[dict[str, Any]]:
    with _connect() as conn:
        if active_only:
            rows = conn.execute(
                "SELECT * FROM clients WHERE active = 1 ORDER BY updated_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM clients ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]


def update_client_field(chat_id: int, **fields: Any) -> None:
    if not fields:
        return
    allowed = {
        "name",
        "username",
        "ig_handle",
        "niche",
        "audience",
        "tone",
        "goal",
        "competitors",
        "weekly_plan",
        "sunday_research",
        "wednesday_insights",
        "last_brand_email",
        "active",
    }
    clean = {k: v for k, v in fields.items() if k in allowed}
    if not clean:
        return
    clean["updated_at"] = _now_iso()
    cols = ", ".join(f"{k} = ?" for k in clean)
    vals = list(clean.values()) + [chat_id]
    with _connect() as conn:
        conn.execute(f"UPDATE clients SET {cols} WHERE chat_id = ?", vals)


def add_brands(rows: list[tuple[str, str, str, str]]) -> tuple[int, int]:
    """Insert (brand_name, email, niche, notes) rows. Returns (added, skipped)."""
    added = 0
    skipped = 0
    now = _now_iso()
    with _connect() as conn:
        for brand_name, email, niche, notes in rows:
            brand_name = brand_name.strip()
            email = email.strip().lower()
            if not brand_name or not email or "@" not in email:
                skipped += 1
                continue
            try:
                conn.execute(
                    """
                    INSERT INTO brands (brand_name, email, niche, notes, added_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (brand_name, email, niche.strip(), notes.strip(), now),
                )
                added += 1
            except sqlite3.IntegrityError:
                skipped += 1
    return added, skipped


def import_brands_from_csv(csv_path: str | Path) -> tuple[int, int]:
    """Load brands from a CSV with columns: brand_name, email, niche, notes."""
    path = Path(csv_path)
    if not path.exists():
        return 0, 0
    rows: list[tuple[str, str, str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for item in reader:
            rows.append(
                (
                    item.get("brand_name", "") or item.get("brand", ""),
                    item.get("email", ""),
                    item.get("niche", ""),
                    item.get("notes", ""),
                )
            )
    return add_brands(rows)


def get_next_unsent_brand(chat_id: int) -> dict[str, Any] | None:
    """Return the next brand this client has not received yet."""
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT b.* FROM brands b
            WHERE b.id NOT IN (
                SELECT brand_id FROM client_brands_sent WHERE chat_id = ?
            )
            ORDER BY b.id ASC
            LIMIT 1
            """,
            (chat_id,),
        ).fetchone()
        return dict(row) if row else None


def mark_brand_sent(chat_id: int, brand_id: int) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO client_brands_sent (chat_id, brand_id, sent_at)
            VALUES (?, ?, ?)
            """,
            (chat_id, brand_id, _now_iso()),
        )


def count_brands_total() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM brands").fetchone()
        return int(row["c"]) if row else 0


def count_brands_remaining(chat_id: int) -> int:
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS c FROM brands b
            WHERE b.id NOT IN (
                SELECT brand_id FROM client_brands_sent WHERE chat_id = ?
            )
            """,
            (chat_id,),
        ).fetchone()
        return int(row["c"]) if row else 0


def append_chat_message(chat_id: int, role: str, content: str, max_keep: int = 12) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO chat_history (chat_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (chat_id, role, content, _now_iso()),
        )
        conn.execute(
            """
            DELETE FROM chat_history
            WHERE chat_id = ?
              AND id NOT IN (
                  SELECT id FROM chat_history
                  WHERE chat_id = ?
                  ORDER BY id DESC
                  LIMIT ?
              )
            """,
            (chat_id, chat_id, max_keep),
        )


def get_chat_history(chat_id: int, limit: int = 10) -> list[dict[str, str]]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT role, content FROM chat_history
            WHERE chat_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (chat_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]
