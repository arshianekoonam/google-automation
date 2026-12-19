"""Interactive Telegram Bot interface powered by aiogram 3 with collapsible drawer keyboard."""

from __future__ import annotations

import html
import logging
import secrets
from dataclasses import dataclass
from typing import Dict, Tuple

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from .config import WATCHED_DOMAINS, Settings
from .connectors import ImapMailboxManager, SmtpSender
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
BTN_CLEAN = "🧹 Clean Inbox"
BTN_SEND = "✉️ Send Email"
BTN_ADD_RULE = "➕ Add Rule"
BTN_DEL_RULE = "➖ Remove Rule"
BTN_RULES = "🧩 Rules List"
BTN_HELP = "📘 Help"
BTN_CANCEL = "❌ Cancel"


@dataclass
class PendingCleanup:
    mode: str
    source_folder: str
    uids: Tuple[str, ...]
    protected_uids: Tuple[str, ...]


@dataclass
class ComposeDraft:
    step: str  # "to" | "subject" | "body" | "confirm"
    to_addr: str = ""
    subject: str = ""
    body_text: str = ""


def persistent_reply_kb() -> ReplyKeyboardMarkup:
    """Collapsible bottom keyboard drawer (replaces native hamburger menu)."""
    kb = [
        [KeyboardButton(text=BTN_CHECK), KeyboardButton(text=BTN_STATUS)],
        [KeyboardButton(text=BTN_RECENT), KeyboardButton(text=BTN_TEST)],
        [KeyboardButton(text=BTN_CLEAN), KeyboardButton(text=BTN_SEND)],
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
    """Single-button cancel keyboard during interactive rule/compose input."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        is_persistent=False,
    )


def _cleanup_menu_inline_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Preview Promos Cleanup (7d+)", callback_data="clean_prev:promos")],
            [InlineKeyboardButton(text="🚫 Preview Spam Folder Wipe", callback_data="clean_prev:spam")],
            [InlineKeyboardButton(text="📊 Live Mailbox Folder Stats", callback_data="clean_stats")],
        ]
    )


def _is_owner(user_id: int | None, owner_id: int) -> bool:
    """Restrict interactive access strictly to the configured owner Telegram ID."""
    return bool(user_id and owner_id and user_id == owner_id)


def build_router(
    settings: Settings,
    engine: MonitorEngine,
    mailbox_manager: ImapMailboxManager | None = None,
    smtp_sender: SmtpSender | None = None,
) -> Router:
    """Construct all Telegram command, keyboard, and callback handlers."""
    router = Router()
    pending_rule_state: Dict[int, str] = {}
    pending_compose: Dict[int, ComposeDraft] = {}
    pending_cleanups: Dict[str, PendingCleanup] = {}

    manager = mailbox_manager or ImapMailboxManager(
        host=settings.imap_host,
        port=settings.imap_port,
        username=settings.gmail_address,
        app_password=settings.gmail_app_password,
        inbox_folder=settings.imap_mailbox,
    )
    sender = smtp_sender or SmtpSender(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.gmail_address,
        app_password=settings.gmail_app_password,
    )

    async def reject_unauthorized(message: Message) -> bool:
        uid = message.from_user.id if message.from_user else None
        if _is_owner(uid, settings.telegram_owner_id):
            return False
        logger.warning("Unauthorized access attempt from Telegram user_id=%s", uid)
        await message.answer("🔒 This is a private personal mail monitor bot.")
        return True

    def clear_user_flows(uid: int) -> None:
        pending_rule_state.pop(uid, None)
        pending_compose.pop(uid, None)

    async def send_status_card(message: Message) -> None:
        stats = engine.storage.get_stats()
        await message.answer(
            format_status_message(
                mailbox=settings.gmail_address,
                backend_name=engine.connector.backend_name,
                backend_ready=engine.connector.is_configured(),
                poll_interval=settings.poll_interval_seconds,
                stats=stats,
                auto_polling_enabled=settings.auto_polling_enabled,
            ),
            reply_markup=persistent_reply_kb(),
            disable_web_page_preview=True,
        )

    async def run_manual_check(message: Message) -> None:
        if not engine.connector.is_configured():
            await message.answer(
                "⏳ <b>Gmail connection is not configured yet.</b>\n\n"
                f"Target mailbox: <code>{html.escape(settings.gmail_address)}</code>\n"
                "Add <code>GMAIL_APP_PASSWORD</code> in <code>.env</code>.",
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
            "• <b>Check Inbox</b> — Poll Gmail immediately (/check)\n"
            "• <b>Status</b> — Connection &amp; alert counters (/status)\n"
            "• <b>Recent Alerts</b> — Last 10 academic/visa emails (/recent)\n"
            "• <b>Clean Inbox</b> — Safe promo/spam cleanup with Academic Shield (/clean)\n"
            "• <b>Send Email</b> — Compose &amp; send from your Gmail (/send)\n"
            "• <b>Rules List / Add / Remove</b> — Custom domains &amp; keywords\n"
            "• <b>Test Alert</b> — Preview Migri &amp; university cards (/test_alert)",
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

    async def open_cleanup_menu(message: Message) -> None:
        if not manager.is_configured():
            await message.answer(
                "⏳ <b>IMAP credentials required for mailbox cleanup.</b>",
                reply_markup=persistent_reply_kb(),
            )
            return
        await message.answer(
            "🧹 <b>Inbox Organizer &amp; Safe Cleanup</b>\n\n"
            "🛡 <i>Academic Shield ON: university, professor, visa, and exam emails are never touched.</i>\n"
            "Pick an action to run a safe <b>dry-run preview</b> first:",
            reply_markup=_cleanup_menu_inline_kb(),
        )

    async def start_compose_flow(message: Message) -> None:
        if not sender.is_configured():
            await message.answer(
                "⏳ <b>SMTP credentials required to send email.</b>",
                reply_markup=persistent_reply_kb(),
            )
            return
        uid = message.from_user.id  # type: ignore[union-attr]
        clear_user_flows(uid)
        pending_compose[uid] = ComposeDraft(step="to")
        await message.answer(
            "✉️ <b>Compose New Email</b>\n\n"
            f"From: <code>{html.escape(settings.gmail_address)}</code>\n"
            "Step 1/3 — Enter recipient email address(es):",
            reply_markup=cancel_reply_kb(),
        )

    @router.message(Command("start", "status"))
    async def cmd_status(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        clear_user_flows(message.from_user.id)  # type: ignore[union-attr]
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

    @router.message(Command("clean"))
    async def cmd_clean(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await open_cleanup_menu(message)

    @router.message(Command("send"))
    async def cmd_send(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        await start_compose_flow(message)

    @router.message(Command("add_rule"))
    async def cmd_add_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        parts = (message.text or "").strip().split(maxsplit=2)
        if len(parts) < 3:
            await message.answer(
                "Usage:\n<code>/add_rule domain aalto.fi</code>\n"
                "<code>/add_rule keyword thesis supervisor</code>",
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
            await message.answer("Usage: <code>/del_rule 1</code>", reply_markup=persistent_reply_kb())
            return
        deleted = engine.storage.remove_rule(parts[1])
        await message.answer(f"🗑 Removed {deleted} matching rule(s).", reply_markup=persistent_reply_kb())

    @router.message(F.text == BTN_CANCEL)
    async def btn_cancel(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        clear_user_flows(message.from_user.id)  # type: ignore[union-attr]
        await message.answer("❎ Cancelled.", reply_markup=persistent_reply_kb())

    @router.message(F.text == BTN_CHECK)
    async def btn_check(message: Message) -> None:
        if not await reject_unauthorized(message):
            await run_manual_check(message)

    @router.message(F.text == BTN_STATUS)
    async def btn_status(message: Message) -> None:
        if not await reject_unauthorized(message):
            await send_status_card(message)

    @router.message(F.text == BTN_RECENT)
    async def btn_recent(message: Message) -> None:
        if not await reject_unauthorized(message):
            await send_recent(message)

    @router.message(F.text == BTN_TEST)
    async def btn_test(message: Message) -> None:
        if not await reject_unauthorized(message):
            await send_test_alerts(message)

    @router.message(F.text == BTN_CLEAN)
    async def btn_clean(message: Message) -> None:
        if not await reject_unauthorized(message):
            await open_cleanup_menu(message)

    @router.message(F.text == BTN_SEND)
    async def btn_send(message: Message) -> None:
        if not await reject_unauthorized(message):
            await start_compose_flow(message)

    @router.message(F.text == BTN_RULES)
    async def btn_rules(message: Message) -> None:
        if not await reject_unauthorized(message):
            await send_rules(message)

    @router.message(F.text == BTN_HELP)
    async def btn_help(message: Message) -> None:
        if not await reject_unauthorized(message):
            await send_help(message)

    @router.message(F.text == BTN_ADD_RULE)
    async def btn_add_rule(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        uid = message.from_user.id  # type: ignore[union-attr]
        clear_user_flows(uid)
        pending_rule_state[uid] = "add_rule"
        await message.answer(
            "➕ Send the rule you want to add:\n"
            "• Domain: <code>kth.se</code> or <code>domain kth.se</code>\n"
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
        uid = message.from_user.id  # type: ignore[union-attr]
        clear_user_flows(uid)
        pending_rule_state[uid] = "del_rule"
        listing = "\n".join(
            f"• <code>{r.id}</code>: [{html.escape(r.rule_type)}] <code>{html.escape(r.pattern)}</code>"
            for r in rules
        )
        await message.answer(
            f"➖ Send the rule ID or pattern to delete:\n\n{listing}",
            reply_markup=cancel_reply_kb(),
        )

    @router.callback_query(F.data == "clean_stats")
    async def cb_clean_stats(query: CallbackQuery) -> None:
        if not _is_owner(query.from_user.id, settings.telegram_owner_id):
            await query.answer("Unauthorized", show_alert=True)
            return
        await query.answer("Fetching mailbox stats...")
        s = await manager.get_summary()
        await query.message.edit_text(  # type: ignore[union-attr]
            "📊 <b>Live Mailbox Stats</b>\n\n"
            f"📬 <b>Inbox:</b> {s.inbox_total} total ({s.inbox_unread} unread)\n"
            f"🚫 <b>Spam ({html.escape(s.spam_folder)}):</b> {s.spam_total}\n"
            f"🗑 <b>Trash:</b> <code>{html.escape(s.trash_folder)}</code>",
            reply_markup=_cleanup_menu_inline_kb(),
        )

    @router.callback_query(F.data.startswith("clean_prev:"))
    async def cb_clean_preview(query: CallbackQuery) -> None:
        if not _is_owner(query.from_user.id, settings.telegram_owner_id):
            await query.answer("Unauthorized", show_alert=True)
            return
        mode = (query.data or "").split(":", 1)[1]
        await query.answer("Scanning mailbox safely...")
        rules = engine.storage.list_rules()
        plan = await manager.preview_cleanup(mode=mode, older_than_days=7, custom_rules=rules)

        token = secrets.token_hex(4)
        pending_cleanups[token] = PendingCleanup(
            mode=mode,
            source_folder=plan.source_folder,
            uids=tuple(c.uid for c in plan.candidates),
            protected_uids=tuple(p.uid for p in plan.protected_skipped),
        )

        lines = [
            f"🧪 <b>Cleanup Preview ({html.escape(mode.upper())})</b>",
            f"Folder: <code>{html.escape(plan.source_folder)}</code> | Scanned: {plan.scanned_count}",
            f"🧹 Candidates to clean: <b>{len(plan.candidates)}</b>",
            f"🛡 Protected academic/important skipped: <b>{len(plan.protected_skipped)}</b>",
        ]
        if plan.candidates:
            lines.append("\n<b>Sample candidates:</b>")
            for item in plan.candidates[:6]:
                lines.append(f"• {html.escape(item.subject[:55])} (<code>{html.escape(item.sender_email)}</code>)")
            if len(plan.candidates) > 6:
                lines.append(f"<i>…and {len(plan.candidates) - 6} more</i>")

        if mode == "spam" and plan.protected_skipped:
            lines.append("\n⚠️ <b>Protected emails spotted in Spam!</b> Use the Rescue button below to move them back to INBOX.")

        buttons = []
        if plan.candidates:
            act_label = "🗑 Purge Spam Candidates" if mode == "spam" else "🗑 Move Promos to Trash"
            buttons.append([InlineKeyboardButton(text=act_label, callback_data=f"clean_exec:{token}:trash")])
            if mode == "promos":
                buttons.append([InlineKeyboardButton(text="📦 Archive Promos Only", callback_data=f"clean_exec:{token}:archive")])
        if mode == "spam" and plan.protected_skipped:
            buttons.append([InlineKeyboardButton(text="🚑 Rescue Academic Mail to INBOX", callback_data=f"clean_exec:{token}:rescue_to_inbox")])
        buttons.append([InlineKeyboardButton(text="❌ Cancel", callback_data=f"clean_cancel:{token}")])

        await query.message.edit_text(  # type: ignore[union-attr]
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )

    @router.callback_query(F.data.startswith("clean_exec:"))
    async def cb_clean_exec(query: CallbackQuery) -> None:
        if not _is_owner(query.from_user.id, settings.telegram_owner_id):
            await query.answer("Unauthorized", show_alert=True)
            return
        _, token, action = (query.data or "").split(":", 2)
        plan = pending_cleanups.pop(token, None)
        if not plan:
            await query.answer("Preview expired — run Clean Inbox again.", show_alert=True)
            return
        await query.answer("Executing...")
        target_uids = list(plan.protected_uids if action == "rescue_to_inbox" else plan.uids)
        count = await manager.apply_action(target_uids, source_folder=plan.source_folder, action=action)
        await query.message.edit_text(  # type: ignore[union-attr]
            f"✅ <b>Done!</b> Applied <code>{html.escape(action)}</code> to <b>{count}</b> message(s) "
            f"in <code>{html.escape(plan.source_folder)}</code>."
        )

    @router.callback_query(F.data.startswith("clean_cancel:"))
    async def cb_clean_cancel(query: CallbackQuery) -> None:
        if not _is_owner(query.from_user.id, settings.telegram_owner_id):
            return
        token = (query.data or "").split(":", 1)[1]
        pending_cleanups.pop(token, None)
        await query.answer("Cancelled")
        await query.message.edit_text("❎ Cleanup cancelled. No emails were modified.")  # type: ignore[union-attr]

    @router.callback_query(F.data == "compose_send")
    async def cb_compose_send(query: CallbackQuery) -> None:
        uid = query.from_user.id
        if not _is_owner(uid, settings.telegram_owner_id):
            await query.answer("Unauthorized", show_alert=True)
            return
        draft = pending_compose.pop(uid, None)
        if not draft or draft.step != "confirm":
            await query.answer("Draft expired.", show_alert=True)
            return
        await query.answer("Sending email...")
        try:
            targets = await sender.send_email(draft.to_addr, draft.subject, draft.body_text)
        except Exception as exc:
            await query.message.edit_text(f"❌ Send failed: <code>{html.escape(str(exc))}</code>")  # type: ignore[union-attr]
            await query.message.answer("Menu restored.", reply_markup=persistent_reply_kb())  # type: ignore[union-attr]
            return
        await query.message.edit_text(  # type: ignore[union-attr]
            f"✅ <b>Email Sent!</b>\n"
            f"<b>To:</b> <code>{html.escape(', '.join(targets))}</code>\n"
            f"<b>Subject:</b> {html.escape(draft.subject)}"
        )
        await query.message.answer("📬 Back to menu:", reply_markup=persistent_reply_kb())  # type: ignore[union-attr]

    @router.callback_query(F.data == "compose_cancel")
    async def cb_compose_cancel(query: CallbackQuery) -> None:
        uid = query.from_user.id
        if not _is_owner(uid, settings.telegram_owner_id):
            return
        pending_compose.pop(uid, None)
        await query.answer("Cancelled")
        await query.message.edit_text("❎ Email draft discarded.")  # type: ignore[union-attr]
        await query.message.answer("📬 Back to menu:", reply_markup=persistent_reply_kb())  # type: ignore[union-attr]

    @router.message(F.text)
    async def handle_text(message: Message) -> None:
        if await reject_unauthorized(message):
            return
        uid = message.from_user.id  # type: ignore[union-attr]
        raw_text = (message.text or "").strip()

        draft = pending_compose.get(uid)
        if draft:
            await _handle_compose_step(message, draft, raw_text, pending_compose, uid)
            return

        mode = pending_rule_state.pop(uid, None)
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


async def _handle_compose_step(
    message: Message,
    draft: ComposeDraft,
    raw_text: str,
    store: Dict[int, ComposeDraft],
    uid: int,
) -> None:
    if draft.step == "to":
        from .connectors.smtp_sender import parse_recipient_list

        try:
            parse_recipient_list(raw_text)
        except ValueError as exc:
            await message.answer(f"⚠️ {html.escape(str(exc))}\nTry again:", reply_markup=cancel_reply_kb())
            return
        draft.to_addr = raw_text
        draft.step = "subject"
        await message.answer("Step 2/3 — Enter email <b>Subject</b>:", reply_markup=cancel_reply_kb())
        return

    if draft.step == "subject":
        draft.subject = raw_text
        draft.step = "body"
        await message.answer("Step 3/3 — Enter email <b>Body</b> text:", reply_markup=cancel_reply_kb())
        return

    if draft.step == "body":
        draft.body_text = raw_text
        draft.step = "confirm"
        preview = (
            "✉️ <b>Review Email Before Sending</b>\n\n"
            f"<b>To:</b> <code>{html.escape(draft.to_addr)}</code>\n"
            f"<b>Subject:</b> {html.escape(draft.subject)}\n\n"
            f"<blockquote>{html.escape(draft.body_text[:1000])}</blockquote>"
        )
        confirm_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="✅ Send Email Now", callback_data="compose_send"),
                    InlineKeyboardButton(text="❌ Cancel", callback_data="compose_cancel"),
                ]
            ]
        )
        await message.answer(preview, reply_markup=confirm_kb)
        return

    store.pop(uid, None)
    await message.answer("Use the confirmation buttons above or click Cancel.", reply_markup=cancel_reply_kb())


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
