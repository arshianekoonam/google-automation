"""Domain models for email messages, classification results, and user rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class Priority(str, Enum):
    """Alert urgency tiers ordered from highest to lowest."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    NORMAL = "NORMAL"
    IGNORE = "IGNORE"

    @property
    def rank(self) -> int:
        return {
            Priority.CRITICAL: 3,
            Priority.HIGH: 2,
            Priority.NORMAL: 1,
            Priority.IGNORE: 0,
        }[self]


@dataclass(frozen=True)
class EmailMessage:
    """Normalized representation of an incoming Gmail message."""

    message_id: str
    sender_name: str
    sender_email: str
    subject: str
    snippet: str
    body_text: str = ""
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    gmail_url: str = ""
    attachments: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()
    raw_uid: Optional[str] = None

    @property
    def sender_domain(self) -> str:
        """Extract lowercase domain from sender_email."""
        if "@" not in self.sender_email:
            return ""
        return self.sender_email.rsplit("@", 1)[-1].strip().lower()


@dataclass(frozen=True)
class ClassificationResult:
    """Outcome of scoring an EmailMessage for academic/immigration relevance."""

    priority: Priority
    score: int
    category: str
    country_tag: str
    matched_rules: tuple[str, ...] = ()
    action_hints: tuple[str, ...] = ()
    should_notify: bool = False


@dataclass(frozen=True)
class CustomRule:
    """User-defined watch rule stored in SQLite and managed via Telegram."""

    id: int
    rule_type: str  # "domain" | "keyword" | "ignore"
    pattern: str
    note: str = ""
    created_at: str = ""
