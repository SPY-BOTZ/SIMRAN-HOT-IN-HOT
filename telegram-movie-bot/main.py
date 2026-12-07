"""
Entrypoint for HOT IN HOT Koyeb deployment.
- Installs uvloop on Linux for maximum streaming & network throughput.
- Starts aiohttp web server FIRST so Koyeb /health checks pass immediately.
- Configures Pyrogram with high-concurrency workers, FloodWait auto-sleep, and
  a resilient keepalive/auto-reconnect watchdog so the bot never permanently stops.
"""

import asyncio
import inspect
import signal
import sys

# Install uvloop on Linux (Koyeb containers) and bind an active event loop BEFORE
# importing pyrogram, because pyrogram.sync calls asyncio.get_event_loop() at import time.
if sys.platform == "linux":
    try:
        import uvloop  # type: ignore

        uvloop.install()
    except Exception:
        pass

_app_loop = asyncio.new_event_loop()
asyncio.set_event_loop(_app_loop)

from aiohttp import web
from pyrogram import Client, utils as pyro_utils
from pyrogram.errors import FloodWait

# Support modern 10+ digit Telegram channel/supergroup IDs (e.g. -1002564797463)
pyro_utils.MIN_CHANNEL_ID = -1009999999999
pyro_utils.MIN_CHAT_ID = -999999999999

from bot.catalog_sync import catalog_sync_loop
from bot.config import Config
from bot.firebase_client import FirebaseClient
from bot.handlers import register_handlers
from bot.web_server import create_web_app


def _build_pyrogram_client() -> Client:
    kwargs = {
        "name": "hot_in_hot_bot",
        "api_id": Config.API_ID,
        "api_hash": Config.API_HASH,
        "bot_token": Config.BOT_TOKEN,
        "in_memory": True,
        "workers": 16,
        "sleep_threshold": 60,
    }
    if Config.SESSION_STRING and not Config.BOT_TOKEN:
        kwargs["session_string"] = Config.SESSION_STRING

    # Enable parallel MTProto transmissions if supported by installed Pyrogram version
    sig = inspect.signature(Client.__init__)
    if "max_concurrent_transmissions" in sig.parameters:
        kwargs["max_concurrent_transmissions"] = 10

    filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
    return Client(**filtered)


async def _start_bot_with_retry(bot: Client, fb: FirebaseClient, stop_event: asyncio.Event) -> None:
    backoff = 3
    while not stop_event.is_set():
        try:
            if not bot.is_connected:
                await bot.start()
                try:
                    me = await bot.get_me()
                    existing_settings = await fb.get_settings()
                    settings_patch: dict[str, object] = {}
                    if me and me.username:
                        if not Config.BOT_USERNAME:
                            Config.BOT_USERNAME = me.username.lstrip("@")
                        settings_patch["botUsername"] = Config.BOT_USERNAME
                        print(f"Pyrogram Telegram bot started as @{Config.BOT_USERNAME}.")
                    if Config.BASE_URL and "MY_APP_URL" not in Config.BASE_URL:
                        settings_patch["baseUrl"] = Config.BASE_URL.rstrip("/")

                    if Config.UPI_ID and not existing_settings.get("upiManual"):
                        settings_patch["upiId"] = Config.UPI_ID
                    if Config.PAYMENT_QR_IMAGE_URL and not existing_settings.get("qrManual"):
                        settings_patch["paymentQrUrl"] = Config.PAYMENT_QR_IMAGE_URL
                    if Config.INSTAGRAM_URL and not existing_settings.get("instaManual"):
                        settings_patch["instagramUrl"] = Config.INSTAGRAM_URL

                    env_defaults = {
                        "howToVerifyUrl": Config.HOW_TO_VERIFY_VIDEO_URL,
                        "adminWhatsappNumber": Config.ADMIN_WHATSAPP_NUMBER,
                        "adminTelegramUsername": Config.ADMIN_TELEGRAM_USERNAME,
                        "telegramChannelUrl": Config.TELEGRAM_CHANNEL_URL,
                        "feedbackChannelUrl": Config.FEEDBACK_CHANNEL_URL,
                    }
                    for key, val in env_defaults.items():
                        if val and not str(existing_settings.get(key) or "").strip():
                            settings_patch[key] = val

                    if "premiumEnabled" not in existing_settings:
                        settings_patch["premiumEnabled"] = Config.PREMIUM_ENABLED
                    if "verificationEnabled" not in existing_settings:
                        settings_patch["verificationEnabled"] = Config.VERIFICATION_ENABLED
                    if "freeDelayDays" not in existing_settings or (
                        existing_settings.get("freeDelayDays") == 4
                        and not existing_settings.get("freeDelayUpdatedAt")
                    ):
                        settings_patch["freeDelayDays"] = Config.FREE_DELAY_DAYS

                    if settings_patch:
                        await fb.patch("settings", settings_patch)
                except Exception:
                    print("Pyrogram Telegram bot started.")
                # Configure Telegram `/` command menu per role (non-admins never see admin commands)
                try:
                    from pyrogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

                    user_cmds = [
                        BotCommand("start", "Start bot & get website link"),
                        BotCommand("myprem", "Check Premium status"),
                        BotCommand("help", "Show help"),
                    ]
                    admin_cmds = [
                        BotCommand("start", "Show all admin commands"),
                        BotCommand("dbstatus", "Check MongoDB / Firebase status"),
                        BotCommand("comments", "View website comments & requests"),
                        BotCommand("setcomment", "Set website comment box notice"),
                        BotCommand("delcomment", "Delete website comment(s)"),
                        BotCommand("stats", "View member & login statistics"),
                        BotCommand("broadcast", "Broadcast to bot users (Pin Yes/No)"),
                        BotCommand("autoadd", "Bulk index channel files"),
                        BotCommand("adultmode", "Auto-add all new videos to 18+"),
                        BotCommand("fixall18", "Move all existing videos to 18+"),
                        BotCommand("defaultcat", "Set default category for uploads"),
                        BotCommand("addstorage", "Add extra Storage Channel"),
                        BotCommand("storagelist", "List all Storage Channels"),
                        BotCommand("marknew", "Start 2-day VIP timer on files"),
                        BotCommand("setupi", "Set website UPI ID"),
                        BotCommand("setqr", "Set payment QR image URL"),
                        BotCommand("setinsta", "Set Instagram link on lock screen"),
                        BotCommand("setpass", "Lock website with password"),
                        BotCommand("premiumon", "Turn Premium feature ON"),
                        BotCommand("premiumoff", "Turn Premium feature OFF"),
                        BotCommand("giveprem", "Grant Premium to user"),
                        BotCommand("setnotify", "Set 2nd notification channel"),
                        BotCommand("delete", "Delete a movie file"),
                        BotCommand("myprem", "Check Premium status"),
                    ]
                    await bot.set_bot_commands(user_cmds, scope=BotCommandScopeDefault())
                    for admin_id in Config.ADMIN_IDS:
                        try:
                            await bot.set_bot_commands(admin_cmds, scope=BotCommandScopeChat(chat_id=admin_id))
                        except Exception:
                            pass
                except Exception as cmd_exc:
                    print(f"[BotCommandsWarning] {cmd_exc}")
                # Warm peer cache for all Storage Channels, FEEDBACK_CHANNEL_ID & NOTIFICATION_CHANNEL_ID
                try:
                    storage_peers = await fb.get_storage_channels()
                except Exception:
                    storage_peers = list(Config.STORAGE_CHANNEL_IDS)
                all_peers: list[int | str] = list(storage_peers)
                for extra_peer in (Config.FEEDBACK_CHANNEL_ID, Config.NOTIFICATION_CHANNEL_ID):
                    if extra_peer:
                        all_peers.append(extra_peer)
                for peer_raw in all_peers:
                    if not peer_raw:
                        continue
                    try:
                        target = int(peer_raw) if str(peer_raw).lstrip("-").isdigit() else str(peer_raw)
                        await bot.get_chat(target)
                        print(f"[PeerWarmup] Resolved channel peer: {target}")
                    except Exception as peer_exc:
                        print(f"[PeerWarmupWarning] Could not resolve {peer_raw}: {peer_exc}")
            return
        except FloodWait as fw:
            wait_sec = int(getattr(fw, "value", 10)) + 2
            print(f"Telegram FloodWait on startup: sleeping {wait_sec}s...")
            await asyncio.sleep(wait_sec)
        except Exception as exc:
            print(f"Bot startup error (retrying in {backoff}s): {exc}")
            await asyncio.sleep(backoff)
            backoff = min(60, backoff * 2)


