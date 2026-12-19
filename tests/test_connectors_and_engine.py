"""Integration tests for MIME parsing, connector factory, and MonitorEngine poll cycles."""

import asyncio
from email.message import EmailMessage as StdEmail
from pathlib import Path
from typing import List

from src.classifier import EmailClassifier
from src.config import Settings
from src.connectors import GmailApiConnector, ImapConnector, StandbyConnector, create_connector
from src.connectors.base import EmailConnector, parse_rfc822_bytes
from src.models import EmailMessage
from src.monitor_engine import MonitorEngine, build_sample_alerts
from src.storage import MonitorStorage


class _FakeConnector(EmailConnector):
    backend_name = "Fake Test Connector"

    def __init__(self, batch: List[EmailMessage], fail: bool = False) -> None:
        self._batch = batch
        self._fail = fail

    def is_configured(self) -> bool:
        return True

    async def fetch_recent(self, lookback_days: int = 7, max_results: int = 50) -> List[EmailMessage]:
        if self._fail:
            raise RuntimeError("Simulated network outage")
        return list(self._batch)


def test_parse_rfc822_multipart_html_and_attachment():
    raw = StdEmail()
    raw["From"] = "IDP IELTS Van <ielts@idp.com>"
    raw["Subject"] = "Your IELTS Test Report Form (TRF) is ready"
    raw["Message-ID"] = "<trf-9988@idp.com>"
    raw["Date"] = "Sat, 19 Dec 2026 12:00:00 +0000"
    raw.add_alternative(
        "<html><body><p>Your <b>Test Report Form</b> is available.</p></body></html>",
        subtype="html",
    )
    raw.add_attachment(b"%PDF-1.4 mock", maintype="application", subtype="pdf", filename="trf.pdf")

    parsed = parse_rfc822_bytes(raw.as_bytes())
    assert parsed.sender_email == "ielts@idp.com"
    assert parsed.sender_name == "IDP IELTS Van"
    assert parsed.message_id == "<trf-9988@idp.com>"
    assert "Test Report Form" in parsed.body_text
    assert parsed.attachments == ("trf.pdf",)
    assert "rfc822msgid%3Atrf-9988%40idp.com" in parsed.gmail_url


def test_monitor_engine_polls_and_deduplicates(tmp_path: Path):
    store = MonitorStorage(tmp_path / "engine.db")
    clf = EmailClassifier()
    sent: List[str] = []

    async def capture_alert(txt: str) -> None:
        sent.append(txt)

    emails = [
        EmailMessage(
            message_id="<m1@uio.no>",
            sender_name="UiO Admissions",
            sender_email="admissions@uio.no",
            subject="Admission Offer — MSc Informatics",
            snippet="You have received an offer of admission.",
        ),
        EmailMessage(
            message_id="<m2@spam.com>",
            sender_name="Daily Deals",
            sender_email="deals@spam.com",
            subject="Flash sale 70% off",
            snippet="Buy shoes now.",
        ),
    ]

    engine = MonitorEngine(
        connector=_FakeConnector(emails),
        classifier=clf,
        storage=store,
        notify_fn=capture_alert,
    )

    s1 = asyncio.run(engine.poll_once())
    assert s1.fetched == 2
    assert s1.newly_seen == 2
    assert s1.alerts_sent == 1
    assert len(sent) == 1
    assert "NO Norway" in sent[0]

    # Second run must deduplicate cleanly
    s2 = asyncio.run(engine.poll_once())
    assert s2.newly_seen == 0
    assert s2.alerts_sent == 0
    assert len(sent) == 1


def test_monitor_engine_standby_and_error_handling(tmp_path: Path):
    store = MonitorStorage(tmp_path / "standby.db")
    sent: List[str] = []

    async def noop(txt: str) -> None:
        sent.append(txt)

    standby_engine = MonitorEngine(
        connector=StandbyConnector("test@gmail.com"),
        classifier=EmailClassifier(),
        storage=store,
        notify_fn=noop,
    )
    res_standby = asyncio.run(standby_engine.poll_once())
    assert "Standby" in res_standby.status_text

    failing_engine = MonitorEngine(
        connector=_FakeConnector([], fail=True),
        classifier=EmailClassifier(),
        storage=store,
        notify_fn=noop,
    )
    res_err = asyncio.run(failing_engine.poll_once())
    assert "Poll error" in res_err.status_text
    assert len(sent) == 0


def test_connector_factory_and_sample_alerts(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    monkeypatch.delenv("MAIL_BACKEND", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_OWNER_ID=1\nGMAIL_ADDRESS=me@gmail.com\n"
        f"GMAIL_CREDENTIALS_FILE={tmp_path / 'missing_creds.json'}\n"
        f"GMAIL_TOKEN_FILE={tmp_path / 'missing_tok.json'}\n",
        encoding="utf-8",
    )
    settings = Settings.from_env(env_file)
    assert isinstance(create_connector(settings), StandbyConnector)

    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    settings_imap = Settings.from_env(env_file)
    assert settings_imap.gmail_app_password == "abcdefghijklmnop"
    assert isinstance(create_connector(settings_imap), ImapConnector)

    tok_file = tmp_path / "tok.json"
    tok_file.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tok_file))
    settings_api = Settings.from_env(env_file)
    assert isinstance(create_connector(settings_api), GmailApiConnector)

    samples = build_sample_alerts()
    assert len(samples) == 2
    assert all(res.should_notify for _, res in samples)
