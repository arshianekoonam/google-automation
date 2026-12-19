"""Main CLI & 24/7 service entrypoint for Google Automation."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from .classifier import EmailClassifier
from .config import BASE_DIR, Settings
from .connectors import GmailApiConnector, create_connector
from .monitor_engine import MonitorEngine
from .storage import MonitorStorage
from .telegram_app import build_router


def configure_logging() -> None:
    """Configure console + rotating-ready file logging inside logs/."""
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_dir / "monitor.log", encoding="utf-8"),
        ],
    )


async def _background_poll_loop(engine: MonitorEngine, interval_seconds: int) -> None:
    """Run periodic inbox checks without crashing the Telegram bot on transient errors."""
    while True:
        await engine.poll_once()
        await asyncio.sleep(interval_seconds)


async def run_service(settings: Settings, poll_once_only: bool = False) -> None:
    """Start the monitor engine and Telegram bot."""
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing in .env")
    if not settings.telegram_owner_id:
        raise RuntimeError("TELEGRAM_OWNER_ID is missing in .env")

    storage = MonitorStorage(settings.sqlite_db_path)
    connector = create_connector(settings)
    classifier = EmailClassifier(min_notify_priority=settings.min_notify_priority)

    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from aiogram.types import MenuButtonDefault

    bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    async def send_telegram_alert(html_text: str) -> None:
        await bot.send_message(
            chat_id=settings.telegram_owner_id,
            text=html_text,
            disable_web_page_preview=True,
        )

    engine = MonitorEngine(
        connector=connector,
        classifier=classifier,
        storage=storage,
        notify_fn=send_telegram_alert,
        lookback_days=settings.lookback_days,
    )

    if poll_once_only:
        try:
            summary = await engine.poll_once()
            logging.getLogger("google_automation").info("Single poll summary: %s", summary)
        finally:
            await bot.session.close()
        return

    # Remove hamburger slash-menu button so the collapsible ReplyKeyboardMarkup drawer is primary
    try:
        await bot.delete_my_commands()
        await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
        await bot.set_chat_menu_button(chat_id=settings.telegram_owner_id, menu_button=MenuButtonDefault())
    except Exception as exc:
        logging.getLogger("google_automation").warning("Could not reset menu button: %s", exc)

    dp = Dispatcher()
    dp.include_router(build_router(settings, engine))

    poll_task: asyncio.Task[None] | None = None
    if settings.auto_polling_enabled:
        poll_task = asyncio.create_task(_background_poll_loop(engine, settings.poll_interval_seconds))

    logging.getLogger("google_automation").info(
        "Started Google Automation | mailbox=%s | backend=%s | configured=%s | auto_polling=%s",
        settings.gmail_address,
        connector.backend_name,
        connector.is_configured(),
        settings.auto_polling_enabled,
    )
    try:
        await dp.start_polling(bot, handle_signals=True)
    finally:
        if poll_task is not None:
            poll_task.cancel()
            try:
                await poll_task
            except asyncio.CancelledError:
                pass
        await bot.session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Google Automation — Academic & Visa Gmail Monitor")
    parser.add_argument("--once", action="store_true", help="Poll Gmail once and exit (useful for cron)")
    parser.add_argument("--auth-gmail", action="store_true", help="Run one-time Gmail OAuth2 browser setup")
    parser.add_argument("--env", type=Path, default=None, help="Optional custom .env file path")
    args = parser.parse_args()

    configure_logging()
    settings = Settings.from_env(args.env)

    if args.auth_gmail:
        api_conn = GmailApiConnector(
            mailbox=settings.gmail_address,
            credentials_file=settings.gmail_credentials_file,
            token_file=settings.gmail_token_file,
        )
        token_path = api_conn.authorize_interactive()
        print(f"Gmail OAuth token saved successfully to: {token_path}")
        return

    asyncio.run(run_service(settings, poll_once_only=args.once))


if __name__ == "__main__":
    main()
