"""CLI tool for full Gmail inspection, safe cleanup, organization, and SMTP sending."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import List

from .config import Settings
from .connectors import ImapMailboxManager, SmtpSender
from .storage import MonitorStorage


def _build_manager(settings: Settings) -> ImapMailboxManager:
    return ImapMailboxManager(
        host=settings.imap_host,
        port=settings.imap_port,
        username=settings.gmail_address,
        app_password=settings.gmail_app_password,
        inbox_folder=settings.imap_mailbox,
    )


def _build_sender(settings: Settings) -> SmtpSender:
    return SmtpSender(
        host=settings.smtp_host,
        port=settings.smtp_port,
        username=settings.gmail_address,
        app_password=settings.gmail_app_password,
    )


async def _run_cli(args: argparse.Namespace) -> None:
    settings = Settings.from_env(args.env)
    manager = _build_manager(settings)
    storage = MonitorStorage(settings.sqlite_db_path)
    rules = storage.list_rules()

    if args.command == "summary":
        s = await manager.get_summary()
        print(f"Mailbox: {settings.gmail_address}")
        print(f"Inbox Total: {s.inbox_total} | Inbox Unread: {s.inbox_unread}")
        print(f"Spam Total: {s.spam_total} ({s.spam_folder})")
        print(f"Trash Folder: {s.trash_folder}")
        return

    if args.command == "search":
        items = await manager.search_messages(
            query=args.query,
            folder=args.folder,
            unread_only=args.unread,
            limit=args.limit,
        )
        print(f"Found {len(items)} matching email(s):")
        for item in items:
            flag = "[UNREAD]" if item.is_unread else "[READ]  "
            dt = item.received_at.strftime("%Y-%m-%d %H:%M")
            print(f"- uid={item.uid} {flag} {dt} | {item.sender_email} | {item.subject}")
        return

    if args.command == "clean-preview":
        plan = await manager.preview_cleanup(
            mode=args.mode,
            older_than_days=args.days,
            limit=args.limit,
            custom_rules=rules,
        )
        print(
            f"Mode={plan.mode} | Folder={plan.source_folder} | "
            f"Scanned={plan.scanned_count} | Candidates={len(plan.candidates)} | "
            f"ProtectedSkipped={len(plan.protected_skipped)}"
        )
        for item in plan.candidates:
            print(f"  [CLEAN] uid={item.uid} | {item.sender_email} | {item.subject}")
        for prot in plan.protected_skipped:
            print(f"  [PROTECTED] uid={prot.uid} | {prot.sender_email} | {prot.subject}")
        return

    if args.command == "clean-apply":
        plan = await manager.preview_cleanup(
            mode=args.mode,
            older_than_days=args.days,
            limit=args.limit,
            custom_rules=rules,
        )
        uids = [item.uid for item in plan.candidates]
        count = await manager.apply_action(uids, source_folder=plan.source_folder, action=args.action)
        print(
            f"Applied action='{args.action}' to {count} email(s) in {plan.source_folder} "
            f"(protected skipped={len(plan.protected_skipped)})."
        )
        return

    if args.command == "rescue-spam":
        plan = await manager.preview_cleanup(mode="spam", older_than_days=0, custom_rules=rules)
        uids = [item.uid for item in plan.protected_skipped]
        count = await manager.apply_action(uids, source_folder=plan.source_folder, action="rescue_to_inbox")
        print(f"Rescued {count} protected academic/immigration email(s) from Spam to INBOX.")
        return

    if args.command == "mark-read":
        items = await manager.search_messages(
            query=args.query,
            folder=args.folder,
            unread_only=True,
            limit=args.limit,
        )
        uids = [item.uid for item in items]
        folder = items[0].folder if items else (args.folder or settings.imap_mailbox)
        count = await manager.apply_action(uids, source_folder=folder, action="mark_read")
        print(f"Marked {count} email(s) as read.")
        return

    if args.command == "send":
        sender = _build_sender(settings)
        attachments: List[Path] = [Path(p) for p in (args.attach or [])]
        targets = await sender.send_email(
            to_addresses=args.to,
            subject=args.subject,
            body_text=args.body,
            cc_addresses=args.cc or "",
            attachments=tuple(attachments),
        )
        print(f"Email sent cleanly from {settings.gmail_address} to {', '.join(targets)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Gmail Full Management CLI (Google Automation)")
    parser.add_argument("--env", type=Path, default=None, help="Optional .env path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("summary", help="Show inbox/unread/spam counts")

    p_search = sub.add_parser("search", help="Search emails by sender or subject")
    p_search.add_argument("query", nargs="?", default="", help="Filter substring")
    p_search.add_argument("--folder", default=None, help="Folder name (e.g. INBOX, spam, trash)")
    p_search.add_argument("--unread", action="store_true", help="Only unread emails")
    p_search.add_argument("--limit", type=int, default=20, help="Max results")

    p_prev = sub.add_parser("clean-preview", help="Dry-run preview of promo/spam cleanup")
    p_prev.add_argument("--mode", choices=("promos", "spam"), default="promos")
    p_prev.add_argument("--days", type=int, default=7)
    p_prev.add_argument("--limit", type=int, default=40)

    p_apply = sub.add_parser("clean-apply", help="Apply promo/spam cleanup with Academic Shield")
    p_apply.add_argument("--mode", choices=("promos", "spam"), default="promos")
    p_apply.add_argument("--days", type=int, default=7)
    p_apply.add_argument("--limit", type=int, default=40)
    p_apply.add_argument("--action", choices=("trash", "archive", "mark_read"), default="trash")

    sub.add_parser("rescue-spam", help="Move protected academic/visa emails from Spam back to INBOX")

    p_read = sub.add_parser("mark-read", help="Mark matching unread messages as read")
    p_read.add_argument("--query", default="", help="Optional filter")
    p_read.add_argument("--folder", default="INBOX")
    p_read.add_argument("--limit", type=int, default=30)

    p_send = sub.add_parser("send", help="Send an email via Gmail SMTP")
    p_send.add_argument("--to", required=True, help="Recipient email(s), comma-separated")
    p_send.add_argument("--cc", default="", help="Optional CC email(s)")
    p_send.add_argument("--subject", required=True, help="Email subject")
    p_send.add_argument("--body", required=True, help="Plain text body")
    p_send.add_argument("--attach", action="append", default=[], help="Optional attachment path")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    asyncio.run(_run_cli(args))


if __name__ == "__main__":
    main()
