"""Full Gmail IMAP mailbox organizer, searcher, and academic-safe cleaner."""

from __future__ import annotations

import asyncio
import imaplib
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from typing import Dict, Generator, Iterable, List, Optional, Tuple

from ..classifier import EmailClassifier
from ..config import WATCHED_DOMAINS
from ..models import CustomRule, EmailMessage, Priority
from .base import decode_mime_header

_PROMO_LOCAL_HINTS: Tuple[str, ...] = (
    "newsletter",
    "marketing",
    "promo",
    "promotions",
    "deals",
    "digest",
    "offers@",
    "promo@",
)

_SECURITY_SAFE_PHRASES: Tuple[str, ...] = (
    "security alert",
    "verification code",
    "verify it's you",
    "2-step verification",
    "app password",
    "google account data",
    "sign-in attempt",
    "password changed",
)

_PROMO_SUBJECT_HINTS: Tuple[str, ...] = (
    "unsubscribe",
    "% off",
    "discount",
    "black friday",
    "sale",
    "flash deal",
    "special offer",
    "newsletter",
    "weekly digest",
    "webinar",
    "limited time",
    "price drop",
)

_ACADEMIC_SUFFIXES: Tuple[str, ...] = (".edu", ".ac.")


@dataclass(frozen=True)
class MailboxSummary:
    """High-level counts and detected special folders for Gmail."""

    inbox_total: int
    inbox_unread: int
    spam_total: int
    inbox_folder: str
    spam_folder: str
    trash_folder: str


@dataclass(frozen=True)
class EmailHeaderItem:
    """Lightweight header representation returned by search and cleanup previews."""

    uid: str
    folder: str
    sender_name: str
    sender_email: str
    subject: str
    received_at: datetime
    has_list_unsubscribe: bool
    is_unread: bool = False

    def to_email_message(self) -> EmailMessage:
        return EmailMessage(
            message_id=f"<header-{self.folder}-{self.uid}@local>",
            sender_name=self.sender_name,
            sender_email=self.sender_email,
            subject=self.subject,
            snippet="",
            received_at=self.received_at,
            raw_uid=self.uid,
        )


@dataclass(frozen=True)
class CleanupPlan:
    """Dry-run result separating safe-to-clean clutter from protected academic emails."""

    mode: str
    source_folder: str
    candidates: Tuple[EmailHeaderItem, ...]
    protected_skipped: Tuple[EmailHeaderItem, ...]
    scanned_count: int


def parse_header_bytes(
    uid: str,
    folder: str,
    raw_bytes: bytes,
    is_unread: bool = False,
) -> EmailHeaderItem:
    """Parse lightweight IMAP header bytes into an EmailHeaderItem."""
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    sender_name, sender_email = parseaddr(decode_mime_header(msg.get("From", "")))
    subject = decode_mime_header(msg.get("Subject", "")) or "(No Subject)"
    has_unsub = bool(msg.get("List-Unsubscribe"))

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

    return EmailHeaderItem(
        uid=uid,
        folder=folder,
        sender_name=sender_name,
        sender_email=sender_email.lower(),
        subject=subject,
        received_at=received_at,
        has_list_unsubscribe=has_unsub,
        is_unread=is_unread,
    )


def is_protected_academic(
    item: EmailHeaderItem,
    classifier: EmailClassifier,
    custom_rules: Iterable[CustomRule] = (),
) -> bool:
    """Return True if an email looks academic/immigration/important so auto-clean skips it."""
    email_obj = item.to_email_message()
    dom = email_obj.sender_domain
    if any(dom == w or dom.endswith("." + w) for w in WATCHED_DOMAINS):
        return True
    if any(dom.endswith(suf) or suf in dom for suf in _ACADEMIC_SUFFIXES):
        return True
    result = classifier.classify(email_obj, custom_rules=custom_rules)
    return result.priority != Priority.IGNORE


def is_promotional_candidate(item: EmailHeaderItem) -> bool:
    """Detect automated newsletters and marketing clutter while skipping security notices."""
    sender = item.sender_email.lower()
    subj = item.subject.lower()
    if sender.endswith("@accounts.google.com") or "noreply-accounts@google.com" in sender:
        return False
    if any(sec in subj for sec in _SECURITY_SAFE_PHRASES):
        return False
    if item.has_list_unsubscribe:
        return True
    if any(hint in sender for hint in _PROMO_LOCAL_HINTS):
        return True
    return any(hint in subj for hint in _PROMO_SUBJECT_HINTS)


