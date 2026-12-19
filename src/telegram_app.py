"""Interactive Telegram Bot interface powered by aiogram 3."""

from __future__ import annotations

import html
import logging
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import Message

from .config import WATCHED_DOMAINS, Settings
from .formatter import (
    format_email_alert,
    format_recent_alerts,
    format_rules_list,
    format_status_message,
)
from .monitor_engine import MonitorEngine, build_sample_alerts

logger = logging.getLogger("google_automation.telegram")


def _is_owner(message: Message, owner_id: int) -> bool:
    """Restrict interactive access strictly to the configured owner Telegram ID."""
    return bool(message.from_user and owner_id and message.from_user.id == owner_id)


def build_router(settings: Settings, engine: MonitorEngine) -> Router:
    """Construct all Telegram command handlers bound to the running MonitorEngine."""
    router = Router()

    async def reject_unauthorized(message: Message) -> bool:
        if _is_owner(message, settings.telegram_owner_id):
            return False
        uid = message.from_user.id if message.from_user else "unknown"
        logger.warning("Unauthorized access attempt from Telegram user_id=%s", uid)
        await message.answer("🔒 This is a private personal mail monitor bot.")
        return True

    @router.message(Command("start"))
    async def cmd_start(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        stats = engine.storage.get_stats()
        await message.answer(
            format_status_message(
                mailbox=settings.gmail_address,
                backend_name=engine.connector.backend_name,
                backend_ready=engine.connector.is_configured(),
                poll_interval=settings.poll_interval_seconds,
                stats=stats,
            ),
            disable_web_page_preview=True,
        )

    @router.message(Command("status"))
    async def cmd_status(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        stats = engine.storage.get_stats()
        await message.answer(
            format_status_message(
                mailbox=settings.gmail_address,
                backend_name=engine.connector.backend_name,
                backend_ready=engine.connector.is_configured(),
                poll_interval=settings.poll_interval_seconds,
                stats=stats,
            ),
            disable_web_page_preview=True,
        )

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await message.answer(
            "📘 <b>Available Commands</b>\n\n"
            "/status — Mailbox, backend, and counters\n"
            "/check — Check inbox immediately right now\n"
            "/recent — View last 10 tracked academic/visa alerts\n"
            "/rules — View watched domains & custom filters\n"
            "/add_rule <code>domain|keyword|ignore &lt;pattern&gt;</code> — Add rule\n"
            "/del_rule <code>&lt;id or pattern&gt;</code> — Delete rule\n"
            "/test_alert — Send sample Migri &amp; University alerts",
        )

    @router.message(Command("check"))
    async def cmd_check(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        if not engine.connector.is_configured():
            await message.answer(
                "⏳ <b>Gmail connection is not configured yet.</b>\n\n"
                f"Target mailbox: <code>{html.escape(settings.gmail_address)}</code>\n"
                "Add <code>GMAIL_APP_PASSWORD</code> (or <code>credentials.json</code> + <code>--auth-gmail</code>) "
                "in <code>.env</code> and restart the service to start live checking."
            )
            return
        wait_msg = await message.answer("🔍 Checking Gmail inbox now...")
        summary = await engine.poll_once()
        await wait_msg.edit_text(
            f"✅ <b>Check Complete</b>\n<code>{html.escape(summary.status_text)}</code>"
        )

    @router.message(Command("recent"))
    async def cmd_recent(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        alerts = engine.storage.get_recent_alerts(limit=10)
        await message.answer(format_recent_alerts(alerts), disable_web_page_preview=True)

    @router.message(Command("rules"))
    async def cmd_rules(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        rules = engine.storage.list_rules()
        await message.answer(format_rules_list(rules, watched_count=len(WATCHED_DOMAINS)))

    @router.message(Command("add_rule"))
    async def cmd_add_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        text = (message.text or "").strip()
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            await message.answer(
                "Usage:\n"
                "<code>/add_rule domain aalto.fi</code>\n"
                "<code>/add_rule keyword thesis supervisor</code>\n"
                "<code>/add_rule ignore newsletter</code>"
            )
            return
        rule_type, pattern = parts[1].lower(), parts[2].strip()
        try:
            inserted = engine.storage.add_rule(rule_type, pattern)
        except ValueError:
            await message.answer("⚠️ Invalid rule type. Use <code>domain</code>, <code>keyword</code>, or <code>ignore</code>.")
            return
        if inserted:
            await message.answer(f"✅ Added rule: [{html.escape(rule_type)}] <code>{html.escape(pattern.lower())}</code>")
        else:
            await message.answer("ℹ️ That rule already exists.")

    @router.message(Command("del_rule"))
    async def cmd_del_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        text = (message.text or "").strip()
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("Usage: <code>/del_rule 1</code> or <code>/del_rule kth.se</code>")
            return
        deleted = engine.storage.remove_rule(parts[1])
        await message.answer(f"🗑 Removed {deleted} matching rule(s).")

    @router.message(Command("test_alert"))
    async def cmd_test_alert(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await message.answer("🧪 Sending sample academic & immigration alert previews:")
        for sample_email, sample_result in build_sample_alerts():
            await message.answer(
                format_email_alert(sample_email, sample_result),
                disable_web_page_preview=True,
            )

    @router.message(F.text)
    async def fallback_text(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await message.answer("Send /help to see available commands.")

    return router


async def create_bot_and_dispatcher(
    bot_token: str,
    settings: Settings,
    engine: MonitorEngine,
) -> tuple[Bot, Dispatcher]:
    """Create aiogram Bot & Dispatcher ready for polling."""
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    bot = Bot(
        token=bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(build_router(settings, engine))
    return bot, dp
