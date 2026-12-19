"""Unit tests for Telegram HTML message formatting and safe escaping."""

from src.formatter import format_email_alert, format_recent_alerts, format_status_message
from src.models import ClassificationResult, EmailMessage, Priority


def test_format_email_alert_escapes_html_and_truncates():
    msg = EmailMessage(
        message_id="<x@migri.fi>",
        sender_name="Migri <Official>",
        sender_email="noreply@migri.fi",
        subject="Action <Required> & Urgent " + ("x" * 250),
        snippet="Hello & welcome to <Enter Finland> portal.",
        gmail_url="https://mail.google.com/mail/u/0/#inbox/123",
        attachments=("decision.pdf", "guide.pdf"),
    )
    res = ClassificationResult(
        priority=Priority.CRITICAL,
        score=115,
        category="Immigration / Visa",
        country_tag="FI Finland",
        action_hints=("Residence Permit",),
        should_notify=True,
    )
    rendered = format_email_alert(msg, res)

    assert "CRITICAL ALERT" in rendered
    assert "FI Finland" in rendered
    assert "&lt;Official&gt;" in rendered
    assert "&lt;Required&gt; &amp; Urgent" in rendered
    assert "decision.pdf, guide.pdf" in rendered
    assert "Open in Gmail" in rendered


def test_format_status_standby_shows_instructions():
    txt = format_status_message(
        mailbox="user@gmail.com",
        backend_name="Standby (No Credentials)",
        backend_ready=False,
        poll_interval=120,
        stats={"total_seen": 0, "total_notified": 0, "total_rules": 1},
    )
    assert "Standby" in txt
    assert "GMAIL_APP_PASSWORD" in txt


def test_format_status_paused_monitoring():
    txt = format_status_message(
        mailbox="user@gmail.com",
        backend_name="Gmail IMAP (App Password)",
        backend_ready=True,
        poll_interval=120,
        stats={"total_seen": 5, "total_notified": 0, "total_rules": 0},
        auto_polling_enabled=False,
    )
    assert "Monitoring Paused" in txt
    assert "Manual" in txt


def test_format_recent_alerts_empty():
    txt = format_recent_alerts([])
    assert "No academic/immigration alerts" in txt
