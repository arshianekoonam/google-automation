"""Telegram HTML message formatters for alerts, status cards, and history."""

from __future__ import annotations

import html
from typing import Any, Dict, Iterable, List

from .models import ClassificationResult, CustomRule, EmailMessage, Priority

_PRIORITY_BADGES = {
    Priority.CRITICAL: "🔴 <b>CRITICAL ALERT</b>",
    Priority.HIGH: "🟠 <b>HIGH PRIORITY</b>",
    Priority.NORMAL: "🟡 <b>ACADEMIC UPDATE</b>",
    Priority.IGNORE: "⚪ Ignored",
}


def _truncate(text: str, max_len: int) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def format_email_alert(email: EmailMessage, result: ClassificationResult) -> str:
    """Format a classified EmailMessage as a clean Telegram HTML card."""
    badge = _PRIORITY_BADGES.get(result.priority, result.priority.value)
    if email.sender_name:
        sender_display = f"{html.escape(email.sender_name)} ({html.escape(email.sender_email)})"
    else:
        sender_display = html.escape(email.sender_email)

    subject = html.escape(_truncate(email.subject or "(No Subject)", 200))
    preview_raw = email.snippet or email.body_text
    preview = html.escape(_truncate(preview_raw, 420)) if preview_raw else "<i>No text preview</i>"
    received_str = email.received_at.strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        f"{badge}  |  <b>{html.escape(result.country_tag)}</b>",
        f"🏷 <b>Category:</b> {html.escape(result.category)}  <i>(score: {result.score})</i>",
        "",
        f"📩 <b>Subject:</b> {subject}",
        f"👤 <b>From:</b> <code>{sender_display}</code>",
        f"🕒 <b>Time:</b> {html.escape(received_str)}",
    ]

    if result.action_hints:
        hints = ", ".join(html.escape(h) for h in result.action_hints)
        lines.append(f"⚡ <b>Signals:</b> {hints}")

    if email.attachments:
        att_list = ", ".join(html.escape(a) for a in email.attachments[:5])
        extra = f" (+{len(email.attachments) - 5} more)" if len(email.attachments) > 5 else ""
        lines.append(f"📎 <b>Attachments:</b> {att_list}{extra}")

    lines.extend(["", f"📝 <b>Preview:</b>\n<blockquote>{preview}</blockquote>"])

    if email.gmail_url:
        lines.append(f'\n🔗 <a href="{html.escape(email.gmail_url, quote=True)}">Open in Gmail</a>')

    return "\n".join(lines)


def format_status_message(
    mailbox: str,
    backend_name: str,
    backend_ready: bool,
    poll_interval: int,
    stats: Dict[str, Any],
    auto_polling_enabled: bool = True,
) -> str:
    """Render monitor status for /start and /status."""
    if not backend_ready:
        conn_badge = "⏳ <b>Standby (Needs Gmail Auth)</b>"
    elif not auto_polling_enabled:
        conn_badge = "⏸ <b>Connected — Monitoring Paused (Manual Mode)</b>"
    else:
        conn_badge = "✅ <b>Active &amp; Monitoring</b>"
    poll_line = f"Every {poll_interval}s" if auto_polling_enabled else "Paused (Manual / On-Demand only)"
    lines = [
        "🎓 <b>Google Automation — Academic Mail Monitor</b>",
        "",
        f"📬 <b>Mailbox:</b> <code>{html.escape(mailbox or 'Not set')}</code>",
        f"🔌 <b>Backend:</b> <code>{html.escape(backend_name)}</code>",
        f"📡 <b>State:</b> {conn_badge}",
        f"⏱ <b>Poll Interval:</b> {poll_line}",
        "",
        f"📊 <b>Processed Emails:</b> {stats.get('total_seen', 0)}",
        f"🔔 <b>Alerts Sent:</b> {stats.get('total_notified', 0)}",
        f"🧩 <b>Custom Rules:</b> {stats.get('total_rules', 0)}",
        f"🕒 <b>Last Poll:</b> <code>{html.escape(str(stats.get('last_poll_at', 'Never')))}</code>",
        f"💬 <b>Last Result:</b> {html.escape(str(stats.get('last_poll_status', 'Idle')))}",
    ]
    if not backend_ready:
        lines.extend(
            [
                "",
                "🔧 <b>To activate live Gmail monitoring:</b>",
                "1. Generate a 16-char Google App Password at <code>myaccount.google.com/apppasswords</code>",
                "2. Paste it into <code>GMAIL_APP_PASSWORD</code> in <code>.env</code> and restart, <i>or</i> run <code>--auth-gmail</code> with OAuth <code>credentials.json</code>.",
                "",
                "💡 Try /test_alert right now to preview alert formatting!",
            ]
        )
    return "\n".join(lines)


def format_recent_alerts(alerts: List[Dict[str, Any]]) -> str:
    """Format /recent output list."""
    if not alerts:
        return "📭 No academic/immigration alerts recorded yet.\nUse /test_alert to preview how alerts look."
    lines = ["📬 <b>Recent Academic &amp; Immigration Alerts</b>", ""]
    for idx, row in enumerate(alerts, start=1):
        subj = html.escape(_truncate(row.get("subject", "(No subject)"), 90))
        sender = html.escape(row.get("sender_email", ""))
        prio = html.escape(row.get("priority", ""))
        country = html.escape(row.get("country_tag", ""))
        lines.append(f"{idx}. <b>[{prio}]</b> ({country}) {subj}\n    <code>{sender}</code>")
    return "\n".join(lines)


def format_rules_list(custom_rules: Iterable[CustomRule], watched_count: int) -> str:
    """Format /rules response showing built-in rule count and custom SQLite rules."""
    rules = list(custom_rules)
    lines = [
        "🧩 <b>Monitored Rules Overview</b>",
        f"• Built-in domains (Migri, UDI, Universitaly, Nordic/Italian unis, IELTS, ETS): <b>{watched_count}</b>",
        f"• Custom user rules: <b>{len(rules)}</b>",
    ]
    if rules:
        lines.append("")
        for r in rules:
            lines.append(f"  <code>#{r.id}</code> [{html.escape(r.rule_type)}] <code>{html.escape(r.pattern)}</code>")
    lines.extend(
        [
            "",
            "➕ Add rule: <code>/add_rule domain kth.se</code> or <code>/add_rule keyword supervisor</code> or <code>/add_rule ignore webinar</code>",
            "➖ Remove rule: <code>/del_rule 1</code>",
        ]
    )
    return "\n".join(lines)
