"""Abstract connector interface and shared MIME parsing helpers."""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from email import policy
from email.header import decode_header
from email.message import EmailMessage as StdEmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import List, Optional, Tuple
from urllib.parse import quote

from ..models import EmailMessage


class _HTMLTextExtractor(HTMLParser):
    """Strip HTML tags cleanly while collapsing script/style blocks."""

    def __init__(self) -> None:
        super().__init__()
        self._chunks: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._chunks.append(data.strip())

    def get_text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self._chunks)).strip()


def strip_html(raw_html: str) -> str:
    """Convert HTML string into clean plain text."""
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


def decode_mime_header(value: Optional[str]) -> str:
    """Decode RFC-2047 encoded header value into plain UTF-8 text."""
    if not value:
        return ""
    parts: List[str] = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def parse_rfc822_bytes(raw_bytes: bytes, raw_uid: Optional[str] = None) -> EmailMessage:
    """Parse raw RFC-822 email bytes into our normalized EmailMessage dataclass."""
    msg: StdEmailMessage = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    sender_name, sender_email = parseaddr(decode_mime_header(msg.get("From", "")))
    subject = decode_mime_header(msg.get("Subject", ""))

    raw_msgid = decode_mime_header(msg.get("Message-ID", "")).strip()
    if not raw_msgid:
        digest = hashlib.sha256(raw_bytes[:2048]).hexdigest()[:24]
        raw_msgid = f"<synthetic-{digest}@local>"

    clean_msgid = raw_msgid.strip("<>")
    gmail_url = f"https://mail.google.com/mail/u/0/#search/rfc822msgid%3A{quote(clean_msgid)}"

    received_at = datetime.now(timezone.utc)
    raw_date = msg.get("Date")
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            received_at = dt.astimezone(timezone.utc)
        except (TypeError, ValueError):
            pass

    body_text, attachments = _extract_body_and_attachments(msg)
    snippet = body_text[:300].strip()

    return EmailMessage(
        message_id=raw_msgid,
        sender_name=sender_name,
        sender_email=sender_email.lower(),
        subject=subject,
        snippet=snippet,
        body_text=body_text,
        received_at=received_at,
        gmail_url=gmail_url,
        attachments=tuple(attachments),
        raw_uid=raw_uid,
    )


def _decode_part_text(part: StdEmailMessage) -> str:
    """Safely decode a single MIME part payload into UTF-8 text."""
    payload = part.get_payload(decode=True)
    if not isinstance(payload, (bytes, bytearray)):
        return ""
    charset = part.get_content_charset() or "utf-8"
    return bytes(payload).decode(charset, errors="replace")


def _extract_body_and_attachments(msg: StdEmailMessage) -> Tuple[str, List[str]]:
    """Extract clean body text (prefer text/plain over HTML) and attachment names."""
    plain_parts: List[str] = []
    html_parts: List[str] = []
    attachments: List[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            disposition = (part.get_content_disposition() or "").lower()
            filename = part.get_filename()
            if filename:
                attachments.append(decode_mime_header(filename))
                continue
            if disposition == "attachment":
                continue
            ctype = part.get_content_type()
            decoded = _decode_part_text(part)
            if not decoded:
                continue
            if ctype == "text/plain":
                plain_parts.append(decoded)
            elif ctype == "text/html":
                html_parts.append(decoded)
    else:
        decoded = _decode_part_text(msg)
        if decoded:
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                plain_parts.append(decoded)

    if plain_parts:
        text = re.sub(r"\s+", " ", "\n".join(plain_parts)).strip()
    elif html_parts:
        text = strip_html("\n".join(html_parts))
    else:
        text = ""

    return text[:8000], attachments


class EmailConnector(ABC):
    """Contract implemented by all Gmail backends."""

    backend_name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials exist to fetch emails."""

    @abstractmethod
    async def fetch_recent(self, lookback_days: int = 7, max_results: int = 50) -> List[EmailMessage]:
        """Return recent EmailMessage objects ordered oldest-to-newest."""


class StandbyConnector(EmailConnector):
    """Safe no-op backend used until the user provides Gmail credentials."""

    backend_name = "Standby (No Credentials)"

    def __init__(self, mailbox: str = "") -> None:
        self.mailbox = mailbox

    def is_configured(self) -> bool:
        return False

    async def fetch_recent(self, lookback_days: int = 7, max_results: int = 50) -> List[EmailMessage]:
        return []
