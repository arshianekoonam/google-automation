"""Unit tests for SQLite persistence and custom rules management."""

from pathlib import Path

import pytest

from src.models import ClassificationResult, EmailMessage, Priority
from src.storage import MonitorStorage


def test_dedup_and_recent_alerts(tmp_path: Path):
    store = MonitorStorage(tmp_path / "test.db")
    email = EmailMessage(
        message_id="<abc-1@ntnu.no>",
        sender_name="NTNU Admissions",
        sender_email="admissions@ntnu.no",
        subject="Admission Decision Ready",
        snippet="Please check Soknadsweb.",
        gmail_url="https://mail.google.com/mail/u/0/#inbox/abc",
    )
    res = ClassificationResult(
        priority=Priority.CRITICAL,
        score=105,
        category="University Admission",
        country_tag="NO Norway",
        should_notify=True,
    )

    assert store.is_seen(email.message_id) is False
    store.save_processed_email(email, res)
    assert store.is_seen(email.message_id) is True

    recent = store.get_recent_alerts(limit=5)
    assert len(recent) == 1
    assert recent[0]["subject"] == "Admission Decision Ready"
    assert store.get_stats()["total_notified"] == 1


def test_rules_crud_and_validation(tmp_path: Path):
    store = MonitorStorage(tmp_path / "rules.db")
    assert store.add_rule("domain", "Aalto.FI") is True
    assert store.add_rule("domain", "aalto.fi") is False  # duplicate ignored
    assert store.add_rule("keyword", "fellowship") is True

    rules = store.list_rules()
    assert len(rules) == 2
    assert rules[0].pattern == "aalto.fi"

    assert store.remove_rule(str(rules[0].id)) == 1
    assert store.remove_rule("fellowship") == 1
    assert store.list_rules() == []

    with pytest.raises(ValueError):
        store.add_rule("invalid_type", "x")
