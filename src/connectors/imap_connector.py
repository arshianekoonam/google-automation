"""Gmail IMAP connector using standard SSL + Google App Password."""

from __future__ import annotations

import asyncio
import imaplib
from datetime import datetime, timedelta, timezone
from typing import List

from ..models import EmailMessage
from .base import EmailConnector, parse_rfc822_bytes


class ImapConnector(EmailConnector):
    """Fetches recent messages via imap.gmail.com with zero 7-day OAuth expiry."""

    backend_name = "Gmail IMAP (App Password)"

    def __init__(
        self,
        host: str,
        port: int,
        mailbox_folder: str,
        username: str,
        app_password: str,
    ) -> None:
        self.host = host
        self.port = port
        self.mailbox_folder = mailbox_folder
        self.username = username
        self.app_password = app_password

    def is_configured(self) -> bool:
        return bool(self.username and self.app_password)

    async def fetch_recent(self, lookback_days: int = 7, max_results: int = 50) -> List[EmailMessage]:
        if not self.is_configured():
            return []
        return await asyncio.to_thread(self._fetch_sync, lookback_days, max_results)

    def _fetch_sync(self, lookback_days: int, max_results: int) -> List[EmailMessage]:
        since_date = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%d-%b-%Y")
        messages: List[EmailMessage] = []

        conn = imaplib.IMAP4_SSL(self.host, self.port, timeout=25)
        try:
            conn.login(self.username, self.app_password)
            status, _ = conn.select(self.mailbox_folder, readonly=True)
            if status != "OK":
                raise RuntimeError(f"Unable to select IMAP folder: {self.mailbox_folder}")

            search_status, data = conn.uid("search", None, "SINCE", since_date)
            if search_status != "OK" or not data or not data[0]:
                return []

            uids = data[0].split()
            target_uids = uids[-max_results:]
            for uid in target_uids:
                fetch_status, msg_data = conn.uid("fetch", uid, "(BODY.PEEK[])")
                if fetch_status != "OK" or not msg_data:
                    continue
                for item in msg_data:
                    if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                        parsed = parse_rfc822_bytes(bytes(item[1]), raw_uid=uid.decode("ascii", errors="ignore"))
                        messages.append(parsed)
                        break
        finally:
            try:
                conn.logout()
            except Exception:
                pass

        return messages
