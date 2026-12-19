"""Unit tests for mailbox manager protection logic, IMAP LIST parsing, SMTP builder, and drawer UI."""

from email.message import EmailMessage as StdEmail
from pathlib import Path

import pytest

from src.classifier import EmailClassifier
from src.connectors.imap_manager import (
    _parse_list_folder,
    is_promotional_candidate,
    is_protected_academic,
    parse_header_bytes,
)
from src.connectors.smtp_sender import build_mime_email, parse_recipient_list
from src.models import CustomRule
from src.telegram_app import BTN_CLEAN, BTN_SEND, cancel_reply_kb, persistent_reply_kb


def test_parse_recipient_list_and_mime_builder(tmp_path: Path):
    assert parse_recipient_list("a@example.com, b@uni.edu") == ["a@example.com", "b@uni.edu"]
    with pytest.raises(ValueError):
        parse_recipient_list("not-an-email")

    att = tmp_path / "cv.pdf"
    att.write_bytes(b"%PDF-1.4")
    mime = build_mime_email(
        sender_email="me@gmail.com",
        recipients=["prof@ntnu.no"],
        subject="Prospective MSc Inquiry",
        body_text="سلام و وقت بخیر",
        attachments=[att],
    )
    assert mime["From"] == "me@gmail.com"
    assert mime["To"] == "prof@ntnu.no"
    assert any(part.get_filename() == "cv.pdf" for part in mime.walk())

    with pytest.raises(FileNotFoundError):
        build_mime_email("me@gmail.com", ["x@y.com"], "s", "b", attachments=[tmp_path / "missing.pdf"])


def test_academic_shield_protects_universities_even_with_unsubscribe():
    clf = EmailClassifier()

    raw_uni = StdEmail()
    raw_uni["From"] = "Politecnico di Milano <admissions@polimi.it>"
    raw_uni["Subject"] = "Application Newsletter & Deadline Reminder"
    raw_uni["List-Unsubscribe"] = "<mailto:unsub@polimi.it>"
    uni_hdr = parse_header_bytes("10", "INBOX", raw_uni.as_bytes())

    raw_custom = StdEmail()
    raw_custom["From"] = "Professor Smith <smith@tuwien.ac.at>"
    raw_custom["Subject"] = "Thesis meeting next Tuesday"
    custom_hdr = parse_header_bytes("11", "[Gmail]/Spam", raw_custom.as_bytes())

    raw_promo = StdEmail()
    raw_promo["From"] = "Shop Deals <marketing@randomstore.com>"
    raw_promo["Subject"] = "Black Friday 70% off sale!"
    raw_promo["List-Unsubscribe"] = "<https://randomstore.com/unsub>"
    promo_hdr = parse_header_bytes("12", "INBOX", raw_promo.as_bytes())

    assert is_protected_academic(uni_hdr, clf) is True
    assert is_protected_academic(custom_hdr, clf) is True
    assert is_protected_academic(custom_hdr, clf, [CustomRule(1, "domain", "tuwien.ac.at")]) is True
    assert is_protected_academic(promo_hdr, clf) is False
    assert is_promotional_candidate(promo_hdr) is True

    raw_sec = StdEmail()
    raw_sec["From"] = "Google <noreply-accounts@google.com>"
    raw_sec["Subject"] = "Security alert: You shared some Google Account data"
    sec_hdr = parse_header_bytes("13", "INBOX", raw_sec.as_bytes())
    assert is_promotional_candidate(sec_hdr) is False


def test_parse_imap_list_folder_handles_gmail_flags():
    flags, folder = _parse_list_folder(b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Bin"')
    assert "\\Trash" in flags
    assert folder == "[Gmail]/Bin"

    flags2, folder2 = _parse_list_folder(b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"')
    assert "\\Junk" in flags2
    assert folder2 == "[Gmail]/Spam"


def test_collapsible_reply_keyboard_layout():
    kb = persistent_reply_kb()
    cancel_kb = cancel_reply_kb()
    assert kb.is_persistent is False
    assert kb.resize_keyboard is True
    flat_labels = [btn.text for row in kb.keyboard for btn in row]
    assert BTN_CLEAN in flat_labels
    assert BTN_SEND in flat_labels
    assert cancel_kb.resize_keyboard is True