async def _bot_watchdog(bot: Client, fb: FirebaseClient, stop_event: asyncio.Event) -> None:
    """Periodically verifies Pyrogram connection and auto-recovers on transient drops."""
    await _start_bot_with_retry(bot, fb, stop_event)
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=45)
            break
        except asyncio.TimeoutError:
            pass

        if not (Config.API_ID and Config.API_HASH and Config.BOT_TOKEN):
            continue

        if not bot.is_connected:
            print("Watchdog detected disconnected Telegram client; reconnecting...")
            await _start_bot_with_retry(bot, fb, stop_event)


async def main() -> None:
    fb = FirebaseClient()
    await fb.init_db()
    bot = _build_pyrogram_client()
    register_handlers(bot, fb)

    # Start aiohttp web server immediately so Koyeb healthchecks succeed
    web_app = create_web_app(bot, fb)
    runner = web.AppRunner(web_app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=Config.PORT, backlog=256)
    await site.start()
    print(f"HOT IN HOT web server listening on 0.0.0.0:{Config.PORT}")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    # Prevent unhandled task exceptions from terminating the loop
    def _loop_exception_handler(_loop: asyncio.AbstractEventLoop, context: dict) -> None:
        exc = context.get("exception")
        msg = context.get("message", "Asyncio background exception")
        print(f"[LoopGuard] {msg}: {exc}")

    loop.set_exception_handler(_loop_exception_handler)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    watchdog_task: asyncio.Task | None = None
    if Config.API_ID and Config.API_HASH and Config.BOT_TOKEN:
        watchdog_task = asyncio.create_task(_bot_watchdog(bot, fb, stop_event))
    else:
        print("Warning: API_ID / API_HASH / BOT_TOKEN not configured; running web server only.")

    sync_task: asyncio.Task | None = None
    if Config.TMDB_API_KEY:
        sync_task = asyncio.create_task(catalog_sync_loop(fb, stop_event, interval_sec=600))

    await stop_event.wait()

    for bg_task in (watchdog_task, sync_task):
        if bg_task:
            bg_task.cancel()
            try:
                await bg_task
            except asyncio.CancelledError:
                pass

    if bot.is_connected:
        try:
            await bot.stop()
        except Exception:
            pass
    await runner.cleanup()
    await fb.close()


if __name__ == "__main__":
    try:
        _app_loop.run_until_complete(main())
    finally:
        _app_loop.close()
