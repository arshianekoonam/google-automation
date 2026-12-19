"""Official Gmail REST API connector (OAuth2, readonly scope)."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List

from ..models import EmailMessage
from .base import EmailConnector, strip_html

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


class GmailApiConnector(EmailConnector):
    """Fetches recent messages via google-api-python-client (gmail.readonly)."""

    backend_name = "Official Gmail API (OAuth2)"

    def __init__(
        self,
        mailbox: str,
        credentials_file: Path,
        token_file: Path,
    ) -> None:
        self.mailbox = mailbox
        self.credentials_file = credentials_file
        self.token_file = token_file

    def is_configured(self) -> bool:
        return self.token_file.is_file()

    def authorize_interactive(self) -> Path:
        """Run one-time browser OAuth2 consent flow and persist token.json."""
        if not self.credentials_file.is_file():
            raise FileNotFoundError(
                f"OAuth client secrets not found at {self.credentials_file}. "
                "Download Desktop App credentials.json from Google Cloud Console."
            )
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), GMAIL_SCOPES)
        creds = flow.run_local_server(port=0)
        self.token_file.write_text(creds.to_json(), encoding="utf-8")
        return self.token_file

    async def fetch_recent(self, lookback_days: int = 7, max_results: int = 50) -> List[EmailMessage]:
        if not self.is_configured():
            return []
        return await asyncio.to_thread(self._fetch_sync, lookback_days, max_results)

    def _build_service(self) -> Any:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(str(self.token_file), GMAIL_SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                self.token_file.write_text(creds.to_json(), encoding="utf-8")
            else:
                raise RuntimeError("Gmail OAuth token invalid/expired; re-run with --auth-gmail.")
        return build("gmail", "v1", credentials=creds, cache_discovery=False)

    def _fetch_sync(self, lookback_days: int, max_results: int) -> List[EmailMessage]:
        service = self._build_service()
        resp = (
            service.users()
            .messages()
            .list(userId="me", q=f"newer_than:{lookback_days}d", maxResults=max_results)
            .execute()
        )
        items = resp.get("messages", [])
        parsed: List[EmailMessage] = []
        # Reverse so oldest are processed first
        for item in reversed(items):
            full_msg = (
                service.users()
                .messages()
                .get(userId="me", id=item["id"], format="full")
                .execute()
            )
            parsed.append(self._parse_api_message(full_msg))
        return parsed

    @staticmethod
    def _parse_api_message(raw: Dict[str, Any]) -> EmailMessage:
        payload = raw.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        sender_name, sender_email = parseaddr(headers.get("from", ""))
        subject = headers.get("subject", "")
        msgid = headers.get("message-id", "").strip() or f"<gmail-{raw['id']}>"

        internal_ms = int(raw.get("internalDate", "0"))
        if internal_ms > 0:
            received_at = datetime.fromtimestamp(internal_ms / 1000.0, tz=timezone.utc)
        elif headers.get("date"):
            dt = parsedate_to_datetime(headers["date"])
            received_at = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        else:
            received_at = datetime.now(timezone.utc)

        body_text, attachments = GmailApiConnector._walk_parts(payload)
        gmail_url = f"https://mail.google.com/mail/u/0/#inbox/{raw['id']}"
        return EmailMessage(
            message_id=msgid,
            sender_name=sender_name,
            sender_email=sender_email.lower(),
            subject=subject,
            snippet=raw.get("snippet", "") or body_text[:300],
            body_text=body_text,
            received_at=received_at,
            gmail_url=gmail_url,
            attachments=tuple(attachments),
            labels=tuple(raw.get("labelIds", [])),
            raw_uid=raw.get("id"),
        )

    @staticmethod
    def _walk_parts(payload: Dict[str, Any]) -> tuple[str, List[str]]:
        plain_chunks: List[str] = []
        html_chunks: List[str] = []
        attachments: List[str] = []

        def recurse(node: Dict[str, Any]) -> None:
            filename = node.get("filename") or ""
            if filename:
                attachments.append(filename)
            mime_type = node.get("mimeType", "")
            data = node.get("body", {}).get("data")
            if data and not filename:
                decoded = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
                if mime_type == "text/plain":
                    plain_chunks.append(decoded)
                elif mime_type == "text/html":
                    html_chunks.append(decoded)
            for child in node.get("parts", []) or []:
                recurse(child)

        recurse(payload)
        if plain_chunks:
            text = " ".join("\n".join(plain_chunks).split())
        elif html_chunks:
            text = strip_html("\n".join(html_chunks))
        else:
            text = ""
        return text[:8000], attachments
