"""Interactive Telegram Bot interface powered by aiogram 3 with collapsible drawer keyboard."""

from __future__ import annotations

import html
import logging
from typing import Dict

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup

from .config import WATCHED_DOMAINS, Settings
from .formatter import (
    format_email_alert,
    format_recent_alerts,
    format_rules_list,
    format_status_message,
)
from .monitor_engine import MonitorEngine, build_sample_alerts

logger = logging.getLogger("google_automation.telegram")

BTN_CHECK = "🔍 Check Inbox"
BTN_STATUS = "📡 Status"
BTN_RECENT = "📬 Recent Alerts"
BTN_TEST = "🧪 Test Alert"
BTN_ADD_RULE = "➕ Add Rule"
BTN_DEL_RULE = "➖ Remove Rule"
BTN_RULES = "🧩 Rules List"
BTN_HELP = "📘 Help"
BTN_CANCEL = "❌ Cancel"


def persistent_reply_kb() -> ReplyKeyboardMarkup:
    """Collapsible bottom keyboard drawer (replaces native hamburger menu)."""
    kb = [
        [KeyboardButton(text=BTN_CHECK), KeyboardButton(text=BTN_STATUS)],
        [KeyboardButton(text=BTN_RECENT), KeyboardButton(text=BTN_TEST)],
        [KeyboardButton(text=BTN_ADD_RULE), KeyboardButton(text=BTN_DEL_RULE)],
        [KeyboardButton(text=BTN_RULES), KeyboardButton(text=BTN_HELP)],
    ]
    return ReplyKeyboardMarkup(
        keyboard=kb,
        resize_keyboard=True,
        is_persistent=False,
        input_field_placeholder="Quick academic mail menu...",
    )