def _quote_imap_folder(folder: str) -> str:
    escaped = folder.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _parse_list_folder(line_bytes: bytes) -> tuple[str, str]:
    """Extract (flags_text, folder_name) from an IMAP LIST response line."""
    line = line_bytes.decode("utf-8", errors="replace")
    m = re.match(r'^\(([^)]*)\)\s+"[^"]*"\s+(.+)$', line)
    if not m:
        return "", ""
    flags = m.group(1)
    folder = m.group(2).strip()
    if folder.startswith('"') and folder.endswith('"'):
        folder = folder[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return flags, folder


class ImapMailboxManager:
    """Provides search, stats, safe spam/promo cleanup, mark-read, and spam rescue over IMAP."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        app_password: str,
        inbox_folder: str = "INBOX",
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.app_password = app_password
        self.inbox_folder = inbox_folder

    def is_configured(self) -> bool:
        return bool(self.username and self.app_password)

    @contextmanager
    def _connect(self) -> Generator[imaplib.IMAP4_SSL, None, None]:
        if not self.is_configured():
            raise RuntimeError("Gmail IMAP is not configured (set GMAIL_ADDRESS and GMAIL_APP_PASSWORD).")
        conn = imaplib.IMAP4_SSL(self.host, self.port, timeout=30)
        try:
            conn.login(self.username, self.app_password)
            yield conn
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def _detect_special_folders(self, conn: imaplib.IMAP4_SSL) -> Dict[str, str]:
        folders = {
            "inbox": self.inbox_folder,
            "spam": "[Gmail]/Spam",
            "trash": "[Gmail]/Trash",
        }
        status, lines = conn.list()
        if status != "OK" or not lines:
            return folders
        for raw in lines:
            if not isinstance(raw, (bytes, bytearray)):
                continue
            flags, name = _parse_list_folder(bytes(raw))
            if not name:
                continue
            if "\\Junk" in flags:
                folders["spam"] = name
            elif "\\Trash" in flags:
                folders["trash"] = name
        return folders

    async def get_summary(self) -> MailboxSummary:
        return await asyncio.to_thread(self._get_summary_sync)

    def _get_summary_sync(self) -> MailboxSummary:
        with self._connect() as conn:
            special = self._detect_special_folders(conn)
            inbox_total = self._folder_count(conn, special["inbox"], "ALL")
            inbox_unread = self._folder_count(conn, special["inbox"], "UNSEEN")
            spam_total = self._folder_count(conn, special["spam"], "ALL")
            return MailboxSummary(
                inbox_total=inbox_total,
                inbox_unread=inbox_unread,
                spam_total=spam_total,
                inbox_folder=special["inbox"],
                spam_folder=special["spam"],
                trash_folder=special["trash"],
            )

    @staticmethod
    def _folder_count(conn: imaplib.IMAP4_SSL, folder: str, criteria: str) -> int:
        st, _ = conn.select(_quote_imap_folder(folder), readonly=True)
        if st != "OK":
            return 0
        s_st, data = conn.uid("SEARCH", criteria)
        if s_st != "OK" or not data or not data[0]:
            return 0
        return len(data[0].split())

    async def search_messages(
        self,
        query: str = "",
        folder: Optional[str] = None,
        unread_only: bool = False,
        limit: int = 20,
        scan_window: int = 120,
    ) -> List[EmailHeaderItem]:
        return await asyncio.to_thread(
            self._search_sync, query, folder, unread_only, limit, scan_window
        )

    def _search_sync(
        self,
        query: str,
        folder: Optional[str],
        unread_only: bool,
        limit: int,
        scan_window: int,
    ) -> List[EmailHeaderItem]:
        with self._connect() as conn:
            target_folder = folder or self.inbox_folder
            if target_folder.lower() == "spam":
                target_folder = self._detect_special_folders(conn)["spam"]
            elif target_folder.lower() == "trash":
                target_folder = self._detect_special_folders(conn)["trash"]

            st, _ = conn.select(_quote_imap_folder(target_folder), readonly=True)
            if st != "OK":
                raise RuntimeError(f"Cannot select folder: {target_folder}")

            criteria = "UNSEEN" if unread_only else "ALL"
            s_st, data = conn.uid("SEARCH", criteria)
            if s_st != "OK" or not data or not data[0]:
                return []

            uids = data[0].split()[-scan_window:]
            q = query.strip().lower()
            headers = self._fetch_headers_batch(conn, target_folder, uids)
            matched: List[EmailHeaderItem] = []
            for item in reversed(headers):
                if not q or q in item.sender_email or q in item.sender_name.lower() or q in item.subject.lower():
                    matched.append(item)
                    if len(matched) >= limit:
                        break
            return matched

    @staticmethod
    def _fetch_headers_batch(
        conn: imaplib.IMAP4_SSL,
        folder: str,
        uids: List[bytes],
    ) -> List[EmailHeaderItem]:
        items: List[EmailHeaderItem] = []
        if not uids:
            return items
        uid_csv = b",".join(uids).decode("ascii")
        st, raw_list = conn.uid(
            "FETCH",
            uid_csv,
            "(FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE LIST-UNSUBSCRIBE)])",
        )
        if st != "OK" or not raw_list:
            return items
        for entry in raw_list:
            if not isinstance(entry, tuple) or len(entry) < 2:
                continue
            meta_bytes, hdr_bytes = entry[0], entry[1]
            if not isinstance(meta_bytes, (bytes, bytearray)) or not isinstance(hdr_bytes, (bytes, bytearray)):
                continue
            meta_str = bytes(meta_bytes).decode("ascii", errors="replace")
            m_uid = re.search(r"UID\s+(\d+)", meta_str)
            if not m_uid:
                continue
            is_unread = "\\Seen" not in meta_str
            items.append(
                parse_header_bytes(
                    uid=m_uid.group(1),
                    folder=folder,
                    raw_bytes=bytes(hdr_bytes),
                    is_unread=is_unread,
                )
            )
        return items

    async def preview_cleanup(
        self,
        mode: str = "promos",
        older_than_days: int = 7,
        max_scan: int = 120,
        limit: int = 40,
        custom_rules: Iterable[CustomRule] = (),
    ) -> CleanupPlan:
        return await asyncio.to_thread(
            self._preview_cleanup_sync,
            mode,
            older_than_days,
            max_scan,
            limit,
            list(custom_rules),
        )

    def _preview_cleanup_sync(
        self,
        mode: str,
        older_than_days: int,
        max_scan: int,
        limit: int,
        custom_rules: List[CustomRule],
    ) -> CleanupPlan:
        clf = EmailClassifier()
        with self._connect() as conn:
            special = self._detect_special_folders(conn)
            source_folder = special["spam"] if mode == "spam" else special["inbox"]
            st, _ = conn.select(_quote_imap_folder(source_folder), readonly=True)
            if st != "OK":
                return CleanupPlan(mode, source_folder, (), (), 0)

            if mode == "spam":
                s_st, data = conn.uid("SEARCH", "ALL")
            elif older_than_days > 0:
                cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).strftime("%d-%b-%Y")
                s_st, data = conn.uid("SEARCH", "BEFORE", cutoff)
            else:
                s_st, data = conn.uid("SEARCH", "ALL")

            if s_st != "OK" or not data or not data[0]:
                return CleanupPlan(mode, source_folder, (), (), 0)

            uids = data[0].split()[-max_scan:]
            items = self._fetch_headers_batch(conn, source_folder, uids)

            candidates: List[EmailHeaderItem] = []
            protected: List[EmailHeaderItem] = []
            for item in reversed(items):
                if is_protected_academic(item, clf, custom_rules):
                    protected.append(item)
                    continue
                if mode == "spam" or is_promotional_candidate(item):
                    candidates.append(item)
                    if len(candidates) >= limit:
                        break

            return CleanupPlan(
                mode=mode,
                source_folder=source_folder,
                candidates=tuple(candidates),
                protected_skipped=tuple(protected),
                scanned_count=len(items),
            )

    async def apply_action(
        self,
        uids: List[str],
        source_folder: str,
        action: str = "trash",
    ) -> int:
        if not uids:
            return 0
        return await asyncio.to_thread(self._apply_action_sync, uids, source_folder, action)

    def _apply_action_sync(self, uids: List[str], source_folder: str, action: str) -> int:
        clean_uids = [u.strip() for u in uids if u.strip().isdigit()]
        if not clean_uids:
            return 0
        uid_csv = ",".join(clean_uids)

        with self._connect() as conn:
            special = self._detect_special_folders(conn)
            st, _ = conn.select(_quote_imap_folder(source_folder), readonly=False)
            if st != "OK":
                raise RuntimeError(f"Failed selecting folder {source_folder} in read-write mode")

            if action == "mark_read":
                conn.uid("STORE", uid_csv, "+FLAGS.SILENT", "(\\Seen)")
                return len(clean_uids)

            if action == "rescue_to_inbox":
                c_st, _ = conn.uid("COPY", uid_csv, _quote_imap_folder(special["inbox"]))
                if c_st == "OK":
                    conn.uid("STORE", uid_csv, "+FLAGS.SILENT", "(\\Deleted)")
                    conn.expunge()
                return len(clean_uids)

            if action == "archive":
                # Deleting from Gmail INBOX archives into All Mail
                conn.uid("STORE", uid_csv, "+FLAGS.SILENT", "(\\Deleted)")
                conn.expunge()
                return len(clean_uids)

            if action == "trash":
                trash = special["trash"]
                if source_folder != trash and source_folder != special["spam"]:
                    c_st, _ = conn.uid("COPY", uid_csv, _quote_imap_folder(trash))
                    if c_st != "OK":
                        raise RuntimeError(f"Failed copying messages to {trash}")
                conn.uid("STORE", uid_csv, "+FLAGS.SILENT", "(\\Deleted)")
                conn.expunge()
                return len(clean_uids)

            raise ValueError(f"Unsupported action: {action}")
