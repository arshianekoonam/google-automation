"""Gmail SMTP sender using SSL/TLS and Google App Password."""

from __future__ import annotations

import asyncio
import mimetypes
import re
import smtplib
from email.message import EmailMessage as MimeEmailMessage
from pathlib import Path
from typing import Iterable, List, Tuple

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def parse_recipient_list(raw_recipients: str) -> List[str]:
    """Parse and validate comma-separated email addresses."""
    items = [part.strip() for part in raw_recipients.split(",") if part.strip()]
    if not items:
        raise ValueError("At least one recipient email address is required.")
    for addr in items:
        if not _EMAIL_RE.match(addr):
            raise ValueError(f"Invalid recipient email address: {addr}")
    return items


def build_mime_email(
    sender_email: str,
    recipients: List[str],
    subject: str,
    body_text: str,
    cc: List[str] | None = None,
    attachments: Iterable[Path] = (),
) -> MimeEmailMessage:
    """Build an RFC-2822 UTF-8 email message with optional attachments."""
    msg = MimeEmailMessage()
    msg["From"] = sender_email
    msg["To"] = ", ".join(recipients)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject.strip()
    msg.set_content(body_text, subtype="plain", charset="utf-8")

    for file_path in attachments:
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Attachment not found: {path}")
        ctype, _ = mimetypes.guess_type(str(path))
        maintype, subtype = (ctype.split("/", 1) if ctype and "/" in ctype else ("application", "octet-stream"))
        msg.add_attachment(
            path.read_bytes(),
            maintype=maintype,
            subtype=subtype,
            filename=path.name,
        )
    return msg


class SmtpSender:
    """Sends outbound emails from the configured Gmail account."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        app_password: str,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.app_password = app_password

    def is_configured(self) -> bool:
        return bool(self.username and self.app_password)

    async def send_email(
        self,
        to_addresses: str,
        subject: str,
        body_text: str,
        cc_addresses: str = "",
        attachments: Tuple[Path, ...] = (),
    ) -> List[str]:
        """Validate, construct, and send an email asynchronously."""
        if not self.is_configured():
            raise RuntimeError("SMTP is not configured (set GMAIL_ADDRESS and GMAIL_APP_PASSWORD).")
        recipients = parse_recipient_list(to_addresses)
        cc_list = parse_recipient_list(cc_addresses) if cc_addresses.strip() else []
        msg = build_mime_email(
            sender_email=self.username,
            recipients=recipients,
            subject=subject,
            body_text=body_text,
            cc=cc_list or None,
            attachments=attachments,
        )
        all_targets = recipients + cc_list
        await asyncio.to_thread(self._send_sync, msg, all_targets)
        return all_targets

    def _send_sync(self, msg: MimeEmailMessage, all_targets: List[str]) -> None:
        with smtplib.SMTP_SSL(self.host, self.port, timeout=25) as server:
            server.login(self.username, self.app_password)
            server.send_message(msg, from_addr=self.username, to_addrs=all_targets)
