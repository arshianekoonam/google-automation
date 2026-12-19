"""SQLite persistence for deduplication, alert history, dynamic rules, and monitor state."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import ClassificationResult, CustomRule, EmailMessage


class MonitorStorage:
    """Thread-safe SQLite store backing the email monitor and Telegram bot commands."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_emails (
                    message_id TEXT PRIMARY KEY,
                    sender_email TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    score INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    country_tag TEXT NOT NULL,
                    notified INTEGER NOT NULL DEFAULT 0,
                    gmail_url TEXT NOT NULL DEFAULT '',
                    received_at TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_seen_notified_processed
                ON seen_emails (notified, processed_at DESC);

                CREATE TABLE IF NOT EXISTS custom_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_type TEXT NOT NULL,
                    pattern TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(rule_type, pattern)
                );

                CREATE TABLE IF NOT EXISTS monitor_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def is_seen(self, message_id: str) -> bool:
        """Return True if message_id has already been processed."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM seen_emails WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            return row is not None

    def save_processed_email(
        self,
        email: EmailMessage,
        result: ClassificationResult,
    ) -> None:
        """Persist processed email metadata for deduplication and /recent history."""
        now_iso = datetime.now(timezone.utc).isoformat()
        recv_iso = email.received_at.isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO seen_emails (
                    message_id, sender_email, subject, priority, score,
                    category, country_tag, notified, gmail_url, received_at, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    email.message_id,
                    email.sender_email,
                    email.subject,
                    result.priority.value,
                    result.score,
                    result.category,
                    result.country_tag,
                    1 if result.should_notify else 0,
                    email.gmail_url,
                    recv_iso,
                    now_iso,
                ),
            )

    def get_recent_alerts(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Fetch most recent notified alerts ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT message_id, sender_email, subject, priority, score,
                       category, country_tag, gmail_url, received_at, processed_at
                FROM seen_emails
                WHERE notified = 1
                ORDER BY processed_at DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
            return [dict(row) for row in rows]

    def add_rule(self, rule_type: str, pattern: str, note: str = "") -> bool:
        """Add a custom watch/ignore rule. Returns True if newly inserted."""
        clean_type = rule_type.strip().lower()
        clean_pattern = pattern.strip().lower()
        if clean_type not in {"domain", "keyword", "ignore"} or not clean_pattern:
            raise ValueError("rule_type must be domain|keyword|ignore and pattern non-empty")
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO custom_rules (rule_type, pattern, note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (clean_type, clean_pattern, note.strip(), now_iso),
            )
            return cur.rowcount > 0

    def remove_rule(self, rule_id_or_pattern: str) -> int:
        """Delete rule by numeric ID or pattern string. Returns number of deleted rows."""
        target = rule_id_or_pattern.strip().lower()
        with self._connect() as conn:
            if target.isdigit():
                cur = conn.execute("DELETE FROM custom_rules WHERE id = ?", (int(target),))
            else:
                cur = conn.execute("DELETE FROM custom_rules WHERE pattern = ?", (target,))
            return cur.rowcount

    def list_rules(self) -> List[CustomRule]:
        """Return all persisted custom user rules."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, rule_type, pattern, note, created_at FROM custom_rules ORDER BY id ASC"
            ).fetchall()
            return [
                CustomRule(
                    id=row["id"],
                    rule_type=row["rule_type"],
                    pattern=row["pattern"],
                    note=row["note"],
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    def set_meta(self, key: str, value: str) -> None:
        """Upsert a small state key/value string."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO monitor_meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def get_meta(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Read a state key/value string."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM monitor_meta WHERE key = ?",
                (key,),
            ).fetchone()
            return row["value"] if row else default

    def get_stats(self) -> Dict[str, Any]:
        """Return summary counts for /status display."""
        with self._connect() as conn:
            total_seen = conn.execute("SELECT COUNT(*) FROM seen_emails").fetchone()[0]
            total_notified = conn.execute(
                "SELECT COUNT(*) FROM seen_emails WHERE notified = 1"
            ).fetchone()[0]
            total_rules = conn.execute("SELECT COUNT(*) FROM custom_rules").fetchone()[0]
        return {
            "total_seen": total_seen,
            "total_notified": total_notified,
            "total_rules": total_rules,
            "last_poll_at": self.get_meta("last_poll_at", "Never"),
            "last_poll_status": self.get_meta("last_poll_status", "Idle"),
        }
