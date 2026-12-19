"""Poll orchestration connecting Gmail backends, classifier, storage, and Telegram notifications."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable, List

from .classifier import EmailClassifier
from .connectors.base import EmailConnector
from .formatter import format_email_alert
from .models import ClassificationResult, EmailMessage, Priority
from .storage import MonitorStorage

logger = logging.getLogger("google_automation.engine")


@dataclass(frozen=True)
class PollSummary:
    """Statistics produced by a single poll cycle."""

    fetched: int
    newly_seen: int
    alerts_sent: int
    status_text: str


NotifyFn = Callable[[str], Awaitable[None]]


class MonitorEngine:
    """Thread/async-safe poll orchestrator with concurrency guard."""

    def __init__(
        self,
        connector: EmailConnector,
        classifier: EmailClassifier,
        storage: MonitorStorage,
        notify_fn: NotifyFn,
        lookback_days: int = 7,
    ) -> None:
        self.connector = connector
        self.classifier = classifier
        self.storage = storage
        self.notify_fn = notify_fn
        self.lookback_days = lookback_days
        self._poll_lock = asyncio.Lock()

    async def poll_once(self) -> PollSummary:
        """Fetch recent emails, deduplicate, classify, persist, and push alerts."""
        async with self._poll_lock:
            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            if not self.connector.is_configured():
                status = self.connector.backend_name
                self.storage.set_meta("last_poll_at", now_str)
                self.storage.set_meta("last_poll_status", status)
                return PollSummary(fetched=0, newly_seen=0, alerts_sent=0, status_text=status)

            try:
                emails = await self.connector.fetch_recent(lookback_days=self.lookback_days)
            except Exception as exc:
                err_msg = f"Poll error: {type(exc).__name__}: {exc}"
                logger.exception("Failed fetching emails: %s", exc)
                self.storage.set_meta("last_poll_at", now_str)
                self.storage.set_meta("last_poll_status", err_msg[:180])
                return PollSummary(fetched=0, newly_seen=0, alerts_sent=0, status_text=err_msg)

            rules = self.storage.list_rules()
            newly_seen = 0
            alerts_sent = 0

            for email in emails:
                if self.storage.is_seen(email.message_id):
                    continue
                newly_seen += 1
                result = self.classifier.classify(email, custom_rules=rules)
                if result.should_notify:
                    text = format_email_alert(email, result)
                    await self.notify_fn(text)
                    alerts_sent += 1
                self.storage.save_processed_email(email, result)

            status = f"OK (fetched={len(emails)}, new={newly_seen}, alerted={alerts_sent})"
            self.storage.set_meta("last_poll_at", now_str)
            self.storage.set_meta("last_poll_status", status)
            logger.info(status)
            return PollSummary(
                fetched=len(emails),
                newly_seen=newly_seen,
                alerts_sent=alerts_sent,
                status_text=status,
            )


def build_sample_alerts() -> List[tuple[EmailMessage, ClassificationResult]]:
    """Build realistic academic & immigration sample emails for /test_alert preview."""
    now = datetime.now(timezone.utc)
    samples = [
        EmailMessage(
            message_id="<sample-migri-001@migri.fi>",
            sender_name="Finnish Immigration Service",
            sender_email="noreply@migri.fi",
            subject="Additional information requested — Student Residence Permit (Enter Finland)",
            snippet="A request for further information has been added to your Enter Finland account. Please upload the requested document before the deadline.",
            received_at=now,
            gmail_url="https://enterfinland.fi",
            attachments=("request_for_further_info.pdf",),
        ),
        EmailMessage(
            message_id="<sample-polimi-002@polimi.it>",
            sender_name="Politecnico di Milano Admissions",
            sender_email="admissions@polimi.it",
            subject="MSc Computer Science and Engineering — Admission Offer & Pre-enrollment",
            snippet="Congratulations! Your application status has changed to Admitted (Green). Please review your conditional offer letter and Universitaly instructions.",
            received_at=now,
            gmail_url="https://www.polimi.it",
            attachments=("admission_letter.pdf",),
        ),
    ]
    clf = EmailClassifier(min_notify_priority=Priority.NORMAL)
    return [(msg, clf.classify(msg)) for msg in samples]
