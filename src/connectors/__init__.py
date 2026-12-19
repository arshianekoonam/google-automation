"""Email connector factory and shared exports."""

from __future__ import annotations

from ..config import Settings
from .base import EmailConnector, StandbyConnector
from .gmail_api_connector import GmailApiConnector
from .imap_connector import ImapConnector
from .imap_manager import CleanupPlan, EmailHeaderItem, ImapMailboxManager, MailboxSummary
from .smtp_sender import SmtpSender


def create_connector(settings: Settings) -> EmailConnector:
    """Select the configured or best available email connector backend."""
    choice = settings.mail_backend

    if choice == "gmail_api":
        return GmailApiConnector(
            mailbox=settings.gmail_address,
            credentials_file=settings.gmail_credentials_file,
            token_file=settings.gmail_token_file,
        )

    if choice == "imap":
        return ImapConnector(
            host=settings.imap_host,
            port=settings.imap_port,
            mailbox_folder=settings.imap_mailbox,
            username=settings.gmail_address,
            app_password=settings.gmail_app_password,
        )

    # 'auto': prefer Gmail API if OAuth credentials/token are configured, else IMAP if App Password set
    if settings.gmail_token_file.is_file() or settings.gmail_credentials_file.is_file():
        return GmailApiConnector(
            mailbox=settings.gmail_address,
            credentials_file=settings.gmail_credentials_file,
            token_file=settings.gmail_token_file,
        )

    if settings.gmail_address and settings.gmail_app_password:
        return ImapConnector(
            host=settings.imap_host,
            port=settings.imap_port,
            mailbox_folder=settings.imap_mailbox,
            username=settings.gmail_address,
            app_password=settings.gmail_app_password,
        )

    return StandbyConnector(mailbox=settings.gmail_address)


__all__ = [
    "EmailConnector",
    "StandbyConnector",
    "ImapConnector",
    "GmailApiConnector",
    "ImapMailboxManager",
    "MailboxSummary",
    "EmailHeaderItem",
    "CleanupPlan",
    "SmtpSender",
    "create_connector",
]