def cancel_reply_kb() -> ReplyKeyboardMarkup:
    """Single-button cancel keyboard during interactive rule input."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        is_persistent=False,
    )


def _is_owner(message: Message, owner_id: int) -> bool:
    """Restrict interactive access strictly to the configured owner Telegram ID."""
    return bool(message.from_user and owner_id and message.from_user.id == owner_id)


def build_router(settings: Settings, engine: MonitorEngine) -> Router:
    """Construct all Telegram command & keyboard handlers bound to MonitorEngine."""
    router = Router()
    pending_state: Dict[int, str] = {}

    async def reject_unauthorized(message: Message) -> bool:
        if _is_owner(message, settings.telegram_owner_id):
            return False
        uid = message.from_user.id if message.from_user else "unknown"
        logger.warning("Unauthorized access attempt from Telegram user_id=%s", uid)
        await message.answer("🔒 This is a private personal mail monitor bot.")
        return True

    async def send_status_card(message: Message) -> None:
        stats = engine.storage.get_stats()
        await message.answer(
            format_status_message(
                mailbox=settings.gmail_address,
                backend_name=engine.connector.backend_name,
                backend_ready=engine.connector.is_configured(),
                poll_interval=settings.poll_interval_seconds,
                stats=stats,
            ),
            reply_markup=persistent_reply_kb(),
            disable_web_page_preview=True,
        )

    async def run_manual_check(message: Message) -> None:
        if not engine.connector.is_configured():
            await message.answer(
                "⏳ <b>Gmail connection is not configured yet.</b>\n\n"
                f"Target mailbox: <code>{html.escape(settings.gmail_address)}</code>\n"
                "Add <code>GMAIL_APP_PASSWORD</code> (or <code>credentials.json</code>) in <code>.env</code>.",
                reply_markup=persistent_reply_kb(),
            )
            return
        wait_msg = await message.answer("🔍 Checking Gmail inbox now...")
        summary = await engine.poll_once()
        await wait_msg.edit_text(
            f"✅ <b>Check Complete</b>\n<code>{html.escape(summary.status_text)}</code>"
        )

    async def send_recent(message: Message) -> None:
        alerts = engine.storage.get_recent_alerts(limit=10)
        await message.answer(
            format_recent_alerts(alerts),
            reply_markup=persistent_reply_kb(),
            disable_web_page_preview=True,
        )

    async def send_rules(message: Message) -> None:
        rules = engine.storage.list_rules()
        await message.answer(
            format_rules_list(rules, watched_count=len(WATCHED_DOMAINS)),
            reply_markup=persistent_reply_kb(),
        )

    async def send_help(message: Message) -> None:
        await message.answer(
            "📘 <b>Academic Mail Alert Controls</b>\n\n"
            "Use the collapsible keyboard below (or slash commands):\n"
            "• <b>Check Inbox</b> — Poll Gmail right now (/check)\n"
            "• <b>Status</b> — Mailbox &amp; counter overview (/status)\n"
            "• <b>Recent Alerts</b> — Last 10 academic/visa emails (/recent)\n"
            "• <b>Rules List / Add / Remove</b> — Manage custom domains &amp; keywords\n"
            "• <b>Test Alert</b> — Send sample Migri &amp; university previews (/test_alert)",
            reply_markup=persistent_reply_kb(),
        )

    async def send_test_alerts(message: Message) -> None:
        await message.answer(
            "🧪 Sending sample academic &amp; immigration alert previews:",
            reply_markup=persistent_reply_kb(),
        )
        for sample_email, sample_result in build_sample_alerts():
            await message.answer(
                format_email_alert(sample_email, sample_result),
                disable_web_page_preview=True,
            )

    @router.message(Command("start", "status"))
    async def cmd_status(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        pending_state.pop(message.from_user.id, None)  # type: ignore[union-attr]
        await send_status_card(message)

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_help(message)

    @router.message(Command("check"))
    async def cmd_check(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await run_manual_check(message)

    @router.message(Command("recent"))
    async def cmd_recent(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_recent(message)

    @router.message(Command("rules"))
    async def cmd_rules(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_rules(message)

    @router.message(Command("test_alert"))
    async def cmd_test_alert(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_test_alerts(message)

    @router.message(Command("add_rule"))
    async def cmd_add_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        parts = (message.text or "").strip().split(maxsplit=2)
        if len(parts) < 3:
            await message.answer(
                "Usage:\n"
                "<code>/add_rule domain aalto.fi</code>\n"
                "<code>/add_rule keyword thesis supervisor</code>\n"
                "<code>/add_rule ignore newsletter</code>",
                reply_markup=persistent_reply_kb(),
            )
            return
        await _save_rule(message, engine, parts[1].lower(), parts[2].strip())

    @router.message(Command("del_rule"))
    async def cmd_del_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        parts = (message.text or "").strip().split(maxsplit=1)
        if len(parts) < 2:
            await message.answer(
                "Usage: <code>/del_rule 1</code> or <code>/del_rule kth.se</code>",
                reply_markup=persistent_reply_kb(),
            )
            return
        deleted = engine.storage.remove_rule(parts[1])
        await message.answer(
            f"🗑 Removed {deleted} matching rule(s).",
            reply_markup=persistent_reply_kb(),
        )

    @router.message(F.text == BTN_CANCEL)
    async def btn_cancel(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        pending_state.pop(message.from_user.id, None)  # type: ignore[union-attr]
        await message.answer("❎ Cancelled.", reply_markup=persistent_reply_kb())

    @router.message(F.text == BTN_CHECK)
    async def btn_check(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await run_manual_check(message)

    @router.message(F.text == BTN_STATUS)
    async def btn_status(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_status_card(message)

    @router.message(F.text == BTN_RECENT)
    async def btn_recent(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_recent(message)

    @router.message(F.text == BTN_TEST)
    async def btn_test(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_test_alerts(message)

    @router.message(F.text == BTN_RULES)
    async def btn_rules(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_rules(message)

    @router.message(F.text == BTN_HELP)
    async def btn_help(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await send_help(message)

    @router.message(F.text == BTN_ADD_RULE)
    async def btn_add_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        pending_state[message.from_user.id] = "add_rule"  # type: ignore[union-attr]
        await message.answer(
            "➕ Send the rule you want to add:\n"
            "• Domain (shortcut): <code>kth.se</code> or <code>domain kth.se</code>\n"
            "• Keyword: <code>keyword thesis supervisor</code>\n"
            "• Ignore: <code>ignore webinar</code>",
            reply_markup=cancel_reply_kb(),
        )

    @router.message(F.text == BTN_DEL_RULE)
    async def btn_del_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        rules = engine.storage.list_rules()
        if not rules:
            await message.answer("ℹ️ No custom rules to delete yet.", reply_markup=persistent_reply_kb())
            return
        pending_state[message.from_user.id] = "del_rule"  # type: ignore[union-attr]
        listing = "\n".join(
            f"• <code>{r.id}</code>: [{html.escape(r.rule_type)}] <code>{html.escape(r.pattern)}</code>"
            for r in rules
        )
        await message.answer(
            f"➖ Send the rule ID number or pattern to delete:\n\n{listing}",
            reply_markup=cancel_reply_kb(),
        )

    @router.message(F.text)
    async def handle_text(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        uid = message.from_user.id  # type: ignore[union-attr]
        raw_text = (message.text or "").strip()
        mode = pending_state.pop(uid, None)

        if mode == "add_rule":
            tokens = raw_text.split(maxsplit=1)
            if len(tokens) == 2 and tokens[0].lower() in {"domain", "keyword", "ignore"}:
                rule_type, pattern = tokens[0].lower(), tokens[1].strip()
            else:
                rule_type, pattern = ("domain" if "." in raw_text or "@" in raw_text else "keyword"), raw_text
            await _save_rule(message, engine, rule_type, pattern)
            return

        if mode == "del_rule":
            deleted = engine.storage.remove_rule(raw_text)
            await message.answer(
                f"🗑 Removed {deleted} matching rule(s).",
                reply_markup=persistent_reply_kb(),
            )
            return

        await message.answer("Use the menu below or press 📘 Help.", reply_markup=persistent_reply_kb())

    return router


async def _save_rule(message: Message, engine: MonitorEngine, rule_type: str, pattern: str) -> None:
    try:
        inserted = engine.storage.add_rule(rule_type, pattern)
    except ValueError:
        await message.answer(
            "⚠️ Invalid rule type. Use <code>domain</code>, <code>keyword</code>, or <code>ignore</code>.",
            reply_markup=persistent_reply_kb(),
        )
        return
    if inserted:
        await message.answer(
            f"✅ Added rule: [{html.escape(rule_type)}] <code>{html.escape(pattern.lower())}</code>",
            reply_markup=persistent_reply_kb(),
        )
    else:
        await message.answer("ℹ️ That rule already exists.", reply_markup=persistent_reply_kb())
