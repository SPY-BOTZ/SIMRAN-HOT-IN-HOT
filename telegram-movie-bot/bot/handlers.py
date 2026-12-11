"""
Pyrogram Telegram Bot handlers for HOT IN HOT.
Includes:
- Quality-specific deep link delivery: /start dl_{firebase_movie_key}_{quality}
- Admin Premium controls: /giveprem, /revokeprem, /checkprem (+ inline callbacks)
- Admin Website Password controls: /setpass, /offpass, /passstatus
- Admin Auto-Caption controls: /setcaption, /removecaption, /stripcaption
- Auto-indexing listener on STORAGE_CHANNEL_ID / STORAGE_CHANNEL_IDS and Admin PM uploads
"""

import asyncio
import hashlib
import hmac
import html
import re
import secrets
import time
import traceback
from typing import Any, Optional
from urllib.parse import quote
import aiohttp
from pyrogram import Client, filters
from pyrogram.errors import FloodWait
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .catalog_sync import build_enriched_metadata, sync_firebase_catalog
from .config import Config
from .firebase_client import FirebaseClient

_AUTO_DELETE_TASKS: set[asyncio.Task[Any]] = set()
_INDEX_STOP_FLAGS: dict[int, asyncio.Event] = {}
_INDEX_TASKS: dict[int, asyncio.Task[Any]] = {}
_BROADCAST_STOP_FLAGS: dict[int, asyncio.Event] = {}
_BROADCAST_TASKS: dict[int, asyncio.Task[Any]] = {}
_PENDING_BROADCASTS: dict[str, dict[str, Any]] = {}
_RECENTLY_HANDLED_STORAGE_IDS: set[tuple[int, int]] = set()


def is_admin(user_id: int | None) -> bool:
    return bool(user_id and user_id in Config.ADMIN_IDS)


def sign_download(message_id: int) -> str:
    return hmac.new(
        Config.LINK_SECRET.encode("utf-8"),
        str(message_id).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:24]


def format_file_size(num_bytes: int | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return ""
    gb = num_bytes / (1024 ** 3)
    if gb >= 1:
        return f"{gb:.2f} GB"
    mb = num_bytes / (1024 ** 2)
    return f"{mb:.1f} MB"


def format_remaining_duration(remaining_ms: int) -> str:
    total_sec = max(0, remaining_ms // 1000)
    days = total_sec // 86400
    hours = (total_sec % 86400) // 3600
    mins = (total_sec % 3600) // 60
    return f"{days}d {hours}h {mins}m"


def _quality_legacy_field(quality: str) -> str:
    q = quality.lower()
    if "480" in q:
        return "watch480"
    if "720" in q or "780" in q:
        return "watch780"
    if "1080" in q:
        return "watch1080"
    return "watchHd"


def _parse_optional_channel_id(raw: Any) -> Optional[int]:
    if raw is None or raw == "":
        return None
    s = str(raw).strip()
    if not s.lstrip("-").isdigit():
        return None
    num = int(s)
    if num == 0:
        return None
    return int(f"-100{num}") if num > 0 else num


def _extract_quality_target(
    movie: dict[str, Any], quality: str
) -> tuple[Optional[int], Optional[int], Optional[str]]:
    """Resolve (channelId, messageId, fileId) for the requested quality from Firebase movie record."""
    root_channel = _parse_optional_channel_id(movie.get("channelId") or movie.get("channel_id"))
    qualities = movie.get("qualities")
    if isinstance(qualities, dict):
        # Match exact quality key or case-insensitive equivalent (e.g. 720p)
        q_entry = qualities.get(quality)
        if not isinstance(q_entry, dict):
            for k, v in qualities.items():
                if str(k).lower() == quality.lower() and isinstance(v, dict):
                    q_entry = v
                    break
        if isinstance(q_entry, dict):
            q_channel = _parse_optional_channel_id(q_entry.get("channelId") or q_entry.get("channel_id"))
            msg_id = q_entry.get("messageId") or q_entry.get("message_id")
            file_id = q_entry.get("fileId") or q_entry.get("file_id")
            return (
                q_channel or root_channel,
                int(msg_id) if msg_id else None,
                str(file_id) if file_id else None,
            )

    # Check legacy flat watch480 / watch780 / watch1080 / watchHd fields
    legacy_key = _quality_legacy_field(quality)
    legacy_val = str(movie.get(legacy_key) or "").strip()
    if legacy_val.isdigit():
        return (root_channel, int(legacy_val), None)

    # Fallback to top-level message_id / file_id
    top_msg = movie.get("messageId") or movie.get("message_id")
    top_file = movie.get("fileId") or movie.get("file_id")
    return (root_channel, int(top_msg) if top_msg else None, str(top_file) if top_file else None)


def _format_title_with_year(movie: dict[str, Any]) -> str:
    """Return movie title with release year appended (e.g. 'Jodha & Akbar (2008)')."""
    title = str(movie.get("title") or movie.get("name") or movie.get("file_name") or "Movie").strip()
    year = str(movie.get("year") or movie.get("release_year") or "").strip()
    if not year or not re.fullmatch(r"(?:19|20)\d{2}", year):
        hint = f"{movie.get('file_name', '')} {movie.get('caption', '')} {title}"
        m = re.search(r"\b((?:19|20)\d{2})\b", hint)
        if m:
            year = m.group(1)
    if year and not re.search(rf"\b{re.escape(year)}\b", title):
        return f"{title} ({year})"
    return title



def _get_free_delay_days(_settings: dict[str, Any]) -> int:
    # 2-day delay lock retired in favor of 5-free / 50-daily-premium quota
    return 0


def _is_premium_enabled(settings: dict[str, Any]) -> bool:
    if "premiumEnabled" in settings and isinstance(settings.get("premiumEnabled"), bool):
        return bool(settings.get("premiumEnabled"))
    return Config.PREMIUM_ENABLED


def _is_verification_enabled(settings: dict[str, Any]) -> bool:
    if "verificationEnabled" in settings:
        return bool(settings.get("verificationEnabled"))
    return Config.VERIFICATION_ENABLED


def _build_auto_delete_notice() -> str:
    mins = Config.BOT_AUTO_DELETE_MINUTES
    duration_text = "20 ᴍɪɴᴜᴛᴇꜱ" if mins == 20 else f"{mins} ᴍɪɴᴜᴛᴇꜱ"
    return (
        f"♻️ ᴛʜɪꜱ ꜰɪʟᴇ ᴡɪʟʟ ᴀᴜᴛᴏ ᴅᴇʟᴇᴛᴇ ᴀꜰᴛᴇʀ {duration_text}\n"
        f"📌 Forward your file to save it!"
    )


def _schedule_auto_delete(client: Client, chat_id: int, message_ids: list[int], delay_seconds: int) -> None:
    clean_ids = [int(mid) for mid in message_ids if mid]
    if not clean_ids or delay_seconds <= 0:
        return

    async def _worker() -> None:
        try:
            await asyncio.sleep(delay_seconds)
            await client.delete_messages(chat_id=chat_id, message_ids=clean_ids)
        except Exception as exc:
            print(f"[AutoDeleteWarn] chat={chat_id} ids={clean_ids}: {exc}")

    task = asyncio.create_task(_worker())
    _AUTO_DELETE_TASKS.add(task)
    task.add_done_callback(_AUTO_DELETE_TASKS.discard)


async def _notify_user_dm(client: Client, user_key: str, text: str) -> None:
    """If user_key is a numeric Telegram user ID, send a direct DM notification."""
    if user_key.isdigit():
        try:
            await client.send_message(chat_id=int(user_key), text=text, disable_web_page_preview=True)
        except Exception:
            pass


def _extract_all_msg_targets(movie: dict[str, Any]) -> list[tuple[int, int]]:
    targets: set[tuple[int, int]] = set()
    root_ch = _parse_optional_channel_id(movie.get("channelId") or movie.get("channel_id")) or Config.STORAGE_CHANNEL_ID or 0
    for key in ("messageId", "message_id", "msg_id"):
        val = movie.get(key)
        if val is not None and str(val).strip().isdigit():
            targets.add((root_ch, int(str(val).strip())))
    qualities = movie.get("qualities")
    if isinstance(qualities, dict):
        for entry in qualities.values():
            if isinstance(entry, dict):
                q_ch = _parse_optional_channel_id(entry.get("channelId") or entry.get("channel_id")) or root_ch
                for key in ("messageId", "message_id"):
                    val = entry.get(key)
                    if val is not None and str(val).strip().isdigit():
                        targets.add((q_ch, int(str(val).strip())))
    return sorted(targets)


async def _delete_storage_messages(client: Client, targets: list[tuple[int, int]]) -> int:
    if not targets:
        return 0
    by_channel: dict[int, list[int]] = {}
    for ch_id, msg_id in targets:
        eff_ch = ch_id or Config.STORAGE_CHANNEL_ID
        if eff_ch and msg_id:
            by_channel.setdefault(eff_ch, []).append(msg_id)
    deleted = 0
    for ch_id, msg_ids in by_channel.items():
        unique_ids = sorted(set(msg_ids))
        for i in range(0, len(unique_ids), 100):
            batch = unique_ids[i : i + 100]
            try:
                await client.delete_messages(chat_id=ch_id, message_ids=batch)
                deleted += len(batch)
            except Exception:
                for mid in batch:
                    try:
                        await client.delete_messages(chat_id=ch_id, message_ids=mid)
                        deleted += 1
                    except Exception:
                        pass
    return deleted


def register_handlers(app: Client, fb: FirebaseClient) -> None:
    def _track_bot_user_bg(message: Message) -> None:
        if message.chat and message.chat.type.name == "PRIVATE" and message.from_user and not getattr(message.from_user, "is_bot", False):
            u = message.from_user
            asyncio.create_task(
                fb.upsert_bot_user(
                    user_id=int(u.id),
                    first_name=str(u.first_name or ""),
                    last_name=str(u.last_name or ""),
                    username=str(u.username or ""),
                )
            )

    @app.on_message(filters.command("start"))
    async def cmd_start(client: Client, message: Message) -> None:
        _track_bot_user_bg(message)
        parts = (message.text or "").split(maxsplit=1)
        payload = parts[1].strip() if len(parts) > 1 else ""

        # Handle quality-specific Telegram Download deep link: /start dl_{firebase_movie_key}_{quality}
        if payload.startswith("dl_") and "_" in payload[3:]:
            raw_spec = payload[3:]
            movie_key, quality = raw_spec.rsplit("_", 1)
            movie = await fb.get_movie(movie_key)
            if not movie:
                return await message.reply_text("Sorry, this movie record was not found in the catalog.")

            settings = await fb.get_settings()
            uid = message.from_user.id if message.from_user else 0
            title_with_year = _format_title_with_year(movie)

            # Enforce 5-free-videos / 50-daily-premium quota when Premium feature is ON
            prem_enabled = _is_premium_enabled(settings)
            if prem_enabled and uid and not is_admin(uid):
                q_res = await fb.consume_video_quota(str(uid), movie_key)
                if not q_res.get("allowed"):
                    base_url = Config.BASE_URL or "our website"
                    if q_res.get("reason") == "premium_daily_limit":
                        d_used = int(q_res.get("dailyUsed") or 0)
                        d_limit = int(q_res.get("dailyLimit") or 50)
                        return await message.reply_text(
                            f"<b>Daily Premium Limit Complete ({d_used}/{d_limit} files)</b>\n\n"
                            f"Aaj aapne <b>{d_limit}</b> files watch/download kar li hain.\n"
                            f"• Kal subah <b>12:00 AM IST</b> pe aapki daily limit dubara <b>{d_limit} files</b> reset ho jayegi.",
                            disable_web_page_preview=True,
                        )
                    f_used = int(q_res.get("freeUsed") or 0)
                    f_limit = int(q_res.get("freeLimit") or 5)
                    d_limit = int(q_res.get("dailyLimit") or 50)
                    return await message.reply_text(
                        f"<b>Free Video Limit Complete ({f_used}/{f_limit})</b>\n\n"
                        f"Aapke <b>{f_limit} free videos</b> complete ho gaye hain.\n"
                        f"• <b>Premium Lene Par:</b> Roz <b>{d_limit} files/day</b> turant Watch &amp; Download access\n"
                        f"• <b>Automatic Payment:</b> Website pe <b>Go Premium</b> dabakar Cashfree / Razorpay se turant activate karein!\n\n"
                        f"Website: {html.escape(base_url)}\n"
                        f"Your Telegram ID: <code>{uid}</code>",
                        disable_web_page_preview=True,
                    )

            channel_id, msg_id, file_id = _extract_quality_target(movie, quality)
            auto_caption = str(settings.get("autoCaption") or "").strip()
            auto_del_notice = _build_auto_delete_notice()
            caption_parts = [f"<b>{html.escape(title_with_year)}</b> ({html.escape(quality)})"]
            if auto_caption and settings.get("autoCaptionEnabled", True):
                caption_parts.append(html.escape(auto_caption))
            caption_parts.append(auto_del_notice)
            caption_text = "\n\n".join(caption_parts)[:1020]
            delete_delay_sec = Config.BOT_AUTO_DELETE_MINUTES * 60

            sent_msg: Optional[Message] = None
            if msg_id:
                candidate_channels: list[int] = []
                if channel_id:
                    candidate_channels.append(channel_id)
                for sc in await fb.get_storage_channels(settings):
                    if sc not in candidate_channels:
                        candidate_channels.append(sc)
                for from_ch in candidate_channels:
                    try:
                        sent_msg = await client.copy_message(
                            chat_id=message.chat.id,
                            from_chat_id=from_ch,
                            message_id=msg_id,
                            caption=caption_text,
                        )
                        if sent_msg:
                            break
                    except Exception:
                        sent_msg = None

            if not sent_msg and file_id:
                try:
                    sent_msg = await client.send_cached_media(
                        chat_id=message.chat.id,
                        file_id=file_id,
                        caption=caption_text,
                    )
                except Exception:
                    sent_msg = None

            if sent_msg:
                _schedule_auto_delete(client, message.chat.id, [sent_msg.id], delete_delay_sec)
                return

            return await message.reply_text(
                f"Unable to deliver <b>{html.escape(title_with_year)}</b> ({html.escape(quality)}) right now. Please try again shortly."
            )

        uid = message.from_user.id if message.from_user else None
        base = Config.BASE_URL or "your Koyeb Web URL"
        if is_admin(uid):
            lines = [
                "<b>HOT IN HOT</b> — Online &amp; Synced",
                f"Web Portal: {html.escape(base)}",
                "",
                "<b>Quick Control Center:</b>",
                "• <code>/settings</code> — View all active Website, Payment &amp; Channel settings",
                "• <code>/commands</code> — Full copy-paste list of ALL Bot Admin commands",
                "",
                "<b>Payments &amp; Premium (5 Free / 50 Daily):</b>",
                "• <code>/setrazorpay &lt;key_id&gt; | &lt;key_secret&gt;</code> — Set &amp; verify Razorpay auto-checkout (DM only)",
                "• <code>/razorpaystatus</code> — Check Razorpay LIVE/TEST status &amp; Webhook URL",
                "• <code>/setcashfree &lt;app_id&gt; | &lt;secret_key&gt;</code> — Set Cashfree PG auto-checkout (DM only)",
                "• <code>/cashfreestatus</code> — Check Cashfree status &amp; Webhook URL",
                "• <code>/setupi &lt;upi_id&gt;</code> / <code>/setqr &lt;url&gt;</code> — Set fallback manual UPI ID &amp; QR",
                "• <code>/premiumon</code> / <code>/premiumoff</code> / <code>/premiumstatus</code> — Toggle VIP Premium paywall",
                "• <code>/setfreelimit &lt;5&gt;</code> / <code>/setdailylimit &lt;50&gt;</code> — Set free &amp; daily limits",
                "• <code>/giveprem &lt;id&gt; &lt;days&gt;</code> / <code>/revokeprem &lt;id&gt;</code> / <code>/checkprem &lt;id&gt;</code>",
                "",
                "<b>Storage, Indexing &amp; Categories:</b>",
                "• <code>/addstorage [id]</code> / <code>/removestorage &lt;id&gt;</code> / <code>/storagelist</code>",
                "• <code>/autoadd</code> / <code>/stopindex</code> / <code>/marknew</code> / <code>/refreshposters</code>",
                "• <code>/adultmode &lt;on|off&gt;</code> / <code>/defaultcat &lt;cat|auto&gt;</code> / <code>/fixall18</code> / <code>/setallcat &lt;cat&gt;</code> / <code>/setcat &lt;key&gt; &lt;cat&gt;</code>",
                "• <code>/delete &lt;key|name|msgid&gt;</code> / <code>/deleteall</code>",
                "",
                "<b>Site, Channels, Shortlink &amp; Members:</b>",
                "• <code>/setpass &lt;pass&gt;</code> / <code>/offpass</code> / <code>/passstatus</code>",
                "• <code>/verifyon</code> / <code>/verifyoff</code> / <code>/verifystatus</code> / <code>/setshortlink &lt;url&gt; | &lt;key&gt;</code> / <code>/sethowto &lt;url&gt;</code>",
                "• <code>/settgchannel &lt;url&gt;</code> / <code>/settgadmin &lt;@user&gt;</code> / <code>/setinsta &lt;url&gt;</code> / <code>/setwhatsapp &lt;num&gt;</code>",
                "• <code>/setfeedback &lt;id&gt; | &lt;url&gt;</code> / <code>/setnotify &lt;id&gt;</code> / <code>/notifystatus</code>",
                "• <code>/setbaseurl &lt;url|clear&gt;</code> / <code>/dbstatus</code> / <code>/setmongo &lt;uri&gt;</code> / <code>/migratefirebase</code>",
                "• <code>/comments</code> / <code>/delcomment &lt;id|all&gt;</code> / <code>/setcomment &lt;text&gt;</code> / <code>/clearcomment</code>",
                "• <code>/setcaption &lt;text&gt;</code> / <code>/removecaption</code> / <code>/stripcaption &lt;key&gt;</code>",
                "• <code>/addsong &lt;title&gt; | &lt;url&gt;</code> / <code>/delsong &lt;id|all&gt;</code> / <code>/stats</code> / <code>/broadcast</code> / <code>/admins</code>",
            ]
        else:
            lines = [
                "<b>HOT IN HOT</b>",
                f"Web Portal: {html.escape(base)}",
                "",
                "Tap any movie's <b>Telegram Download</b> button on the website to receive your file here.",
                "",
                "<b>Commands:</b>",
                "• <code>/myprem</code> — Check your Premium status",
                "• <code>/help</code> — Show help",
            ]
        await message.reply_text("\n".join(lines), disable_web_page_preview=True)

    @app.on_message(filters.command(["myprem", "prem", "plan"]))
    async def cmd_myprem(_client: Client, message: Message) -> None:
        _track_bot_user_bg(message)
        uid = str(message.from_user.id) if message.from_user else ""
        if not uid:
            return await message.reply_text("Unable to detect your Telegram User ID.")
        settings = await fb.get_settings()
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        user_doc = await fb.get_user(uid)
        q_summary = fb.extract_user_quota_summary(user_doc, free_limit, daily_limit)
        status = await fb.check_premium(uid)
        if status["active"]:
            rem = format_remaining_duration(status["remainingMs"])
            exp_str = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(status["expiresAt"] / 1000))
            await message.reply_text(
                f"<b>Premium Active</b>\n"
                f"Your Telegram ID: <code>{uid}</code>\n"
                f"Plan: {html.escape(str(status['planLabel']))}\n"
                f"Today's Quota: <code>{q_summary['dailyUsed']} / {q_summary['dailyLimit']} files used</code> (resets 12:00 AM IST)\n"
                f"Remaining: <code>{rem}</code>\n"
                f"Expires: <code>{exp_str}</code>"
            )
        else:
            free_left = max(0, q_summary["freeLimit"] - q_summary["freeUsed"])
            await message.reply_text(
                f"<b>Free Member Plan</b>\n"
                f"Your Telegram ID: <code>{uid}</code>\n"
                f"Free Videos Used: <code>{q_summary['freeUsed']} / {q_summary['freeLimit']}</code> ({free_left} remaining)\n\n"
                f"Upgrade to <b>VIP Premium</b> on the website (instant automatic activation via Cashfree / Razorpay) for <b>{q_summary['dailyLimit']} files/day</b>!"
            )

    @app.on_message(filters.command("help"))
    async def cmd_help(client: Client, message: Message) -> None:
        await cmd_start(client, message)

    @app.on_message(filters.command(["commands", "cmds", "allcommands", "cmd", "command"]))
    async def cmd_commands(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text(
                "<b>Public Commands:</b>\n"
                "• <code>/start</code> — Open website link\n"
                "• <code>/myprem</code> — Check Premium &amp; video quota status\n"
                "• <code>/help</code> — Show help"
            )
        part1 = "\n".join([
            "<b>📜 ALL BOT COMMANDS (1/2) — Payments, Premium &amp; Site</b>",
            "",
            "<b>💳 Razorpay / Cashfree / UPI Auto-Checkout:</b>",
            "• <code>/setrazorpay rzp_live_xxx | KEY_SECRET</code> — Set &amp; verify Razorpay live (Private DM only)",
            "• <code>/razorpaystatus</code> — Check Razorpay LIVE/TEST status &amp; Webhook URL",
            "• <code>/setcashfree APP_ID | SECRET_KEY</code> — Set Cashfree PG v3 (Private DM only)",
            "• <code>/cashfreestatus</code> — Check Cashfree status &amp; Webhook URL",
            "• <code>/setupi yourupi@okaxis</code> — Set fallback manual UPI ID (or <code>clear</code>)",
            "• <code>/setqr https://.../qr.png</code> — Set custom QR image URL (or <code>clear</code>)",
            "",
            "<b>👑 VIP Premium &amp; Quotas (5 Free / 50 Daily):</b>",
            "• <code>/premiumon</code> / <code>/premiumoff</code> / <code>/premiumstatus</code> — Toggle Premium paywall",
            "• <code>/setfreelimit 5</code> — Set free videos limit per member",
            "• <code>/setdailylimit 50</code> — Set daily files limit for Premium (IST reset)",
            "• <code>/giveprem &lt;user_id_or_key&gt; &lt;days&gt;</code> — Grant Premium &amp; notify user",
            "• <code>/revokeprem &lt;user_id_or_key&gt;</code> — Revoke Premium immediately",
            "• <code>/checkprem &lt;user_id_or_key&gt;</code> — Check remaining Premium validity",
            "",
            "<b>🔐 Verification, Shortlink &amp; Website Lock:</b>",
            "• <code>/verifyon</code> / <code>/verifyoff</code> / <code>/verifystatus</code> — Toggle 12h shortlink gate",
            "• <code>/setshortlink https://site/api | API_KEY</code> — Set shortlink API (or <code>clear</code>)",
            "• <code>/sethowto https://youtu.be/...</code> — Set 'How to Verify' tutorial video (or <code>clear</code>)",
            "• <code>/setpass &lt;new_password&gt;</code> — Lock website &amp; logout old sessions",
            "• <code>/offpass</code> / <code>/passstatus</code> — Disable or check website password",
            "• <code>/settings</code> — View ALL live settings in one dashboard",
        ])
        part2 = "\n".join([
            "<b>📜 ALL BOT COMMANDS (2/2) — Catalog, Channels &amp; Database</b>",
            "",
            "<b>📦 Storage Channels &amp; Auto-Indexing:</b>",
            "• <code>/addstorage [channel_id_or_link]</code> — Add storage channel (or send inside channel)",
            "• <code>/removestorage &lt;channel_id&gt;</code> — Remove runtime storage channel",
            "• <code>/storagelist</code> — List all active storage channels",
            "• <code>/autoadd [all | link | id start end]</code> — Bulk index channel videos + TMDB",
            "• <code>/stopindex</code> — Stop active bulk indexing job",
            "• <code>/marknew [count]</code> — Refresh upload date to today",
            "• <code>/refreshposters</code> — Sync TMDB posters, IMDb rating &amp; cast",
            "",
            "<b>🏷️ Categories, 18+ Mode &amp; File Delete:</b>",
            "• <code>/adultmode on|off</code> — Auto-tag every new video as <b>18+</b>",
            "• <code>/defaultcat &lt;category|auto&gt;</code> — Lock default upload category",
            "• <code>/fixall18</code> — Move ALL existing videos into <b>18+</b>",
            "• <code>/setallcat &lt;category&gt;</code> — Move ALL existing videos to one category",
            "• <code>/setcat &lt;movie_key&gt; &lt;category&gt;</code> — Change single movie category",
            "• <code>/delete &lt;key|name|msgid&gt;</code> / <code>/deleteall</code> — Delete file(s) from DB/Channel",
            "",
            "<b>📢 Channels, Links, Database &amp; Members:</b>",
            "• <code>/settgchannel &lt;url|@user&gt;</code> / <code>/settgadmin &lt;@user&gt;</code> — Main TG channel &amp; support",
            "• <code>/setfeedback &lt;id&gt; | &lt;url&gt;</code> / <code>/setnotify &lt;id&gt;</code> / <code>/notifystatus</code> — 2nd channels",
            "• <code>/setinsta &lt;url|clear&gt;</code> / <code>/setwhatsapp &lt;number|clear&gt;</code> — Social/WhatsApp links",
            "• <code>/comments</code> / <code>/delcomment &lt;id|all&gt;</code> / <code>/setcomment &lt;text&gt;</code> / <code>/clearcomment</code>",
            "• <code>/setcaption &lt;text&gt;</code> / <code>/removecaption</code> / <code>/stripcaption &lt;key&gt;</code>",
            "• <code>/addsong &lt;title&gt; | &lt;mp3_url&gt;</code> / <code>/delsong &lt;id|all&gt;</code> — Music player",
            "• <code>/dbstatus</code> / <code>/setmongo &lt;uri&gt;</code> / <code>/migratefirebase</code> / <code>/setbaseurl &lt;url|clear&gt;</code>",
            "• <code>/stats</code> / <code>/broadcast &lt;text or reply&gt;</code> / <code>/admins</code> / <code>/myprem</code>",
        ])
        await message.reply_text(part1, disable_web_page_preview=True)
        await message.reply_text(part2, disable_web_page_preview=True)

    @app.on_message(filters.command(["settings", "setting", "allsettings", "config"]))
    async def cmd_settings(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        prem_on = _is_premium_enabled(settings)
        ver_on = _is_verification_enabled(settings)
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        rzp_id, rzp_sec, rzp_wh = await fb.get_razorpay_credentials(settings)
        cf_id, cf_sec, cf_env = await fb.get_cashfree_credentials(settings)
        rtdb_pass = str(settings.get("userPassword") or "").strip()
        if rtdb_pass:
            pass_state = f"ACTIVE (<code>{html.escape(rtdb_pass)}</code>)"
        elif "userPassword" in settings and settings.get("userPassword") == "":
            pass_state = "OFF"
        elif Config.SITE_ACCESS_PASSWORD:
            pass_state = "ENV FALLBACK"
        else:
            pass_state = "OFF"

        rzp_mask = f"{rzp_id[:10]}...{rzp_id[-4:]}" if len(rzp_id) > 14 else rzp_id
        cf_mask = f"{cf_id[:8]}...{cf_id[-4:]}" if len(cf_id) > 12 else cf_id
        rzp_state = f"LIVE ({html.escape(rzp_mask)})" if (rzp_id and rzp_sec) else "Not Set (/setrazorpay)"
        cf_state = f"{cf_env.upper()} ({html.escape(cf_mask)})" if (cf_id and cf_sec) else "Not Set (/setcashfree)"
        upi_val = str(settings.get("upiId") or Config.UPI_ID or "").strip() or "Not Set (/setupi)"
        qr_val = str(settings.get("paymentQrUrl") or settings.get("paymentQrImageUrl") or Config.PAYMENT_QR_IMAGE_URL or "").strip()
        base_val = str(settings.get("baseUrl") or Config.BASE_URL or "").strip() or "Not Set (/setbaseurl)"
        short_api = str(settings.get("shortlinkApiUrl") or Config.SHORTLINK_API_URL or "").strip() or "Not Set (/setshortlink)"
        tg_ch = str(settings.get("telegramChannelUrl") or Config.TELEGRAM_CHANNEL_URL or "").strip() or "Not Set"
        tg_admin = str(settings.get("adminTelegramUsername") or Config.ADMIN_TELEGRAM_USERNAME or "").strip() or "Not Set"
        fb_ch = str(settings.get("feedbackChannelId") or Config.FEEDBACK_CHANNEL_ID or "").strip() or "Not Set"
        notif_ch = str(settings.get("notificationChannelId") or Config.NOTIFICATION_CHANNEL_ID or "").strip() or "Same as Feedback/Owner"
        def_cat = str(settings.get("defaultCategory") or "").strip() or ("18+ (Adult Mode)" if settings.get("adultModeOnly") else "Auto (TMDB)")
        storages = await fb.get_storage_channels(settings)

        lines = [
            "⚙️ <b>HOT IN HOT — Full Live Settings</b>",
            "",
            f"• <b>Database:</b> <code>{html.escape(fb.db_mode.upper())}</code>",
            f"• <b>Base URL:</b> <code>{html.escape(base_val)}</code>",
            f"• <b>Site Password:</b> {pass_state}",
            f"• <b>VIP Premium:</b> <b>{'ON' if prem_on else 'OFF'}</b> (Free: <b>{free_limit}</b> | Daily: <b>{daily_limit}/day</b>)",
            f"• <b>Razorpay:</b> <b>{rzp_state}</b>{' + WH' if rzp_wh else ''}",
            f"• <b>Cashfree:</b> <b>{cf_state}</b>",
            f"• <b>Manual UPI:</b> <code>{html.escape(upi_val)}</code> | QR: {'Custom Set' if qr_val else 'Auto UPI QR'}",
            f"• <b>12h Verify:</b> <b>{'ON' if ver_on else 'OFF'}</b> | Shortlink: <code>{html.escape(short_api[:45])}</code>",
            f"• <b>Default Category:</b> <b>{html.escape(def_cat)}</b> | Auto-Caption: {'ON' if settings.get('autoCaptionEnabled', True) and settings.get('autoCaption') else 'OFF'}",
            f"• <b>Storage Channels:</b> <code>{len(storages)}</code> (<code>/storagelist</code>)",
            f"• <b>Main Channel:</b> {html.escape(tg_ch)} | Support: @{html.escape(tg_admin.lstrip('@'))}",
            f"• <b>Feedback / Notify:</b> <code>{html.escape(fb_ch)}</code> / <code>{html.escape(notif_ch)}</code>",
            "",
            "💡 Full copy-paste command list dekhne ke liye <code>/commands</code> bhejein.",
        ]
        await message.reply_text("\n".join(lines), disable_web_page_preview=True)

    @app.on_message(filters.command(["setbaseurl", "baseurl"]))
    async def cmd_setbaseurl(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            cur = str(settings.get("baseUrl") or Config.BASE_URL or "").strip() or "Not Set"
            return await message.reply_text(
                f"🌐 <b>Website Base URL:</b> <code>{html.escape(cur)}</code>\n"
                "Update: <code>/setbaseurl https://your-app.koyeb.app</code>\n"
                "Clear: <code>/setbaseurl clear</code>",
                disable_web_page_preview=True,
            )
        raw = parts[1].strip().rstrip("/")
        if raw.lower() in ("clear", "off", "remove"):
            ok = await fb.patch("settings", {"baseUrl": "", "baseUrlUpdatedAt": int(time.time() * 1000)})
            return await message.reply_text("🗑️ Saved Base URL cleared." if ok else "Failed to clear Base URL.")
        if not raw.startswith(("http://", "https://")):
            return await message.reply_text("Please enter a valid URL starting with https:// or http://")
        ok = await fb.patch("settings", {"baseUrl": raw, "baseUrlUpdatedAt": int(time.time() * 1000)})
        if ok:
            await message.reply_text(f"✅ Website Base URL updated to:\n<code>{html.escape(raw)}</code>", disable_web_page_preview=True)
        else:
            await message.reply_text("Failed to update /settings/baseUrl.")

    @app.on_message(filters.command("admins"))
    async def cmd_admins(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        admin_list = ", ".join(str(x) for x in sorted(Config.ADMIN_IDS)) or "None"
        await message.reply_text(f"<b>Authorized Admin IDs:</b>\n<code>{admin_list}</code>")

    # --- Website Password Control Commands ---
    @app.on_message(filters.command("setpass"))
    async def cmd_setpass(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return await message.reply_text("Usage: <code>/setpass &lt;new_password&gt;</code>")
        new_pass = parts[1].strip()
        ok = await fb.set_site_password(new_pass)
        if ok:
            await message.reply_text(
                f"Website password updated to <code>{html.escape(new_pass)}</code>.\n"
                "All previous visitor sessions are now locked out."
            )
        else:
            await message.reply_text("Failed to update Firebase /settings/userPassword.")

    @app.on_message(filters.command("offpass"))
    async def cmd_offpass(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        ok = await fb.clear_site_password()
        if ok:
            await message.reply_text("Website password protection disabled.")
        else:
            await message.reply_text("Failed to clear Firebase /settings/userPassword.")

    @app.on_message(filters.command("passstatus"))
    async def cmd_passstatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        rtdb_pass = str(settings.get("userPassword") or "").strip()
        if rtdb_pass:
            return await message.reply_text(
                f"Website Password Lock: <b>ACTIVE</b>\nPassword: <code>{html.escape(rtdb_pass)}</code>"
            )
        if "userPassword" in settings and settings.get("userPassword") == "":
            return await message.reply_text("Website Password Lock: <b>OFF</b>")
        if Config.SITE_ACCESS_PASSWORD:
            return await message.reply_text(
                f"Website Password Lock: <b>ENV FALLBACK</b>\nPassword: <code>{html.escape(Config.SITE_ACCESS_PASSWORD)}</code>"
            )
        await message.reply_text("Website Password Lock: <b>OFF</b>")

    # --- Premium Feature ON/OFF, Quotas, Razorpay & Verification Controls ---
    @app.on_message(filters.command(["premiumon", "onpremium", "premon"]))
    async def cmd_premiumon(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        ok = await fb.set_premium_enabled(True)
        if ok:
            settings = await fb.get_settings()
            free_limit, daily_limit = await fb.get_quota_limits(settings)
            await message.reply_text(
                "👑 <b>VIP Premium Feature is now ON!</b>\n"
                f"• Free members ko <b>{free_limit} free videos</b> milenge; uske baad automatic Cashfree / Razorpay / UPI Premium upgrade dikhega.\n"
                f"• Premium members ko roz <b>{daily_limit} files/day</b> (12:00 AM IST reset) access milega.\n"
                "• Off karne ke liye <code>/premiumoff</code> bhejein."
            )
        else:
            await message.reply_text("Failed to update /settings/premiumEnabled in database.")

    @app.on_message(filters.command(["premiumoff", "offpremium", "premoff"]))
    async def cmd_premiumoff(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        ok = await fb.set_premium_enabled(False)
        if ok:
            await message.reply_text(
                "🆓 <b>VIP Premium Feature is now OFF!</b>\n"
                "• Website aur Bot se Premium plans, Go Premium buttons, aur 5-video limit hata di gayi hai.\n"
                "• Sabhi visitors ab direct Watch/Download kar sakenge (agar <code>/verifyon</code> ON hai toh sirf 12h verify chalega).\n"
                "• Wapas ON karne ke liye <code>/premiumon</code> bhejein."
            )
        else:
            await message.reply_text("Failed to update /settings/premiumEnabled in database.")

    @app.on_message(filters.command(["premiumstatus", "premstatus"]))
    async def cmd_premiumstatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        prem_on = _is_premium_enabled(settings)
        ver_on = _is_verification_enabled(settings)
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        cf_app_id, cf_secret, cf_env = await fb.get_cashfree_credentials(settings)
        cf_state = f"LIVE ({cf_env.upper()})" if (cf_app_id and cf_secret) else "Not Set"
        rzp_key_id, rzp_secret, _ = await fb.get_razorpay_credentials(settings)
        rzp_state = "LIVE (Auto Checkout Ready)" if (rzp_key_id and rzp_secret) else "Not Set"
        await message.reply_text(
            f"👑 VIP Premium Feature: <b>{'ON' if prem_on else 'OFF'}</b>\n"
            f"🎬 Free Video Quota: <b>{free_limit} videos</b>\n"
            f"⚡ Premium Daily Limit: <b>{daily_limit} files/day</b> (IST reset)\n"
            f"💳 Cashfree Auto-Checkout: <b>{cf_state}</b>\n"
            f"💳 Razorpay Auto-Checkout: <b>{rzp_state}</b>\n"
            f"🔐 12-Hour Verification: <b>{'ON' if ver_on else 'OFF'}</b>\n\n"
            f"Toggle via <code>/premiumon</code> or <code>/premiumoff</code>."
        )

    @app.on_message(filters.command(["verifyon", "onverify"]))
    async def cmd_verifyon(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        ok = await fb.set_verification_enabled(True)
        if ok:
            await message.reply_text(
                "12-Hour Shortlink Verification is now <b>ON</b>.\n"
                "Free members will pass 12h verification before consuming their free videos; Premium members skip ads."
            )
        else:
            await message.reply_text("Failed to update /settings/verificationEnabled in database.")

    @app.on_message(filters.command(["verifyoff", "offverify"]))
    async def cmd_verifyoff(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        ok = await fb.set_verification_enabled(False)
        if ok:
            settings = await fb.get_settings()
            free_limit, daily_limit = await fb.get_quota_limits(settings)
            await message.reply_text(
                "12-Hour Shortlink Verification is now <b>OFF</b>.\n"
                f"Free members get <b>{free_limit} free videos</b> directly, then VIP Premium (<b>{daily_limit} files/day</b>)."
            )
        else:
            await message.reply_text("Failed to update /settings/verificationEnabled in database.")

    @app.on_message(filters.command("verifystatus"))
    async def cmd_verifystatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        prem_on = _is_premium_enabled(settings)
        enabled = _is_verification_enabled(settings)
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        await message.reply_text(
            f"👑 VIP Premium Feature: <b>{'ON' if prem_on else 'OFF'}</b>\n"
            f"🔐 12-Hour Shortlink Verification: <b>{'ON' if enabled else 'OFF'}</b>\n"
            f"🎬 Free Video Quota: <b>{free_limit} videos</b>\n"
            f"⚡ Premium Daily Quota: <b>{daily_limit} files/day</b>\n"
            f"♻️ Bot Auto-Delete Timer: <b>{Config.BOT_AUTO_DELETE_MINUTES} Minutes</b>"
        )

    @app.on_message(filters.command("setfreedays"))
    async def cmd_setfreedays(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        await fb.set_free_delay_days(0)
        await message.reply_text(
            "ℹ️ <b>2-din wala delay lock hata diya gaya hai.</b>\n"
            "• Ab har free user ko <b>5 free videos</b> milte hain, aur Premium lene par <b>50 files/day</b>.\n"
            "• Change karne ke liye <code>/setfreelimit &lt;count&gt;</code> ya <code>/setdailylimit &lt;count&gt;</code> use karein."
        )

    @app.on_message(filters.command(["setfreelimit", "freelimit"]))
    async def cmd_setfreelimit(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split()
        if len(parts) < 2:
            settings = await fb.get_settings()
            free_limit, _ = await fb.get_quota_limits(settings)
            return await message.reply_text(
                f"🎬 Current Free Video Limit: <b>{free_limit} videos</b>\n"
                "Usage: <code>/setfreelimit &lt;count&gt;</code> (example: <code>/setfreelimit 5</code>)"
            )
        try:
            limit_val = max(0, min(500, int(parts[1])))
        except ValueError:
            return await message.reply_text("Invalid number. Example: <code>/setfreelimit 5</code>")
        ok = await fb.set_free_video_limit(limit_val)
        if ok:
            await message.reply_text(
                f"✅ Free video quota updated to <b>{limit_val} videos</b> per free member."
            )
        else:
            await message.reply_text("Failed to update /settings/freeVideoLimit.")

    @app.on_message(filters.command(["setdailylimit", "dailylimit", "setpremlimit"]))
    async def cmd_setdailylimit(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split()
        if len(parts) < 2:
            settings = await fb.get_settings()
            _, daily_limit = await fb.get_quota_limits(settings)
            return await message.reply_text(
                f"⚡ Current Premium Daily Limit: <b>{daily_limit} files/day</b>\n"
                "Usage: <code>/setdailylimit &lt;count&gt;</code> (example: <code>/setdailylimit 50</code>)"
            )
        try:
            limit_val = max(1, min(1000, int(parts[1])))
        except ValueError:
            return await message.reply_text("Invalid number. Example: <code>/setdailylimit 50</code>")
        ok = await fb.set_premium_daily_limit(limit_val)
        if ok:
            await message.reply_text(
                f"✅ Premium daily limit updated to <b>{limit_val} files/day</b> (resets 12:00 AM IST)."
            )
        else:
            await message.reply_text("Failed to update /settings/premiumDailyLimit.")

    def _split_gateway_args(raw_text: str) -> list[str]:
        if "|" in raw_text:
            return [s.strip() for s in raw_text.split("|") if s.strip()]
        return [s.strip() for s in raw_text.split() if s.strip()]

    @app.on_message(filters.command(["setrazorpay", "razorpay"]))
    async def cmd_setrazorpay(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        if message.chat and message.chat.type.name != "PRIVATE":
            return await message.reply_text("Security: Please run <code>/setrazorpay</code> only in Bot Private DM.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            key_id, key_secret, wh_secret = await fb.get_razorpay_credentials(settings)
            masked_id = f"{key_id[:10]}...{key_id[-4:]}" if len(key_id) > 14 else (key_id or "Not Set")
            base_url = str(settings.get("baseUrl") or Config.BASE_URL or "https://your-domain").rstrip("/")
            return await message.reply_text(
                f"💳 <b>Razorpay Auto-Checkout Setup</b>\n"
                f"• <b>Status:</b> {'✅ Configured' if (key_id and key_secret) else '⚠️ Not Set'}\n"
                f"• <b>Key ID:</b> <code>{html.escape(masked_id)}</code>\n"
                f"• <b>Key Secret:</b> {'✅ Saved' if key_secret else '❌ Missing'}\n"
                f"• <b>Webhook Secret:</b> {'✅ Saved' if wh_secret else 'Optional'}\n"
                f"• <b>Webhook URL:</b> <code>{html.escape(base_url)}/api/razorpay/webhook</code>\n\n"
                "<b>Set karne ke liye Private DM mein bhejein:</b>\n"
                "<code>/setrazorpay rzp_live_xxxxx | YOUR_KEY_SECRET</code>\n"
                "(Ya space dekar: <code>/setrazorpay rzp_live_xxxxx YOUR_KEY_SECRET</code>)\n"
                "Optional webhook secret ke saath:\n"
                "<code>/setrazorpay rzp_live_xxxxx | YOUR_KEY_SECRET | YOUR_WEBHOOK_SECRET</code>\n"
                "Clear karne ke liye: <code>/setrazorpay clear</code>",
                disable_web_page_preview=True,
            )
        raw = parts[1].strip()
        if raw.lower() in ("clear", "off", "remove"):
            ok = await fb.clear_razorpay_credentials()
            return await message.reply_text("🗑️ Razorpay credentials cleared." if ok else "Failed to clear Razorpay credentials.")

        segs = _split_gateway_args(raw)
        if len(segs) < 2:
            return await message.reply_text(
                "Usage: <code>/setrazorpay rzp_live_xxxxx | YOUR_KEY_SECRET</code>\n"
                "(Key ID aur Key Secret dono saath mein bhejein — <code>|</code> ya space se alag karke.)"
            )
        key_id = segs[0]
        key_secret = segs[1]
        wh_secret = segs[2] if len(segs) > 2 else ""
        if not key_id.startswith("rzp_") or len(key_secret) < 8:
            return await message.reply_text(
                "Invalid Razorpay credentials. Key ID must start with <code>rzp_live_</code> or <code>rzp_test_</code> aur Key Secret 8+ chars ka hona chahiye."
            )
        try:
            await message.delete()
        except Exception:
            pass

        # Live-verify Razorpay API keys before activating
        verify_note = ""
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                async with session.get(
                    "https://api.razorpay.com/v1/orders?count=1",
                    auth=aiohttp.BasicAuth(key_id, key_secret),
                ) as resp:
                    if resp.status == 401:
                        return await message.reply_text(
                            "❌ <b>Razorpay Key ID ya Key Secret galat hai (401 Unauthorized)!</b>\n"
                            "• Message security ke liye delete kar diya gaya hai.\n"
                            "• Razorpay Dashboard → Account &amp; Settings → API Keys se valid Key ID aur Key Secret copy karke dubara <code>/setrazorpay</code> bhejein."
                        )
                    if resp.status == 200:
                        verify_note = " (Live API Verified ✅)"
        except Exception:
            verify_note = " (Saved)"

        ok = await fb.set_razorpay_credentials(key_id, key_secret, wh_secret)
        if ok:
            mode_lbl = "LIVE" if key_id.startswith("rzp_live_") else "TEST"
            masked = f"{key_id[:10]}...{key_id[-4:]}" if len(key_id) > 14 else key_id
            settings = await fb.get_settings()
            base_url = str(settings.get("baseUrl") or Config.BASE_URL or "https://your-domain").rstrip("/")
            await message.reply_text(
                f"✅ <b>Razorpay {mode_lbl} Auto-Checkout Activated!{verify_note}</b>\n"
                f"• <b>Key ID:</b> <code>{html.escape(masked)}</code>\n"
                f"• <b>Security:</b> Secret message auto-deleted &amp; Key Secret server-side save ho gaya.\n"
                f"• Ab website pe <b>Go Premium</b> dabane par Razorpay Checkout open hoga aur payment hote hi Premium <b>automatically active</b> ho jayega!\n\n"
                f"Optional Webhook URL (Razorpay Dashboard -> Webhooks): <code>{html.escape(base_url)}/api/razorpay/webhook</code>",
                disable_web_page_preview=True,
            )
        else:
            await message.reply_text("Failed to save Razorpay credentials.")

    @app.on_message(filters.command("razorpaystatus"))
    async def cmd_razorpaystatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        key_id, key_secret, wh_secret = await fb.get_razorpay_credentials(settings)
        if key_id and key_secret:
            mode_lbl = "LIVE" if key_id.startswith("rzp_live_") else "TEST"
            masked = f"{key_id[:10]}...{key_id[-4:]}" if len(key_id) > 14 else key_id
            base_url = str(settings.get("baseUrl") or Config.BASE_URL or "https://your-domain").rstrip("/")
            live_check = "Checking..."
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
                    async with session.get(
                        "https://api.razorpay.com/v1/orders?count=1",
                        auth=aiohttp.BasicAuth(key_id, key_secret),
                    ) as resp:
                        if resp.status == 200:
                            live_check = "✅ Verified with Razorpay API"
                        elif resp.status == 401:
                            live_check = "❌ Invalid Keys (401 Unauthorized — update /setrazorpay)"
                        else:
                            live_check = f"⚠️ Razorpay HTTP {resp.status}"
            except Exception:
                live_check = "⚠️ Could not reach api.razorpay.com"
            await message.reply_text(
                f"💳 <b>Razorpay Status: {mode_lbl} (ACTIVE)</b>\n"
                f"• <b>Key ID:</b> <code>{html.escape(masked)}</code>\n"
                f"• <b>API Auth Check:</b> {html.escape(live_check)}\n"
                f"• <b>Webhook Secret:</b> {'✅ Configured' if wh_secret else 'Not Set (signature verify active)'}\n"
                f"• <b>Webhook URL:</b> <code>{html.escape(base_url)}/api/razorpay/webhook</code>",
                disable_web_page_preview=True,
            )
        else:
            await message.reply_text(
                "⚠️ <b>Razorpay Not Configured</b>\n"
                "Bot Private DM mein bhejein: <code>/setrazorpay rzp_live_xxx | YOUR_KEY_SECRET</code>\n"
                "Ya Koyeb Env Vars mein <code>RAZORPAY_KEY_ID</code> aur <code>RAZORPAY_KEY_SECRET</code> add karein."
            )

    @app.on_message(filters.command(["setcashfree", "cashfree"]))
    async def cmd_setcashfree(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        if message.chat and message.chat.type.name != "PRIVATE":
            return await message.reply_text("Security: Please run <code>/setcashfree</code> only in Bot Private DM.")
        parts = (message.text or "").split(maxsplit=1)
        settings = await fb.get_settings()
        base_url = str(settings.get("baseUrl") or Config.BASE_URL or "https://your-domain").rstrip("/")
        if len(parts) < 2 or not parts[1].strip():
            app_id, secret_key, env_mode = await fb.get_cashfree_credentials(settings)
            masked_id = f"{app_id[:8]}...{app_id[-4:]}" if len(app_id) > 12 else (app_id or "Not Set")
            return await message.reply_text(
                f"💳 <b>Cashfree Payments Auto-Checkout Setup</b>\n"
                f"• <b>Status:</b> {'✅ Configured' if (app_id and secret_key) else '⚠️ Not Set'}\n"
                f"• <b>Environment:</b> <code>{html.escape(env_mode.upper())}</code>\n"
                f"• <b>App ID:</b> <code>{html.escape(masked_id)}</code>\n"
                f"• <b>Secret Key:</b> {'✅ Saved' if secret_key else '❌ Missing'}\n"
                f"• <b>Webhook URL:</b> <code>{html.escape(base_url)}/api/cashfree/webhook</code>\n\n"
                "<b>Set karne ke liye Private DM mein bhejein:</b>\n"
                "<code>/setcashfree YOUR_APP_ID | YOUR_SECRET_KEY</code>\n"
                "Test/Sandbox mode ke liye:\n"
                "<code>/setcashfree YOUR_APP_ID | YOUR_SECRET_KEY | sandbox</code>\n"
                "Clear karne ke liye: <code>/setcashfree clear</code>",
                disable_web_page_preview=True,
            )
        raw = parts[1].strip()
        if raw.lower() in ("clear", "off", "remove"):
            ok = await fb.clear_cashfree_credentials()
            return await message.reply_text(
                "🗑️ Cashfree credentials cleared." if ok else "Failed to clear Cashfree credentials."
            )
        segs = _split_gateway_args(raw)
        if len(segs) < 2:
            return await message.reply_text(
                "Usage: <code>/setcashfree YOUR_APP_ID | YOUR_SECRET_KEY</code>\n"
                "(App ID aur Secret Key dono saath mein bhejein — <code>|</code> ya space se alag karke.)"
            )
        app_id = segs[0]
        secret_key = segs[1]
        env_arg = segs[2].lower() if len(segs) > 2 else ""
        if len(app_id) < 6 or len(secret_key) < 10:
            return await message.reply_text(
                "Invalid Cashfree credentials. Cashfree Merchant Dashboard -> Payment Gateway -> Developers -> API Keys se App ID aur Secret Key copy karein."
            )
        env_mode = "sandbox" if env_arg in ("sandbox", "test") else ("production" if env_arg in ("prod", "production", "live") else "")
        try:
            await message.delete()
        except Exception:
            pass
        ok = await fb.set_cashfree_credentials(app_id, secret_key, env_mode)
        if ok:
            _, _, active_env = await fb.get_cashfree_credentials()
            mode_lbl = "SANDBOX (TEST)" if active_env == "sandbox" else "PRODUCTION (LIVE)"
            masked = f"{app_id[:8]}...{app_id[-4:]}" if len(app_id) > 12 else app_id
            await message.reply_text(
                f"✅ <b>Cashfree {mode_lbl} Auto-Checkout Activated!</b>\n"
                f"• <b>App ID:</b> <code>{html.escape(masked)}</code>\n"
                f"• <b>Security:</b> Secret message auto-deleted &amp; Secret Key server-side save ho gaya.\n"
                f"• Ab website pe <b>Go Premium</b> dabane par Cashfree Checkout open hoga aur payment hote hi Premium <b>automatically active</b> ho jayega!\n\n"
                f"Webhook URL (Cashfree Dashboard -> Developers -> Webhooks): <code>{html.escape(base_url)}/api/cashfree/webhook</code>",
                disable_web_page_preview=True,
            )
        else:
            await message.reply_text("Failed to save Cashfree credentials.")

    @app.on_message(filters.command("cashfreestatus"))
    async def cmd_cashfreestatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        app_id, secret_key, env_mode = await fb.get_cashfree_credentials(settings)
        base_url = str(settings.get("baseUrl") or Config.BASE_URL or "https://your-domain").rstrip("/")
        if app_id and secret_key:
            mode_lbl = "SANDBOX (TEST)" if env_mode == "sandbox" else "PRODUCTION (LIVE)"
            masked = f"{app_id[:8]}...{app_id[-4:]}" if len(app_id) > 12 else app_id
            await message.reply_text(
                f"💳 <b>Cashfree Status: {mode_lbl} (ACTIVE)</b>\n"
                f"• <b>App ID:</b> <code>{html.escape(masked)}</code>\n"
                f"• <b>Secret Key:</b> ✅ Configured (hidden)\n"
                f"• <b>Webhook URL:</b> <code>{html.escape(base_url)}/api/cashfree/webhook</code>",
                disable_web_page_preview=True,
            )
        else:
            await message.reply_text(
                "⚠️ <b>Cashfree Not Configured</b>\n"
                "Bot Private DM mein bhejein: <code>/setcashfree YOUR_APP_ID | YOUR_SECRET_KEY</code>\n"
                "Ya Koyeb Env Vars mein <code>CASHFREE_APP_ID</code>, <code>CASHFREE_SECRET_KEY</code>, aur <code>CASHFREE_ENV=production</code> add karein."
            )

    @app.on_message(filters.command("setcat"))
    async def cmd_setcat(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=2)
        if len(parts) < 3 or not parts[1].strip() or not parts[2].strip():
            return await message.reply_text(
                "Usage: <code>/setcat &lt;firebase_movie_key&gt; &lt;category&gt;</code>\n"
                "Example: <code>/setcat -P7QF8sAsm1hErHnmNJB South</code>"
            )
        movie_key = parts[1].strip()
        category = parts[2].strip()
        ok = await fb.set_movie_category(movie_key, category)
        if ok:
            normalized = fb.normalize_category_name(category)
            await message.reply_text(
                f"Updated category for <code>{html.escape(movie_key)}</code> to <b>{html.escape(normalized)}</b>."
            )
        else:
            await message.reply_text(f"Movie key <code>{html.escape(movie_key)}</code> not found.")

    @app.on_message(filters.command(["defaultcat", "setdefcat", "defaultcategory"]))
    async def cmd_defaultcat(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            cur = str(settings.get("defaultCategory") or "").strip() or "Auto (TMDB / Keywords)"
            return await message.reply_text(
                f"📂 <b>Default Upload Category:</b> <b>{html.escape(cur)}</b>\n\n"
                "• Sabhi nayi videos ko automatically 18+ me daalne ke liye:\n"
                "<code>/defaultcat 18+</code> (ya <code>/adultmode on</code>)\n"
                "• Wapas auto-detect karne ke liye:\n"
                "<code>/defaultcat auto</code>"
            )
        raw_cat = parts[1].strip()
        ok = await fb.set_default_category(raw_cat)
        if not ok:
            return await message.reply_text("Failed to update /settings/defaultCategory.")
        if raw_cat.lower() in ("auto", "off", "none", "clear"):
            await message.reply_text(
                "✅ Default Category reset to <b>Auto (TMDB / Keywords)</b>.\n"
                "Ab nayi files apni language/TMDB ke hisaab se categorize hongi."
            )
        else:
            clean_cat = fb.normalize_category_name(raw_cat)
            await message.reply_text(
                f"✅ Default Upload Category set to <b>{html.escape(clean_cat)}</b>!\n\n"
                f"• Ab koi bhi nayi upload ya <code>/autoadd</code> file seedha <b>{html.escape(clean_cat)}</b> mein jayegi.\n"
                f"• Purani saari videos ko bhi <b>{html.escape(clean_cat)}</b> mein move karne ke liye bhejein:\n"
                f"<code>/setallcat {html.escape(clean_cat)}</code>"
            )

    @app.on_message(filters.command(["adultmode", "only18"]))
    async def cmd_adultmode(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            cur = str(settings.get("defaultCategory") or "").strip()
            is_on = cur == "18+"
            return await message.reply_text(
                f"🔞 <b>18+ Only Mode:</b> <b>{'ON' if is_on else 'OFF'}</b>\n\n"
                "• ON karne ke liye: <code>/adultmode on</code>\n"
                "• OFF karne ke liye: <code>/adultmode off</code>\n"
                "• Purani sabhi videos ko 18+ karne ke liye: <code>/fixall18</code>"
            )
        mode = parts[1].strip().lower()
        if mode in ("on", "1", "true", "enable", "yes"):
            ok = await fb.set_default_category("18+")
            if ok:
                await message.reply_text(
                    "🔞 <b>18+ Auto-Category Mode is now ON!</b>\n\n"
                    "• Ab se jitni bhi nayi videos channel mein daloge ya <code>/autoadd</code> karoge, sab automatically <b>18+</b> category mein add hongi.\n"
                    "• Jo purani videos <i>Bollywood / Anime</i> mein chali gayi hain, unhe ek baar mein <b>18+</b> karne ke liye abhi bhejein: <code>/fixall18</code>"
                )
            else:
                await message.reply_text("Failed to enable 18+ mode in Firebase.")
        elif mode in ("off", "0", "false", "disable", "no", "auto"):
            ok = await fb.set_default_category("auto")
            if ok:
                await message.reply_text(
                    "✅ <b>18+ Auto-Category Mode is now OFF.</b>\n"
                    "Auto category detection (Bollywood, Hollywood, South, 18+, etc.) restored."
                )
            else:
                await message.reply_text("Failed to disable 18+ mode in Firebase.")
        else:
            await message.reply_text("Usage: <code>/adultmode on</code> or <code>/adultmode off</code>")

    @app.on_message(filters.command(["setallcat", "changeallcat"]))
    async def cmd_setallcat(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return await message.reply_text(
                "Usage: <code>/setallcat &lt;category&gt;</code>\n"
                "Example: <code>/setallcat 18+</code>"
            )
        target_cat = fb.normalize_category_name(parts[1].strip())
        status_msg = await message.reply_text(
            f"⏳ Sabhi existing videos ko <b>{html.escape(target_cat)}</b> category mein shift kar rahe hain..."
        )
        updated = await fb.set_all_movies_category(target_cat)
        if updated == 0:
            return await status_msg.edit_text("No movies found in Firebase <code>/movies</code>.")
        await status_msg.edit_text(
            f"✅ <b>Done!</b> Updated <b>{updated}</b> files to <b>{html.escape(target_cat)}</b>!\n\n"
            f"• Website refresh karte hi drawer mein purani empty categories hat kar <b>{html.escape(target_cat)} ({updated})</b> dikhega.\n"
            f"• Aage ki nayi files ke liye <code>/defaultcat {html.escape(target_cat)}</code> use karein."
        )

    @app.on_message(filters.command(["fixall18", "all18", "makeall18"]))
    async def cmd_fixall18(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        status_msg = await message.reply_text(
            "🔞 Sabhi existing videos ko <b>18+</b> mein convert aur <b>18+ Mode ON</b> kar rahe hain..."
        )
        await fb.set_default_category("18+")
        updated = await fb.set_all_movies_category("18+")
        if updated == 0:
            return await status_msg.edit_text(
                "🔞 <b>18+ Mode ON</b> ho gaya!\n"
                "(Firebase <code>/movies</code> mein abhi koi purani file nahi mili; nayi uploads seedha 18+ mein aayengi.)"
            )
        await status_msg.edit_text(
            f"🔞 <b>All Done!</b>\n\n"
            f"• Purani <b>{updated}</b> videos ab <b>18+ (Adult++)</b> category mein shift ho gayi hain.\n"
            f"• <b>18+ Mode ON</b> ho gaya — ab har nayi upload &amp; <code>/autoadd</code> video automatically <b>18+</b> mein add hogi!\n"
            f"• Website reload karke check karein (<code>Bollywood / Anime</code> apne aap hat jayenge)."
        )

    # --- File Delete & All Delete Commands ---
    def _build_delete_confirm_markup(movie_key: str) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("🗑️ Delete (DB Only)", callback_data=f"del_one_db:{movie_key}"),
                    InlineKeyboardButton("🔥 Delete (DB + Channel)", callback_data=f"del_one_both:{movie_key}"),
                ],
                [InlineKeyboardButton("❌ Cancel", callback_data="del_cancel")],
            ]
        )

    @app.on_message(filters.command(["delete", "del", "delfile", "deletefile"]))
    async def cmd_delete(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        query = parts[1].strip() if len(parts) > 1 else ""

        if not query:
            all_movies = await fb.get_all_movies()
            if not all_movies:
                return await message.reply_text("Catalog is currently empty.")
            recent = sorted(
                all_movies.items(),
                key=lambda pair: int(pair[1].get("createdAt") or 0),
                reverse=True,
            )[:6]
            buttons = []
            lines = [
                "<b>Delete a File</b>",
                "Send <code>/delete &lt;firebase_key | movie_name | message_id&gt;</code>",
                "",
                "<b>Recent Files (tap to delete):</b>",
            ]
            for idx, (k, item) in enumerate(recent, start=1):
                title = str(item.get("title") or item.get("file_name") or "Untitled")
                qual = str(item.get("quality") or "HD")
                lines.append(f"{idx}. <b>{html.escape(title)}</b> ({html.escape(qual)}) — <code>{html.escape(k)}</code>")
                buttons.append(
                    [InlineKeyboardButton(f"🗑️ {title[:26]} ({qual})", callback_data=f"del_pick:{k}")]
                )
            buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="del_cancel")])
            return await message.reply_text(
                "\n".join(lines),
                reply_markup=InlineKeyboardMarkup(buttons),
            )

        exact = await fb.get_movie(query)
        if exact:
            title = str(exact.get("title") or exact.get("file_name") or "Untitled")
            qual = str(exact.get("quality") or "HD")
            return await message.reply_text(
                f"<b>Confirm File Delete</b>\n\n"
                f"🎬 <b>Title:</b> {html.escape(title)} ({html.escape(qual)})\n"
                f"🔑 <b>Firebase Key:</b> <code>{html.escape(query)}</code>",
                reply_markup=_build_delete_confirm_markup(query),
            )

        matches = await fb.find_movies(query)
        if not matches:
            return await message.reply_text(f"No matching file found for <code>{html.escape(query)}</code>.")

        if len(matches) == 1:
            mkey, mitem = matches[0]
            title = str(mitem.get("title") or mitem.get("file_name") or "Untitled")
            qual = str(mitem.get("quality") or "HD")
            return await message.reply_text(
                f"<b>Confirm File Delete</b>\n\n"
                f"🎬 <b>Title:</b> {html.escape(title)} ({html.escape(qual)})\n"
                f"🔑 <b>Firebase Key:</b> <code>{html.escape(mkey)}</code>",
                reply_markup=_build_delete_confirm_markup(mkey),
            )

        buttons = []
        lines = [f"<b>Found {len(matches)} matching files</b> (tap one to delete):"]
        for idx, (k, item) in enumerate(matches[:8], start=1):
            title = str(item.get("title") or item.get("file_name") or "Untitled")
            qual = str(item.get("quality") or "HD")
            lines.append(f"{idx}. <b>{html.escape(title)}</b> ({html.escape(qual)}) — <code>{html.escape(k)}</code>")
            buttons.append([InlineKeyboardButton(f"🗑️ {title[:26]} ({qual})", callback_data=f"del_pick:{k}")])
        buttons.append([InlineKeyboardButton("❌ Cancel", callback_data="del_cancel")])
        await message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))

    @app.on_message(filters.command(["deleteall", "delall", "clearmovies", "wipeall"]))
    async def cmd_deleteall(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        all_movies = await fb.get_all_movies()
        if not all_movies:
            return await message.reply_text("Firebase <code>/movies</code> catalog is already empty.")
        markup = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton(f"⚠️ Delete All {len(all_movies)} Files (DB Only)", callback_data="del_all_db")],
                [InlineKeyboardButton(f"🔥 Delete All {len(all_movies)} (DB + Channel)", callback_data="del_all_both")],
                [InlineKeyboardButton("❌ Cancel", callback_data="del_cancel")],
            ]
        )
        await message.reply_text(
            f"<b>WARNING: Delete All Catalog Files</b>\n\n"
            f"Total indexed files in Firebase: <b>{len(all_movies)}</b>\n"
            f"Premium users &amp; bot settings will NOT be affected.\n\n"
            f"Choose an action below:",
            reply_markup=markup,
        )

    # --- Premium Membership Commands ---
    @app.on_message(filters.command(["giveprem", "approvepremium"]))
    async def cmd_giveprem(client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split()
        if len(parts) < 3:
            return await message.reply_text("Usage: <code>/giveprem &lt;user_id_or_key&gt; &lt;days&gt;</code>")
        raw_key = parts[1].strip()
        user_key = raw_key if raw_key.isdigit() else raw_key.lower()
        try:
            days = max(1, min(365, int(parts[2])))
        except ValueError:
            return await message.reply_text("Invalid days number.")

        exp_ms = await fb.approve_premium(user_key, days)
        exp_str = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(exp_ms / 1000))
        await message.reply_text(
            f"Premium activated for <code>{html.escape(user_key)}</code> ({days} days).\n"
            f"Saved at <code>/premium_users/{html.escape(user_key)}</code>\n"
            f"Expires: <code>{exp_str}</code>"
        )
        await _notify_user_dm(
            client,
            user_key,
            f"<b>HOT IN HOT Premium Activated!</b>\n"
            f"Duration: <b>{days} Days</b>\n"
            f"Expires: <code>{exp_str}</code>\n\n"
            f"Enjoy direct ad-free Watch &amp; Download on our website!",
        )

    @app.on_message(filters.command(["revokeprem", "revokepremium"]))
    async def cmd_revokeprem(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split()
        if len(parts) < 2:
            return await message.reply_text("Usage: <code>/revokeprem &lt;user_id_or_key&gt;</code>")
        raw_key = parts[1].strip()
        user_key = raw_key if raw_key.isdigit() else raw_key.lower()
        await fb.revoke_premium(user_key)
        await message.reply_text(f"Premium access removed for <code>{html.escape(user_key)}</code>.")

    @app.on_message(filters.command("checkprem"))
    async def cmd_checkprem(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split()
        if len(parts) < 2:
            return await message.reply_text("Usage: <code>/checkprem &lt;user_id_or_key&gt;</code>")
        raw_key = parts[1].strip()
        user_key = raw_key if raw_key.isdigit() else raw_key.lower()
        status = await fb.check_premium(user_key)
        if status["active"]:
            rem = format_remaining_duration(status["remainingMs"])
            exp_str = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(status["expiresAt"] / 1000))
            await message.reply_text(
                f"User <code>{html.escape(user_key)}</code>: <b>ACTIVE</b>\n"
                f"Plan: {html.escape(str(status['planLabel']))}\n"
                f"Remaining: <code>{rem}</code>\n"
                f"Expires: <code>{exp_str}</code>"
            )
        else:
            await message.reply_text(f"User <code>{html.escape(user_key)}</code>: <b>Expired</b>")

    # --- Auto-Caption Commands ---
    @app.on_message(filters.command("setcaption"))
    async def cmd_setcaption(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return await message.reply_text("Usage: <code>/setcaption &lt;caption text&gt;</code>")
        caption_text = parts[1].strip()
        ok = await fb.set_auto_caption(caption_text)
        if ok:
            await message.reply_text(
                f"Auto-caption enabled in Firebase <code>/settings/autoCaption</code>:\n\n{html.escape(caption_text)}"
            )
        else:
            await message.reply_text("Failed to update /settings/autoCaption.")

    @app.on_message(filters.command("removecaption"))
    async def cmd_removecaption(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        ok = await fb.clear_auto_caption()
        if ok:
            await message.reply_text("Auto-caption cleared &amp; disabled. New uploads will not get extra captions.")
        else:
            await message.reply_text("Failed to clear /settings/autoCaption.")

    @app.on_message(filters.command("stripcaption"))
    async def cmd_stripcaption(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return await message.reply_text("Usage: <code>/stripcaption &lt;firebase_movie_key&gt;</code>")
        movie_key = parts[1].strip()
        ok = await fb.strip_movie_caption(movie_key)
        if ok:
            await message.reply_text(f"Stripped appended caption from <code>/movies/{html.escape(movie_key)}</code>.")
        else:
            await message.reply_text(f"Movie key <code>{html.escape(movie_key)}</code> not found.")

    @app.on_message(filters.command("addsong"))
    async def cmd_addsong(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        raw = (message.text or "").split(maxsplit=1)
        if len(raw) < 2 or "|" not in raw[1]:
            return await message.reply_text("Usage: <code>/addsong Track Title | https://example.com/song.mp3</code>")
        title_part, url_part = [p.strip() for p in raw[1].split("|", 1)]
        if not title_part or not url_part.startswith(("http://", "https://")):
            return await message.reply_text("Please provide a valid track title and http/https MP3 URL.")
        await fb.post("settings/userSongs", {"title": title_part, "url": url_part, "artist": "HOT IN HOT"})
        await message.reply_text(f"Added soundtrack: <b>{html.escape(title_part)}</b>")

    @app.on_message(filters.command(["setupi", "upi"]))
    async def cmd_setupi(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr_upi = str(settings.get("upiId") or Config.UPI_ID or "Not set")
            return await message.reply_text(
                f"<b>Current UPI ID:</b> <code>{html.escape(curr_upi)}</code>\n\n"
                f"Update karne ke liye bhejein:\n<code>/setupi yourname@upi</code>\n"
                f"Clear karne ke liye: <code>/setupi clear</code>"
            )
        val = parts[1].strip()
        if val.lower() in ("clear", "off", "remove"):
            ok = await fb.patch("settings", {"upiId": "", "upiManual": True})
            return await message.reply_text("UPI ID cleared." if ok else "Failed to update Firebase.")
        if "@" not in val or len(val) < 5:
            return await message.reply_text("Invalid UPI ID format. Example: <code>/setupi hotinhot@ybl</code>")
        ok = await fb.patch("settings", {"upiId": val, "upiManual": True})
        if ok:
            await message.reply_text(
                f"✅ Website UPI ID &amp; QR updated to <code>{html.escape(val)}</code>!\n"
                "Ab Premium Plans modal mein QR code automatic dikhega."
            )
        else:
            await message.reply_text("Failed to update /settings/upiId in Firebase.")

    @app.on_message(filters.command(["setqr", "qr"]))
    async def cmd_setqr(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr_qr = str(settings.get("paymentQrUrl") or Config.PAYMENT_QR_IMAGE_URL or "Auto-generated from UPI ID")
            return await message.reply_text(
                f"<b>Current Payment QR URL:</b> <code>{html.escape(curr_qr)}</code>\n\n"
                f"Custom QR link set karne ke liye:\n<code>/setqr https://example.com/my-qr.png</code>\n"
                f"Auto QR use karne ke liye: <code>/setqr clear</code>"
            )
        val = parts[1].strip()
        if val.lower() in ("clear", "off", "remove", "auto"):
            ok = await fb.patch("settings", {"paymentQrUrl": "", "qrManual": True})
            return await message.reply_text(
                "Custom QR cleared. Website will auto-generate QR from your UPI ID." if ok else "Failed to update Firebase."
            )
        if not (val.startswith(("http://", "https://")) or val.lower().startswith("upi://")):
            return await message.reply_text(
                "Please provide a valid <code>https://...</code> QR image URL or <code>upi://pay?...</code> link."
            )
        ok = await fb.patch("settings", {"paymentQrUrl": val, "qrManual": True})
        if ok:
            await message.reply_text(f"✅ Custom Payment QR updated:\n<code>{html.escape(val)}</code>")
        else:
            await message.reply_text("Failed to update /settings/paymentQrUrl in Firebase.")

    @app.on_message(filters.command(["setinsta", "setinstagram", "insta"]))
    async def cmd_setinsta(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr_insta = str(settings.get("instagramUrl") or Config.INSTAGRAM_URL or "Not set")
            return await message.reply_text(
                f"<b>Current Instagram Link:</b> <code>{html.escape(curr_insta)}</code>\n\n"
                f"Set karne ke liye bhejein:\n<code>/setinsta https://instagram.com/yourpage</code>\n"
                f"Hatane ke liye: <code>/setinsta clear</code>",
                disable_web_page_preview=True,
            )
        val = parts[1].strip()
        if val.lower() in ("clear", "off", "remove"):
            ok = await fb.patch("settings", {"instagramUrl": "", "instaManual": True})
            return await message.reply_text("Instagram link cleared." if ok else "Failed to update Firebase.")
        if not val.startswith(("http://", "https://")):
            return await message.reply_text("Please send a valid <code>https://instagram.com/...</code> link.")
        ok = await fb.patch("settings", {"instagramUrl": val, "instaManual": True})
        if ok:
            await message.reply_text(
                f"✅ <b>Instagram Link Updated!</b>\n<code>{html.escape(val)}</code>\n\n"
                "Wrong password daalne par Telegram button ke niche yeh Instagram button dikhega.",
                disable_web_page_preview=True,
            )
        else:
            await message.reply_text("Failed to save instagramUrl in database.")

    # --- MongoDB, Comment Management & Full Website Settings via Bot ---
    @app.on_message(filters.command(["dbstatus", "db", "mongodb"]))
    async def cmd_dbstatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        stats = await fb.get_db_stats()
        if stats.get("mode") == "mongodb":
            counts = stats.get("counts") or {}
            env_permanent = "✅ Permanent (MONGODB_URI Env Var set)" if Config.MONGODB_URI else "⚠️ Runtime only (Restart ke baad reset hoga — Koyeb Env Var mein MONGODB_URI add karein)"
            await message.reply_text(
                f"🟢 <b>Database Status: MongoDB Active</b>\n"
                f"• <b>Database Name:</b> <code>{html.escape(str(stats.get('dbName', 'hotinhot')))}</code>\n"
                f"• <b>URI:</b> <code>{html.escape(str(stats.get('uriMasked', '')))}</code>\n"
                f"• <b>Persistence:</b> {env_permanent}\n\n"
                f"<b>Stored Records:</b>\n"
                f"• Movies: <b>{counts.get('movies', 0)}</b>\n"
                f"• Categories: <b>{counts.get('categories', 0)}</b>\n"
                f"• Website Users: <b>{counts.get('users', 0)}</b>\n"
                f"• Premium Users: <b>{counts.get('premium_users', 0)}</b>\n"
                f"• Bot Subscribers: <b>{counts.get('bot_users', 0)}</b>\n"
                f"• Comments: <b>{counts.get('comments', 0)}</b>"
            )
        else:
            await message.reply_text(
                f"🟡 <b>Database Status: Firebase RTDB</b>\n"
                f"• <b>URL:</b> <code>{html.escape(str(stats.get('firebaseUrl', '')))}</code>\n\n"
                "MongoDB switch karne ke liye:\n"
                "1️⃣ Koyeb Environment Variables mein <code>MONGODB_URI</code> add karein (permanent)\n"
                "2️⃣ Ya abhi test/connect karne ke liye DM mein bhejein: <code>/setmongo mongodb+srv://...</code>"
            )

    @app.on_message(filters.command(["setmongo", "setmongodb"]))
    async def cmd_setmongo(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        if message.chat and message.chat.type.name != "PRIVATE":
            return await message.reply_text("Security: Please run <code>/setmongo</code> only in Bot Private DM.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            return await message.reply_text(
                "Usage: <code>/setmongo mongodb+srv://user:pass@cluster.mongodb.net/?retryWrites=true&amp;w=majority</code>\n\n"
                "Optional DB name: <code>/setmongo mongodb+srv://... | hotinhot</code>"
            )
        raw = parts[1].strip()
        if "|" in raw:
            uri_part, db_name_part = [p.strip() for p in raw.split("|", 1)]
        else:
            uri_part, db_name_part = raw, Config.MONGODB_DB_NAME
        if not uri_part.startswith(("mongodb://", "mongodb+srv://")):
            return await message.reply_text("Invalid URL. MongoDB URL must start with <code>mongodb://</code> or <code>mongodb+srv://</code>.")
        try:
            await message.delete()
        except Exception:
            pass
        wait_msg = await message.reply_text("🔄 Connecting &amp; testing MongoDB...")
        ok, info = await fb.switch_to_mongo(uri_part, db_name_part)
        if ok:
            await wait_msg.edit_text(
                f"✅ <b>MongoDB Connected Live!</b>\n"
                f"• <b>Cluster:</b> <code>{html.escape(info)}</code>\n"
                f"• <b>Database:</b> <code>{html.escape(db_name_part or Config.MONGODB_DB_NAME)}</code>\n\n"
                "📌 <b>Important:</b> Koyeb restart hone par yeh connection bana rahe, iske liye Koyeb Environment Variables mein <code>MONGODB_URI</code> jarur save karein.\n"
                "📦 Purane Firebase data ko MongoDB mein copy karne ke liye chalayein: <code>/migratefirebase</code>"
            )
        else:
            await wait_msg.edit_text(f"❌ MongoDB connection failed:\n<code>{html.escape(info[:300])}</code>")

    @app.on_message(filters.command(["migratefirebase", "importfirebase"]))
    async def cmd_migratefirebase(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        if fb.db_mode != "mongodb":
            return await message.reply_text(
                "Pehle MongoDB connect karein (Koyeb mein <code>MONGODB_URI</code> set karein ya DM mein <code>/setmongo ...</code> bhejein), phir <code>/migratefirebase</code> chalayein."
            )
        parts = (message.text or "").split(maxsplit=1)
        src_url = parts[1].strip() if len(parts) > 1 and parts[1].strip() else Config.FIREBASE_DB_URL
        status_msg = await message.reply_text(
            f"📦 Migrating all Firebase data from <code>{html.escape(src_url)}</code> to MongoDB... Please wait."
        )
        try:
            stats = await fb.migrate_from_firebase(src_url, Config.FIREBASE_DATABASE_SECRET)
            summary = "\n".join(f"• <b>{k}:</b> {v}" for k, v in stats.items())
            await status_msg.edit_text(f"✅ <b>Firebase -> MongoDB Migration Complete!</b>\n\n{summary}")
        except Exception as exc:
            await status_msg.edit_text(f"❌ Migration failed:\n<code>{html.escape(str(exc)[:300])}</code>")

    @app.on_message(filters.command(["comments", "listcomments", "viewcomments"]))
    async def cmd_comments(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        entries = await fb.get_recent_comments(limit=12)
        if not entries:
            return await message.reply_text("Abhi koi website comments ya movie requests saved nahi hain.")
        lines = ["💬 <b>Recent Website Comments &amp; Movie Requests:</b>", ""]
        for idx, (cid, c) in enumerate(entries, start=1):
            cname = str(c.get("name") or "Guest")
            ctext = str(c.get("comment") or "")[:160]
            ts = int(c.get("createdAt") or 0)
            ts_str = time.strftime("%d %b %H:%M", time.gmtime(ts / 1000)) if ts else "-"
            lines.append(
                f"{idx}. <b>{html.escape(cname)}</b> ({ts_str} UTC)\n"
                f"   ID: <code>{html.escape(cid)}</code>\n"
                f"   {html.escape(ctext)}"
            )
        lines.append("")
        lines.append("Delete karne ke liye: <code>/delcomment &lt;id&gt;</code> ya <code>/delcomment all</code>")
        await message.reply_text("\n".join(lines)[:4050], disable_web_page_preview=True)

    @app.on_message(filters.command(["delcomment", "deletecomment", "clearcomments"]))
    async def cmd_delcomment(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        cmd_word = (message.text or "").split()[0].lstrip("/").lower()
        parts = (message.text or "").split(maxsplit=1)
        arg = parts[1].strip() if len(parts) > 1 else ("all" if cmd_word == "clearcomments" else "")
        if not arg:
            return await message.reply_text("Usage: <code>/delcomment &lt;comment_id&gt;</code> ya <code>/delcomment all</code>")
        if arg.lower() == "all":
            ok = await fb.clear_comments()
            return await message.reply_text("🗑️ All comments cleared." if ok else "Failed to clear comments.")
        ok = await fb.delete_comment(arg)
        await message.reply_text(
            f"🗑️ Deleted comment <code>{html.escape(arg)}</code>." if ok else f"Comment ID <code>{html.escape(arg)}</code> not found."
        )

    @app.on_message(filters.command(["setcomment", "setcommentnotice", "clearcomment"]))
    async def cmd_setcomment(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        cmd_word = (message.text or "").split()[0].lstrip("/").lower()
        parts = (message.text or "").split(maxsplit=1)
        if cmd_word == "clearcomment" or (len(parts) > 1 and parts[1].strip().lower() in ("clear", "off", "reset")):
            ok = await fb.patch("settings", {"commentNotice": ""})
            return await message.reply_text(
                "✅ Website comment box notice reset to default." if ok else "Failed to update database."
            )
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr = str(settings.get("commentNotice") or "Default notice")
            return await message.reply_text(
                f"<b>Current Website Comment Box Notice:</b>\n{html.escape(curr)}\n\n"
                "Update karne ke liye:\n<code>/setcomment Apni pasand ka video request karein...</code>\n"
                "Reset karne ke liye: <code>/clearcomment</code>"
            )
        val = parts[1].strip()[:300]
        ok = await fb.patch("settings", {"commentNotice": val})
        await message.reply_text(
            f"✅ Website comment box notice updated!\n\n<b>New Text:</b> {html.escape(val)}" if ok else "Failed to update settings."
        )

    @app.on_message(filters.command(["setwhatsapp", "whatsapp"]))
    async def cmd_setwhatsapp(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr = str(settings.get("adminWhatsappNumber") or Config.ADMIN_WHATSAPP_NUMBER or "Not set")
            return await message.reply_text(
                f"<b>Current WhatsApp Number:</b> <code>{html.escape(curr)}</code>\n\n"
                "Set karne ke liye: <code>/setwhatsapp 919876543210</code>\nClear: <code>/setwhatsapp clear</code>"
            )
        val = parts[1].strip()
        if val.lower() in ("clear", "off", "remove"):
            ok = await fb.patch("settings", {"adminWhatsappNumber": ""})
            return await message.reply_text("WhatsApp number cleared." if ok else "Failed to update.")
        digits = "".join(c for c in val if c.isdigit())
        if len(digits) < 8:
            return await message.reply_text("Please enter a valid number with country code, e.g. <code>/setwhatsapp 919876543210</code>")
        ok = await fb.patch("settings", {"adminWhatsappNumber": digits})
        await message.reply_text(f"✅ WhatsApp support number updated: <code>{digits}</code>" if ok else "Failed to update.")

    @app.on_message(filters.command(["settgchannel", "setchannel", "settg", "settelegram", "settgadmin"]))
    async def cmd_settg(client: Client, message: Message) -> None:
        is_channel_post = bool(message.chat and message.chat.type.name == "CHANNEL")
        if not is_channel_post and not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        cmd_word = (message.text or "").split()[0].lstrip("/").lower()
        parts = (message.text or "").split(maxsplit=1)
        if cmd_word == "settgadmin":
            if len(parts) < 2 or not parts[1].strip():
                settings = await fb.get_settings()
                curr = str(settings.get("adminTelegramUsername") or Config.ADMIN_TELEGRAM_USERNAME or "Not set")
                return await message.reply_text(
                    f"<b>Current Support Telegram Username:</b> @{html.escape(curr)}\n\n"
                    "Set karne ke liye: <code>/settgadmin @YourUsername</code>"
                )
            uname = parts[1].strip().lstrip("@")
            ok = await fb.patch("settings", {"adminTelegramUsername": uname})
            return await message.reply_text(f"✅ Support Telegram updated to @{html.escape(uname)}" if ok else "Failed to update.")

        url_val = ""
        if len(parts) >= 2 and parts[1].strip():
            raw = parts[1].strip()
            if raw.startswith(("http://", "https://")):
                url_val = raw
            elif raw.startswith("@") or re.match(r"^[A-Za-z0-9_]{4,}$", raw):
                url_val = f"https://t.me/{raw.lstrip('@')}"
        elif is_channel_post and getattr(message.chat, "username", None):
            url_val = f"https://t.me/{message.chat.username}"
        else:
            fwd_id = _extract_forward_chat_id(message.reply_to_message)
            if fwd_id:
                try:
                    chat_obj = await client.get_chat(fwd_id)
                    if getattr(chat_obj, "username", None):
                        url_val = f"https://t.me/{chat_obj.username}"
                    else:
                        invite = await client.export_chat_invite_link(fwd_id)
                        if invite:
                            url_val = invite
                except Exception:
                    pass

        if not url_val:
            settings = await fb.get_settings()
            curr = str(settings.get("telegramChannelUrl") or Config.TELEGRAM_CHANNEL_URL or "Not set")
            return await message.reply_text(
                f"<b>Current Join Telegram Channel Link:</b> {html.escape(curr)}\n\n"
                "Dusra channel set karne ke liye bhejein:\n"
                "• <code>/settgchannel https://t.me/YourNewChannel</code>\n"
                "• Ya <code>/settgchannel @YourChannelUsername</code>",
                disable_web_page_preview=True,
            )

        ok = await fb.patch("settings", {"telegramChannelUrl": url_val})
        if ok:
            confirm = f"✅ <b>Website 'Join Telegram Channel' button updated!</b>\n{html.escape(url_val)}"
            await message.reply_text(confirm, disable_web_page_preview=True)
            if is_channel_post and Config.OWNER_ID:
                try:
                    await client.send_message(Config.OWNER_ID, confirm, disable_web_page_preview=True)
                except Exception:
                    pass
        else:
            await message.reply_text("Failed to update.")

    @app.on_message(filters.command(["setshortlink", "shortlink"]))
    async def cmd_setshortlink(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr_url = str(settings.get("shortlinkApiUrl") or Config.SHORTLINK_API_URL or "Not set")
            return await message.reply_text(
                f"<b>Current Shortlink API URL:</b> <code>{html.escape(curr_url)}</code>\n\n"
                "Set karne ke liye:\n<code>/setshortlink https://gplinks.in/api | YOUR_API_KEY</code>\nClear: <code>/setshortlink clear</code>"
            )
        raw = parts[1].strip()
        if raw.lower() in ("clear", "off", "remove"):
            ok = await fb.patch("settings", {"shortlinkApiUrl": "", "shortlinkApiKey": ""})
            return await message.reply_text("Shortlink settings cleared." if ok else "Failed to update.")
        if "|" not in raw:
            return await message.reply_text("Usage: <code>/setshortlink https://provider.com/api | YOUR_API_KEY</code>")
        api_u, api_k = [p.strip() for p in raw.split("|", 1)]
        if not api_u.startswith(("http://", "https://")) or not api_k:
            return await message.reply_text("Please provide valid API URL and API Key separated by <code>|</code>.")
        ok = await fb.patch("settings", {"shortlinkApiUrl": api_u, "shortlinkApiKey": api_k})
        await message.reply_text(
            f"✅ Shortlink configured!\n• <b>API URL:</b> <code>{html.escape(api_u)}</code>" if ok else "Failed to save shortlink."
        )

    @app.on_message(filters.command(["sethowto", "howto"]))
    async def cmd_sethowto(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            settings = await fb.get_settings()
            curr = str(settings.get("howToVerifyUrl") or Config.HOW_TO_VERIFY_VIDEO_URL or "Not set")
            return await message.reply_text(
                f"<b>Current How-To-Verify Video URL:</b> <code>{html.escape(curr)}</code>\n\n"
                "Set karne ke liye: <code>/sethowto https://youtu.be/...</code>\nClear: <code>/sethowto clear</code>"
            )
        val = parts[1].strip()
        if val.lower() in ("clear", "off", "remove"):
            ok = await fb.patch("settings", {"howToVerifyUrl": ""})
            return await message.reply_text("How-To-Verify video URL cleared." if ok else "Failed to update.")
        if not val.startswith(("http://", "https://")):
            return await message.reply_text("Please provide a valid <code>https://...</code> video URL.")
        ok = await fb.patch("settings", {"howToVerifyUrl": val})
        await message.reply_text(f"✅ How-To-Verify URL updated:\n{html.escape(val)}" if ok else "Failed to update.")

    @app.on_message(filters.command(["delsong", "clearsongs"]))
    async def cmd_delsong(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        cmd_word = (message.text or "").split()[0].lstrip("/").lower()
        parts = (message.text or "").split(maxsplit=1)
        arg = parts[1].strip() if len(parts) > 1 else ("all" if cmd_word == "clearsongs" else "")
        if not arg:
            settings = await fb.get_settings()
            songs = settings.get("userSongs") or {}
            if not isinstance(songs, dict) or not songs:
                return await message.reply_text("No songs added yet.")
            lines = ["🎵 <b>Saved Music Tracks:</b>"]
            for sid, sinfo in songs.items():
                title = sinfo.get("title", "Track") if isinstance(sinfo, dict) else str(sinfo)
                lines.append(f"• <code>{html.escape(str(sid))}</code> — {html.escape(str(title))}")
            lines.append("\nDelete: <code>/delsong &lt;id&gt;</code> ya <code>/delsong all</code>")
            return await message.reply_text("\n".join(lines))
        if arg.lower() == "all":
            ok = await fb.delete("settings/userSongs")
            return await message.reply_text("🗑️ All music tracks removed." if ok else "Failed to remove songs.")
        ok = await fb.delete(f"settings/userSongs/{arg}")
        await message.reply_text(f"🗑️ Removed track <code>{html.escape(arg)}</code>." if ok else "Track not found.")

    @app.on_message(filters.command(["stats", "memberstats", "users", "logins"]))
    async def cmd_stats(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        wait_msg = await message.reply_text("📊 Fetching live member &amp; login statistics...")
        try:
            (
                bot_users,
                web_users,
                prem_users,
                prem_reqs,
                all_movies,
                login_logs,
                storage_chs,
            ) = await asyncio.gather(
                fb.get_all_bot_users(),
                fb.get_all_web_users(),
                fb.get_all_premium_users(),
                fb.get_all_premium_requests(),
                fb.get_all_movies(),
                fb.get_recent_login_logs(limit=30),
                fb.get_storage_channels(),
            )

            now_ms = int(time.time() * 1000)
            active_bot = sum(1 for u in bot_users.values() if not u.get("blocked"))
            blocked_bot = sum(1 for u in bot_users.values() if u.get("blocked"))
            active_prem = sum(
                1
                for p in prem_users.values()
                if int(p.get("expiresAt") or 0) > now_ms and p.get("active", True)
            )
            pending_reqs = sum(1 for r in prem_reqs.values() if r.get("status") == "pending")

            # Sort website members by most recent activity
            sorted_members = sorted(
                web_users.items(),
                key=lambda pair: int(pair[1].get("lastLoginAt") or pair[1].get("updatedAt") or 0),
                reverse=True,
            )

            lines = [
                "📊 <b>HOT IN HOT — Member &amp; Platform Stats</b>",
                "",
                f"🤖 <b>Bot Members:</b> <b>{len(bot_users)}</b> (✅ {active_bot} active · 🚫 {blocked_bot} blocked)",
                f"🌐 <b>Website Member Profiles:</b> <b>{len(web_users)}</b>",
                f"👑 <b>Active Premium:</b> <b>{active_prem}</b> (Pending approvals: {pending_reqs})",
                f"🎬 <b>Indexed Movies:</b> <b>{len(all_movies)}</b> across <b>{len(storage_chs)}</b> Storage Channel(s)",
                "",
                "<b>👤 Recent Website Member Profiles:</b>",
            ]

            if sorted_members:
                for idx, (m_key, m_info) in enumerate(sorted_members[:8], start=1):
                    m_name = str(m_info.get("name") or m_key)
                    m_email = str(m_info.get("email") or "-")
                    m_exp = int(m_info.get("premiumExpiresAt") or 0)
                    prem_rec = prem_users.get(m_key) or {}
                    p_exp = max(m_exp, int(prem_rec.get("expiresAt") or 0))
                    badge = "👑" if p_exp > now_ms and prem_rec.get("active", True) else "🆓"
                    logins = int(m_info.get("loginCount") or 1)
                    ts = int(m_info.get("lastLoginAt") or m_info.get("updatedAt") or 0)
                    ts_str = time.strftime("%d %b %H:%M", time.gmtime(ts / 1000)) if ts else "-"
                    lines.append(
                        f"{idx}. {badge} <b>{html.escape(m_name)}</b> — <code>{html.escape(m_email)}</code> "
                        f"(logins: {logins}, {ts_str} UTC)"
                    )
            else:
                lines.append("• Abhi koi website member profile save nahi hua hai.")

            pass_logs = [lg for lg in login_logs if lg.get("type") == "password_unlock"][:5]
            lines.append("")
            lines.append("<b>🔐 Recent Password Logins:</b>")
            if pass_logs:
                for idx, lg in enumerate(pass_logs, start=1):
                    m_lbl = str(lg.get("memberName") or lg.get("memberEmail") or "Guest")
                    dev = str(lg.get("device") or "Device")
                    ts = int(lg.get("createdAt") or 0)
                    ts_str = time.strftime("%d %b %H:%M", time.gmtime(ts / 1000)) if ts else "-"
                    lines.append(
                        f"{idx}. <b>{html.escape(m_lbl)}</b> · {html.escape(dev)} ({ts_str} UTC)"
                    )
            else:
                lines.append("• No recent password login logs yet.")

            await wait_msg.edit_text("\n".join(lines)[:4050], disable_web_page_preview=True)
        except Exception as exc:
            await wait_msg.edit_text(f"❌ Error loading stats: <code>{html.escape(str(exc))}</code>")

    async def _run_broadcast_job(
        client: Client,
        status_msg: Message,
        admin_chat_id: int,
        draft: dict[str, Any],
        pin_message: bool,
    ) -> None:
        stop_flag = asyncio.Event()
        _BROADCAST_STOP_FLAGS[admin_chat_id] = stop_flag
        stop_markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🛑 Stop Broadcast", callback_data=f"bc_stop:{admin_chat_id}")]]
        )

        try:
            bot_users = await fb.get_all_bot_users()
            targets: list[int] = []
            for uid_key, u_info in bot_users.items():
                if u_info.get("blocked"):
                    continue
                if str(uid_key).lstrip("-").isdigit():
                    targets.append(int(uid_key))

            if not targets:
                await status_msg.edit_text(
                    "Abhi koi active Bot Member nahi mila (users ko pehle bot par <code>/start</code> bhejna hoga)."
                )
                return

            total = len(targets)
            sent_count = 0
            pinned_count = 0
            failed_count = 0
            blocked_count = 0
            last_edit = 0.0

            reply_msg_id = int(draft.get("reply_msg_id") or 0)
            source_chat_id = int(draft.get("chat_id") or 0)
            text_payload = str(draft.get("text") or "")

            for idx, target_uid in enumerate(targets, start=1):
                if stop_flag.is_set():
                    break

                delivered = False
                for _attempt in range(2):
                    try:
                        if reply_msg_id and source_chat_id:
                            sent = await client.copy_message(
                                chat_id=target_uid,
                                from_chat_id=source_chat_id,
                                message_id=reply_msg_id,
                            )
                        else:
                            sent = await client.send_message(
                                chat_id=target_uid,
                                text=text_payload,
                                disable_web_page_preview=False,
                            )
                        delivered = True
                        sent_count += 1
                        if pin_message and sent:
                            try:
                                await client.pin_chat_message(
                                    chat_id=target_uid,
                                    message_id=sent.id,
                                    disable_notification=False,
                                    both_sides=True,
                                )
                                pinned_count += 1
                            except Exception:
                                pass
                        break
                    except FloodWait as fw:
                        wait_s = int(getattr(fw, "value", 5)) + 1
                        await asyncio.sleep(wait_s)
                    except Exception as exc:
                        err_upper = str(exc).upper()
                        if any(tok in err_upper for tok in ("USER_IS_BLOCKED", "INPUT_USER_DEACTIVATED", "PEER_ID_INVALID", "CHAT_WRITE_FORBIDDEN")):
                            blocked_count += 1
                            await fb.mark_bot_user_blocked(target_uid, True)
                        else:
                            failed_count += 1
                        break

                if delivered:
                    await asyncio.sleep(0.05)

                now_ts = time.time()
                if now_ts - last_edit >= 4.0:
                    last_edit = now_ts
                    try:
                        await status_msg.edit_text(
                            f"📢 <b>Broadcast Running...</b> ({idx}/{total})\n\n"
                            f"✅ <b>Sent:</b> {sent_count}\n"
                            f"📌 <b>Pinned:</b> {pinned_count} ({'ON' if pin_message else 'OFF'})\n"
                            f"🚫 <b>Blocked:</b> {blocked_count}\n"
                            f"⚠️ <b>Failed:</b> {failed_count}",
                            reply_markup=stop_markup,
                        )
                    except Exception:
                        pass

            title = "🛑 <b>Broadcast Stopped!</b>" if stop_flag.is_set() else "✅ <b>Broadcast Complete!</b>"
            await status_msg.edit_text(
                f"{title}\n\n"
                f"👥 <b>Target Bot Members:</b> {total}\n"
                f"✅ <b>Successfully Sent:</b> {sent_count}\n"
                f"📌 <b>Pinned in Member Chat:</b> {pinned_count} ({'Yes' if pin_message else 'No'})\n"
                f"🚫 <b>Blocked / Inactive:</b> {blocked_count}\n"
                f"⚠️ <b>Failed:</b> {failed_count}"
            )
        except Exception as exc:
            traceback.print_exc()
            try:
                await status_msg.edit_text(f"❌ Broadcast error: <code>{html.escape(str(exc))}</code>")
            except Exception:
                pass
        finally:
            _BROADCAST_STOP_FLAGS.pop(admin_chat_id, None)
            _BROADCAST_TASKS.pop(admin_chat_id, None)

    @app.on_message(filters.command(["broadcast", "bc", "sendall"]))
    async def cmd_broadcast(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        admin_chat_id = message.chat.id
        existing = _BROADCAST_TASKS.get(admin_chat_id)
        if existing and not existing.done():
            return await message.reply_text("📢 Ek broadcast abhi chal raha hai. Pehle use finish ya stop hone dein.")

        parts = (message.text or "").split(maxsplit=1)
        inline_text = parts[1].strip() if len(parts) > 1 else ""
        replied = message.reply_to_message

        if not replied and not inline_text:
            return await message.reply_text(
                "<b>📢 Broadcast Kaise Karein:</b>\n\n"
                "1️⃣ Kisi bhi message/photo/video par reply karke <code>/broadcast</code> likhein, YA\n"
                "2️⃣ Direct bhejein: <code>/broadcast Aaj ki nayi movie aa gayi hai!</code>\n\n"
                "Next step mein aap <b>Pin: YES</b> ya <b>Pin: NO</b> choose kar payenge."
            )

        bot_users = await fb.get_all_bot_users()
        active_count = sum(1 for u in bot_users.values() if not u.get("blocked"))
        draft_id = secrets.token_hex(4)
        _PENDING_BROADCASTS[draft_id] = {
            "admin_id": message.from_user.id if message.from_user else 0,
            "chat_id": admin_chat_id,
            "reply_msg_id": replied.id if replied else 0,
            "text": inline_text,
            "created_at": time.time(),
        }
        # Clean up expired drafts older than 1 hour
        now_s = time.time()
        for k_old in [k for k, v in _PENDING_BROADCASTS.items() if now_s - float(v.get("created_at") or 0) > 3600]:
            _PENDING_BROADCASTS.pop(k_old, None)

        preview_mode = "Forwarded/Copied Reply Message" if replied else f"Text Message ({len(inline_text)} chars)"
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("📌 Pin: YES — Send & Pin", callback_data=f"bc_go:{draft_id}:1"),
                    InlineKeyboardButton("📢 Pin: NO — Send Only", callback_data=f"bc_go:{draft_id}:0"),
                ],
                [InlineKeyboardButton("❌ Cancel", callback_data=f"bc_cancel:{draft_id}")],
            ]
        )
        await message.reply_text(
            f"📢 <b>Broadcast Ready</b>\n"
            f"• <b>Content:</b> {html.escape(preview_mode)}\n"
            f"• <b>Active Bot Members:</b> <b>{active_count}</b>\n\n"
            f"Kya aap broadcast ko members ki chat mein <b>Pin</b> karna chahte hain?",
            reply_markup=markup,
        )

    @app.on_callback_query(filters.regex(r"^(bc_go|bc_cancel|bc_stop):"))
    async def handle_broadcast_callbacks(client: Client, query: CallbackQuery) -> None:
        if not is_admin(query.from_user.id if query.from_user else None):
            return await query.answer("Admin only.", show_alert=True)
        parts = (query.data or "").split(":")
        action = parts[0]

        if action == "bc_cancel" and len(parts) >= 2:
            _PENDING_BROADCASTS.pop(parts[1], None)
            await query.answer("Broadcast cancelled.")
            if query.message:
                await query.message.edit_text("❌ Broadcast cancelled.")
            return

        if action == "bc_stop" and len(parts) >= 2:
            try:
                cid = int(parts[1])
            except ValueError:
                cid = 0
            flag = _BROADCAST_STOP_FLAGS.get(cid)
            if flag:
                flag.set()
                await query.answer("Stopping broadcast...", show_alert=True)
            else:
                await query.answer("Broadcast already finished.", show_alert=True)
            return

        if action == "bc_go" and len(parts) >= 3:
            draft_id = parts[1]
            pin_flag = parts[2] == "1"
            draft = _PENDING_BROADCASTS.pop(draft_id, None)
            if not draft:
                await query.answer("Draft expired. Please run /broadcast again.", show_alert=True)
                return
            admin_chat_id = query.message.chat.id if query.message else int(draft.get("chat_id") or 0)
            existing = _BROADCAST_TASKS.get(admin_chat_id)
            if existing and not existing.done():
                await query.answer("Another broadcast is already running.", show_alert=True)
                return
            await query.answer(f"Starting broadcast (Pin={'YES' if pin_flag else 'NO'})...")
            if query.message:
                await query.message.edit_text(
                    f"🚀 <b>Starting Broadcast...</b> (Pin: <b>{'YES' if pin_flag else 'NO'}</b>)",
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("🛑 Stop Broadcast", callback_data=f"bc_stop:{admin_chat_id}")]]
                    ),
                )
                task = asyncio.create_task(
                    _run_broadcast_job(client, query.message, admin_chat_id, draft, pin_flag)
                )
                _BROADCAST_TASKS[admin_chat_id] = task

    def _resolve_notify_target(settings: dict[str, Any], prefer_feedback: bool = False) -> str:
        if prefer_feedback:
            return str(
                settings.get("feedbackChannelId")
                or Config.FEEDBACK_CHANNEL_ID
                or settings.get("notificationChannelId")
                or Config.NOTIFICATION_CHANNEL_ID
                or ""
            ).strip()
        return str(
            settings.get("notificationChannelId")
            or Config.NOTIFICATION_CHANNEL_ID
            or settings.get("feedbackChannelId")
            or Config.FEEDBACK_CHANNEL_ID
            or ""
        ).strip()

    async def _send_to_channel_or_admins(
        client: Client,
        raw_target: str,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> bool:
        target = raw_target.strip()
        if target:
            chat_target: int | str = _normalize_chat_ref(target)
            try:
                await client.send_message(
                    chat_id=chat_target,
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                return True
            except Exception:
                try:
                    await client.get_chat(chat_target)
                    await client.send_message(
                        chat_id=chat_target,
                        text=text,
                        reply_markup=reply_markup,
                        disable_web_page_preview=True,
                    )
                    return True
                except Exception as exc:
                    print(f"[HandlerChannelNotifyError] target={chat_target}: {exc}")
        sent = False
        for admin_id in Config.ADMIN_IDS:
            try:
                await client.send_message(
                    chat_id=admin_id,
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                sent = True
            except Exception:
                pass
        return sent

    def _extract_forward_chat_id(msg: Optional[Message]) -> Optional[int]:
        if not msg:
            return None
        fwd_chat = getattr(msg, "forward_from_chat", None)
        if fwd_chat and getattr(fwd_chat, "id", None):
            return int(fwd_chat.id)
        fwd_origin = getattr(msg, "forward_origin", None)
        orig_chat = getattr(fwd_origin, "chat", None) if fwd_origin else None
        if orig_chat and getattr(orig_chat, "id", None):
            return int(orig_chat.id)
        return None

    def _parse_channel_token(raw: str) -> str:
        val = raw.strip()
        m_priv = re.search(r"t\.me/c/(\d+)", val)
        if m_priv:
            return f"-100{m_priv.group(1)}"
        m_pub = re.search(r"t\.me/([A-Za-z0-9_]{4,})", val)
        if m_pub and m_pub.group(1).lower() not in ("c", "s", "joinchat", "addstickers"):
            return f"@{m_pub.group(1)}"
        norm = _normalize_chat_ref(val)
        return str(norm) if isinstance(norm, int) else f"@{norm}"

    @app.on_message(filters.command("setfeedback"))
    async def cmd_setfeedback(client: Client, message: Message) -> None:
        is_channel_post = bool(message.chat and message.chat.type.name == "CHANNEL")
        if not is_channel_post and not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        replied = message.reply_to_message
        fwd_id = _extract_forward_chat_id(replied)
        patch: dict[str, Any] = {}

        if is_channel_post and (len(parts) < 2 or not parts[1].strip()):
            patch["feedbackChannelId"] = str(message.chat.id)
        elif (len(parts) < 2 or not parts[1].strip()) and fwd_id:
            patch["feedbackChannelId"] = str(fwd_id)
        elif len(parts) < 2 or not parts[1].strip():
            return await message.reply_text(
                "Usage:\n"
                "1. Apne 2nd channel mein bot ko Admin bana kar wahin <code>/setfeedback</code> likhein!\n"
                "2. Ya channel ka koi post forward karke uspar <code>/setfeedback</code> reply karein.\n"
                "3. Ya ID bhejein: <code>/setfeedback -1001234567890 | https://t.me/your_channel</code>"
            )
        else:
            raw = parts[1].strip()
            for token in [p.strip() for p in raw.split("|") if p.strip()]:
                if token.startswith(("http://", "https://")) and "t.me/+" not in token and "/c/" not in token:
                    patch["feedbackChannelUrl"] = token
                    if "feedbackChannelId" not in patch:
                        parsed_id = _parse_channel_token(token)
                        if parsed_id.startswith("@"):
                            patch["feedbackChannelId"] = parsed_id
                else:
                    patch["feedbackChannelId"] = _parse_channel_token(token)

        if not patch:
            return await message.reply_text("Could not parse a channel ID or URL.")
        ok = await fb.patch("settings", patch)
        if ok:
            summary = "\n".join(f"• <b>{k}:</b> <code>{html.escape(str(v))}</code>" for k, v in patch.items())
            reply_msg = (
                f"✅ <b>2nd Channel settings updated:</b>\n{summary}\n\n"
                "Ab Member Requests, Comments aur Premium Approval alerts wahin channel mein jayenge!"
            )
            await message.reply_text(reply_msg, disable_web_page_preview=True)
            if is_channel_post and Config.OWNER_ID:
                try:
                    await client.send_message(Config.OWNER_ID, reply_msg, disable_web_page_preview=True)
                except Exception:
                    pass
        else:
            await message.reply_text("Failed to save Feedback Channel settings to Firebase.")

    @app.on_message(filters.command(["setnotify", "setlog", "setapprovechannel"]))
    async def cmd_setnotify(client: Client, message: Message) -> None:
        is_channel_post = bool(message.chat and message.chat.type.name == "CHANNEL")
        if not is_channel_post and not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        replied = message.reply_to_message
        fwd_id = _extract_forward_chat_id(replied)
        raw_ch = ""

        if is_channel_post and (len(parts) < 2 or not parts[1].strip()):
            raw_ch = str(message.chat.id)
        elif (len(parts) < 2 or not parts[1].strip()) and fwd_id:
            raw_ch = str(fwd_id)
        elif len(parts) >= 2 and parts[1].strip():
            raw_ch = _parse_channel_token(parts[1].strip())
        else:
            return await message.reply_text(
                "<b>2nd Notification / Approval Channel Set Karne Ke 3 Aasan Tarike:</b>\n\n"
                "1️⃣ Apne 2nd channel mein bot ko Admin bana kar sidha wahin <code>/setnotify</code> bhej dein!\n"
                "2️⃣ Ya 2nd channel se koi bhi message yahan forward karke uspe <code>/setnotify</code> reply karein.\n"
                "3️⃣ Ya ID bhejein: <code>/setnotify -1001234567890</code>"
            )

        test_note = ""
        try:
            chat_obj = await client.get_chat(_normalize_chat_ref(raw_ch))
            test_note = f"\n✅ Verified access to: <b>{html.escape(str(getattr(chat_obj, 'title', raw_ch)))}</b>"
        except Exception as exc:
            test_note = f"\n⚠️ Could not verify channel right now ({html.escape(str(exc))}). Make sure the bot is Admin there."

        ok = await fb.patch("settings", {"notificationChannelId": raw_ch})
        if ok:
            confirm_text = (
                f"<b>Notification / Approval Channel Updated!</b>\n"
                f"• <b>Channel ID:</b> <code>{html.escape(raw_ch)}</code>{test_note}\n\n"
                f"Ab sabhi Premium Approve requests, Member Requests aur Comments is channel mein jayenge (bot PM mein nahi)!"
            )
            await message.reply_text(confirm_text, disable_web_page_preview=True)
            if is_channel_post and Config.OWNER_ID:
                try:
                    await client.send_message(Config.OWNER_ID, confirm_text, disable_web_page_preview=True)
                except Exception:
                    pass
        else:
            await message.reply_text("Failed to save notificationChannelId to Firebase.")

    @app.on_message(filters.command("notifystatus"))
    async def cmd_notifystatus(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        settings = await fb.get_settings()
        prem_ch = _resolve_notify_target(settings, prefer_feedback=False) or "Not Set (falling back to Bot PM)"
        fb_ch = _resolve_notify_target(settings, prefer_feedback=True) or "Not Set (falling back to Bot PM)"
        await message.reply_text(
            f"<b>2nd Channel Notification Status</b>\n"
            f"• <b>Premium Approve / Join Requests:</b> <code>{html.escape(prem_ch)}</code>\n"
            f"• <b>Website Comments / Requests:</b> <code>{html.escape(fb_ch)}</code>\n\n"
            f"Change karne ke liye apne 2nd channel mein <code>/setnotify</code> bhejein.",
            disable_web_page_preview=True,
        )

    @app.on_message(filters.command(["addstorage", "adddb", "addstoragechannel"]))
    async def cmd_addstorage(client: Client, message: Message) -> None:
        is_channel_post = bool(message.chat and message.chat.type.name == "CHANNEL")
        if not is_channel_post and not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        replied = message.reply_to_message
        fwd_id = _extract_forward_chat_id(replied)

        target_ref: Optional[int | str] = None
        if is_channel_post and (len(parts) < 2 or not parts[1].strip()):
            target_ref = int(message.chat.id)
        elif (len(parts) < 2 or not parts[1].strip()) and fwd_id:
            target_ref = fwd_id
        elif len(parts) >= 2 and parts[1].strip():
            token = _parse_channel_token(parts[1].strip())
            target_ref = _normalize_chat_ref(token)
        else:
            return await message.reply_text(
                "<b>Multiple Storage Channel Add Karne Ke 3 Aasan Tarike:</b>\n\n"
                "1️⃣ Apne naye Storage Channel mein bot ko Admin bana kar wahin <code>/addstorage</code> post kar dein!\n"
                "2️⃣ Ya us channel ka koi bhi post yahan forward karke uspe <code>/addstorage</code> reply karein.\n"
                "3️⃣ Ya ID / link bhejein: <code>/addstorage -1001234567890</code>"
            )

        try:
            chat_obj = await client.get_chat(target_ref)
            cid = int(chat_obj.id)
            chat_title = str(getattr(chat_obj, "title", None) or cid)
        except Exception as exc:
            return await message.reply_text(
                f"❌ Channel verify nahi ho paya (<code>{html.escape(str(target_ref))}</code>):\n"
                f"<code>{html.escape(str(exc))}</code>\n\n"
                f"Ensure bot ko us channel mein Admin banaya gaya hai."
            )

        all_channels = await fb.add_storage_channel(cid)
        ch_lines = "\n".join(f"• <code>{c}</code>" for c in all_channels)
        confirm_text = (
            f"✅ <b>Storage Channel Added!</b>\n"
            f"📢 <b>Channel:</b> {html.escape(chat_title)} (<code>{cid}</code>)\n\n"
            f"Ab is channel par koi bhi nayi movie/video add hote hi bot par aur website par <b>automatically add</b> ho jayegi!\n"
            f"Purani files ek sath add karne ke liye bhejein: <code>/autoadd {cid}</code>\n\n"
            f"<b>Active Storage Channels ({len(all_channels)}):</b>\n{ch_lines}"
        )
        await message.reply_text(confirm_text, disable_web_page_preview=True)
        if is_channel_post and Config.OWNER_ID:
            try:
                await client.send_message(Config.OWNER_ID, confirm_text, disable_web_page_preview=True)
            except Exception:
                pass

    @app.on_message(filters.command(["removestorage", "delstorage", "rmstorage", "removestoragechannel"]))
    async def cmd_removestorage(client: Client, message: Message) -> None:
        is_channel_post = bool(message.chat and message.chat.type.name == "CHANNEL")
        if not is_channel_post and not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split(maxsplit=1)
        replied = message.reply_to_message
        fwd_id = _extract_forward_chat_id(replied)

        target_ref: Optional[int | str] = None
        if is_channel_post and (len(parts) < 2 or not parts[1].strip()):
            target_ref = int(message.chat.id)
        elif (len(parts) < 2 or not parts[1].strip()) and fwd_id:
            target_ref = fwd_id
        elif len(parts) >= 2 and parts[1].strip():
            token = _parse_channel_token(parts[1].strip())
            target_ref = _normalize_chat_ref(token)
        else:
            return await message.reply_text(
                "Usage: <code>/removestorage &lt;channel_id&gt;</code> (ya channel ke andar <code>/removestorage</code> bhejein)"
            )

        if isinstance(target_ref, str):
            try:
                chat_obj = await client.get_chat(target_ref)
                cid = int(chat_obj.id)
            except Exception as exc:
                return await message.reply_text(f"Unable to resolve channel: <code>{html.escape(str(exc))}</code>")
        else:
            cid = int(target_ref)
            if cid > 0:
                cid = int(f"-100{cid}")

        if cid in Config.STORAGE_CHANNEL_IDS:
            return await message.reply_text(
                f"Channel <code>{cid}</code> ENV var (<code>STORAGE_CHANNEL_ID</code>) mein set hai. "
                "Ise hatane ke liye Koyeb env variable update karein."
            )

        removed, remaining = await fb.remove_storage_channel(cid)
        if not removed:
            return await message.reply_text(f"Channel <code>{cid}</code> active storage list mein nahi mila.")
        ch_lines = "\n".join(f"• <code>{c}</code>" for c in remaining) or "None"
        await message.reply_text(
            f"🗑️ Removed Storage Channel: <code>{cid}</code>\n\n"
            f"<b>Remaining Active Storage Channels ({len(remaining)}):</b>\n{ch_lines}"
        )

    @app.on_message(filters.command(["storagelist", "storages", "storagechannels", "dblist"]))
    async def cmd_storagelist(client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        channels = await fb.get_storage_channels()
        if not channels:
            return await message.reply_text(
                "Abhi koi Storage Channel configured nahi hai.\n"
                "Apne channel mein bot ko Admin bana kar <code>/addstorage</code> bhejein!"
            )
        rows = []
        for idx, cid in enumerate(channels, start=1):
            src_tag = "ENV" if cid in Config.STORAGE_CHANNEL_IDS else "BOT ADDED"
            title = str(cid)
            try:
                chat_obj = await client.get_chat(cid)
                t = getattr(chat_obj, "title", None)
                if t:
                    title = str(t)
            except Exception:
                pass
            rows.append(f"{idx}. <b>{html.escape(title)}</b> — <code>{cid}</code> [{src_tag}]")
        await message.reply_text(
            f"<b>Active Storage Channels ({len(channels)}):</b>\n"
            + "\n".join(rows)
            + "\n\nAdd more: Channel mein <code>/addstorage</code> post karein ya <code>/addstorage -100...</code> bhejein.\n"
            + "Bulk index: <code>/autoadd</code>"
        )

    @app.on_message(filters.command(["refreshposters", "fixposters", "syncmetadata"]))
    async def cmd_refreshposters(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        status_msg = await message.reply_text(
            "Syncing Firebase catalog with TMDB (IMDb rating, cast, language, quality, runtime &amp; posters)..."
        )
        stats = await sync_firebase_catalog(fb, force=True, max_items=250)
        if stats["scanned"] == 0:
            return await status_msg.edit_text("No movies found in Firebase <code>/movies</code>.")
        await status_msg.edit_text(
            f"Catalog Sync Complete!\n"
            f"• Scanned: <b>{stats['scanned']}</b>\n"
            f"• Enriched with TMDB: <b>{stats['enriched']}</b>"
        )

    @app.on_callback_query(filters.regex(r"^(approve_prem|reject_prem):"))
    async def handle_premium_callbacks(client: Client, query: CallbackQuery) -> None:
        if not is_admin(query.from_user.id if query.from_user else None):
            return await query.answer("Admin only.", show_alert=True)

        parts = (query.data or "").split(":")
        action = parts[0]
        admin_label = (
            f"@{query.from_user.username}"
            if query.from_user and query.from_user.username
            else (query.from_user.first_name if query.from_user else "Admin")
        )

        if action == "approve_prem" and len(parts) >= 4:
            user_key = parts[1]
            days = int(parts[2])
            req_id = parts[3]
            exp_ms = await fb.approve_premium(user_key, days, req_id)
            exp_str = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(exp_ms / 1000))
            await query.answer("Premium approved!", show_alert=True)
            if query.message:
                await query.message.edit_text(
                    f"{query.message.text}\n\n<b>APPROVED</b> ({days}d) by {html.escape(admin_label)} · Expires {exp_str}"
                )
            await _notify_user_dm(
                client,
                user_key,
                f"<b>HOT IN HOT Premium Activated!</b>\n"
                f"Duration: <b>{days} Days</b>\n"
                f"Expires: <code>{exp_str}</code>",
            )
        elif action == "reject_prem" and len(parts) >= 3:
            req_id = parts[2]
            await fb.reject_premium(req_id)
            await query.answer("Request rejected.", show_alert=True)
            if query.message:
                await query.message.edit_text(f"{query.message.text}\n\n<b>REJECTED</b> by {html.escape(admin_label)}")

    @app.on_callback_query(filters.regex(r"^(approve_join|decline_join):"))
    async def handle_join_request_callbacks(client: Client, query: CallbackQuery) -> None:
        if not is_admin(query.from_user.id if query.from_user else None):
            return await query.answer("Admin only.", show_alert=True)

        parts = (query.data or "").split(":")
        if len(parts) < 3:
            return await query.answer("Invalid request data.", show_alert=True)
        action, chat_id_str, user_id_str = parts[0], parts[1], parts[2]
        try:
            chat_id = int(chat_id_str)
            user_id = int(user_id_str)
        except ValueError:
            return await query.answer("Invalid IDs.", show_alert=True)

        try:
            if action == "approve_join":
                await client.approve_chat_join_request(chat_id, user_id)
                await query.answer("Member approved!", show_alert=True)
                if query.message:
                    await query.message.edit_text(f"{query.message.text}\n\n✅ <b>MEMBER APPROVED</b>")
            else:
                await client.decline_chat_join_request(chat_id, user_id)
                await query.answer("Member request declined.", show_alert=True)
                if query.message:
                    await query.message.edit_text(f"{query.message.text}\n\n❌ <b>DECLINED</b>")
        except Exception as exc:
            await query.answer(f"Failed: {str(exc)[:80]}", show_alert=True)

    if hasattr(app, "on_chat_join_request"):
        @app.on_chat_join_request()
        async def handle_member_join_request(client: Client, join_req: Any) -> None:
            try:
                user = getattr(join_req, "from_user", None)
                chat = getattr(join_req, "chat", None)
                if not user or not chat:
                    return
                settings = await fb.get_settings()
                target_ch = _resolve_notify_target(settings, prefer_feedback=False)
                u_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "User"
                u_handle = f"@{user.username}" if getattr(user, "username", None) else "No username"
                chat_title = str(getattr(chat, "title", None) or chat.id)
                text = (
                    f"<b>New Channel Member Join Request</b>\n"
                    f"📢 <b>Channel:</b> {html.escape(chat_title)}\n"
                    f"👤 <b>User:</b> {html.escape(u_name)} ({html.escape(u_handle)})\n"
                    f"🆔 <b>User ID:</b> <code>{user.id}</code>"
                )
                markup = InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton("✅ Approve Member", callback_data=f"approve_join:{chat.id}:{user.id}"),
                            InlineKeyboardButton("❌ Decline", callback_data=f"decline_join:{chat.id}:{user.id}"),
                        ]
                    ]
                )
                await _send_to_channel_or_admins(client, target_ch, text, reply_markup=markup)
            except Exception as exc:
                print(f"[JoinRequestNotifyError] {exc}")

    @app.on_callback_query(filters.regex(r"^(del_pick|del_one_db|del_one_both|del_all_db|del_all_both|del_cancel)(:|$)"))
    async def handle_delete_callbacks(client: Client, query: CallbackQuery) -> None:
        if not is_admin(query.from_user.id if query.from_user else None):
            return await query.answer("Admin only.", show_alert=True)

        data = query.data or ""
        if data == "del_cancel":
            await query.answer("Cancelled.")
            if query.message:
                await query.message.edit_text("Delete action cancelled.")
            return

        if data.startswith("del_pick:"):
            movie_key = data.split(":", 1)[1]
            movie = await fb.get_movie(movie_key)
            if not movie:
                await query.answer("File already deleted.", show_alert=True)
                if query.message:
                    await query.message.edit_text("File was already removed from catalog.")
                return
            title = str(movie.get("title") or movie.get("file_name") or "Untitled")
            qual = str(movie.get("quality") or "HD")
            await query.answer()
            if query.message:
                await query.message.edit_text(
                    f"<b>Confirm File Delete</b>\n\n"
                    f"🎬 <b>Title:</b> {html.escape(title)} ({html.escape(qual)})\n"
                    f"🔑 <b>Firebase Key:</b> <code>{html.escape(movie_key)}</code>",
                    reply_markup=_build_delete_confirm_markup(movie_key),
                )
            return

        if data.startswith(("del_one_db:", "del_one_both:")):
            also_channel = data.startswith("del_one_both:")
            movie_key = data.split(":", 1)[1]
            deleted_movie = await fb.delete_movie(movie_key)
            if not deleted_movie:
                await query.answer("File not found or already deleted.", show_alert=True)
                if query.message:
                    await query.message.edit_text(f"Movie key <code>{html.escape(movie_key)}</code> not found.")
                return
            title = str(deleted_movie.get("title") or deleted_movie.get("file_name") or "Untitled")
            ch_count = 0
            if also_channel:
                targets = _extract_all_msg_targets(deleted_movie)
                ch_count = await _delete_storage_messages(client, targets)
            await query.answer("File deleted!", show_alert=True)
            if query.message:
                extra = f"\n🗑️ Storage Channel messages deleted: <b>{ch_count}</b>" if also_channel else ""
                await query.message.edit_text(
                    f"<b>File Deleted</b>\n\n"
                    f"🎬 <b>{html.escape(title)}</b>\n"
                    f"🔑 Removed from Firebase: <code>{html.escape(movie_key)}</code>{extra}"
                )
            return

        if data in ("del_all_db", "del_all_both"):
            also_channel = data == "del_all_both"
            count, old_movies = await fb.delete_all_movies()
            if count == 0:
                await query.answer("Catalog is already empty.", show_alert=True)
                if query.message:
                    await query.message.edit_text("Catalog is already empty.")
                return
            ch_count = 0
            if also_channel:
                all_targets: set[tuple[int, int]] = set()
                for item in old_movies.values():
                    all_targets.update(_extract_all_msg_targets(item))
                ch_count = await _delete_storage_messages(client, sorted(all_targets))
            await query.answer(f"Deleted {count} files!", show_alert=True)
            if query.message:
                extra = f"\n🗑️ Storage Channel messages deleted: <b>{ch_count}</b>" if also_channel else ""
                await query.message.edit_text(
                    f"<b>All Files Deleted</b>\n\n"
                    f"• Firebase movies removed: <b>{count}</b>{extra}"
                )

    async def _index_media_record(
        media: Any,
        target_msg: Message,
        original_caption: str,
        final_caption: str,
        appended_caption: str,
        created_at_ms: Optional[int] = None,
        source_channel_id: Optional[int] = None,
        forced_category: str = "",
    ) -> tuple[Optional[str], dict[str, Any], str, str, str]:
        file_name = getattr(media, "file_name", None) or f"movie_{target_msg.id}.mp4"
        file_id = getattr(media, "file_id", "") or ""
        file_unique_id = getattr(media, "file_unique_id", "") or ""
        mime_type = getattr(media, "mime_type", "") or ""
        file_size = format_file_size(getattr(media, "file_size", 0))
        thumbs = getattr(media, "thumbs", None)
        thumb_file_id = thumbs[-1].file_id if thumbs else ""

        resolved_channel_id = (
            _parse_optional_channel_id(source_channel_id)
            or _parse_optional_channel_id(getattr(getattr(target_msg, "chat", None), "id", None))
            or Config.STORAGE_CHANNEL_ID
            or 0
        )
        ch_query = f"?ch={resolved_channel_id}" if resolved_channel_id else ""

        meta = await build_enriched_metadata(file_name, original_caption, mime_type=mime_type)
        clean_forced = fb.normalize_category_name(forced_category) if forced_category else ""
        is_manual_cat = bool(clean_forced)
        if clean_forced:
            meta["category"] = clean_forced
        quality = meta["quality"]
        file_format = meta["format"]
        sig = sign_download(target_msg.id)
        safe_fn = quote(file_name)
        base = Config.BASE_URL.rstrip("/") if Config.BASE_URL else ""

        poster_url = meta["poster"]
        backdrop_url = meta["backdrop"]
        if not poster_url and thumb_file_id:
            thumb_url = f"{base}/thumb/{target_msg.id}{ch_query}" if base else f"/thumb/{target_msg.id}{ch_query}"
            poster_url = thumb_url
            backdrop_url = thumb_url

        stream_url = f"{base}/stream/{target_msg.id}{ch_query}" if base else f"/stream/{target_msg.id}{ch_query}"
        download_url = (
            f"{base}/dl/{sig}/{target_msg.id}/{safe_fn}{ch_query}"
            if base
            else f"/dl/{sig}/{target_msg.id}/{safe_fn}{ch_query}"
        )
        legacy_field = _quality_legacy_field(quality)

        if created_at_ms is None:
            created_at_ms = int(time.time() * 1000)

        movie_payload: dict[str, Any] = {
            "title": meta["title"],
            "year": meta["year"],
            "language": meta["language"],
            "originalLanguage": meta["originalLanguage"],
            "quality": quality,
            "category": meta["category"],
            "manualCategory": is_manual_cat,
            "genres": meta["genres"],
            "country": meta["country"],
            "cast": meta["cast"],
            "director": meta["director"],
            "writer": meta["writer"],
            "runtime": meta["runtime"],
            "runtimeMinutes": meta["runtimeMinutes"],
            "format": file_format,
            "tmdbId": meta["tmdbId"],
            "imdbId": meta["imdbId"],
            "rating": meta["rating"],
            "imdbRating": meta["imdbRating"],
            "tmdbSynced": meta["tmdbSynced"],
            "tmdbSyncedAttempted": True,
            "tmdbSyncedAt": meta["tmdbSyncedAt"],
            "poster": poster_url,
            "backdrop": backdrop_url,
            "overview": meta["overview"],
            "caption": final_caption,
            "appendedCaption": appended_caption,
            "channelId": resolved_channel_id,
            "message_id": target_msg.id,
            "messageId": target_msg.id,
            "file_id": file_id,
            "fileId": file_id,
            "fileUniqueId": file_unique_id,
            "thumbFileId": thumb_file_id,
            "file_name": file_name,
            "file_size": file_size,
            "sig": sig,
            "stream_url": stream_url,
            "download_url": download_url,
            legacy_field: stream_url,
            "qualities": {
                quality: {
                    "quality": quality,
                    "channelId": resolved_channel_id,
                    "messageId": target_msg.id,
                    "fileId": file_id,
                    "fileName": file_name,
                    "fileSize": file_size,
                    "streamUrl": stream_url,
                    "downloadUrl": download_url,
                }
            },
            "createdAt": created_at_ms,
        }

        fb_key = await fb.push_movie(movie_payload)
        return fb_key, meta, file_size, file_format, base

    def _parse_tme_link(raw: str) -> tuple[Optional[int | str], Optional[int]]:
        m_priv = re.search(r"t\.me/c/(\d+)/(\d+)", raw)
        if m_priv:
            return int(f"-100{m_priv.group(1)}"), int(m_priv.group(2))
        m_pub = re.search(r"t\.me/([A-Za-z0-9_]{4,})/(\d+)", raw)
        if m_pub and m_pub.group(1).lower() not in ("c", "s", "joinchat", "addstickers"):
            return m_pub.group(1), int(m_pub.group(2))
        return None, None

    def _normalize_chat_ref(raw: str) -> int | str:
        s = raw.strip()
        if s.lstrip("-").isdigit():
            val = int(s)
            if val > 0:
                return int(f"-100{val}")
            return val
        return s.lstrip("@")

    async def _detect_latest_msg_id(client: Client, chat_ref: int | str) -> int:
        try:
            probe = await client.send_message(chat_id=chat_ref, text=".")
            last_id = max(1, int(probe.id) - 1)
            try:
                await probe.delete()
            except Exception:
                pass
            return last_id
        except Exception:
            return 0

    def _is_video_media(msg: Message, media: Any) -> bool:
        if not media:
            return False
        if getattr(msg, "video", None) is not None:
            return True
        mime_type = str(getattr(media, "mime_type", "") or "").lower()
        if mime_type.startswith("video/"):
            return True
        file_name = str(getattr(media, "file_name", "") or "").lower()
        if file_name.endswith((".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv", ".3gp")):
            return True
        file_size = int(getattr(media, "file_size", 0) or 0)
        non_video_exts = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".txt", ".pdf", ".srt", ".ass", ".zip", ".rar", ".apk", ".mp3")
        return file_size >= 5 * 1024 * 1024 and not file_name.endswith(non_video_exts)

    def _build_indexed_card(
        fb_key: Optional[str],
        meta: dict[str, Any],
        target_msg: Message,
        channel_id: int,
        file_size: str,
        file_format: str,
        base: str,
        header_label: str,
        channel_label: str = "",
        extra_note: str = "",
    ) -> tuple[str, Optional[InlineKeyboardMarkup]]:
        imdb_tag = f" ({html.escape(str(meta['imdbId']))})" if meta.get("imdbId") else ""
        size_tag = f" ({file_size})" if file_size else ""
        ch_q = f"?ch={channel_id}" if channel_id else ""
        watch_link = (base + f"/watch/{target_msg.id}{ch_q}") if base else f"/watch/{target_msg.id}{ch_q}"
        reply_markup = (
            InlineKeyboardMarkup(
                [[InlineKeyboardButton("🗑️ Delete File", callback_data=f"del_pick:{fb_key}")]]
            )
            if fb_key
            else None
        )
        ch_line = f"📢 <b>Channel:</b> {html.escape(channel_label)}\n" if channel_label else ""
        text = (
            f"<b>{html.escape(header_label)}</b>\n"
            f"{ch_line}"
            f"★ <b>IMDb Rating:</b> {meta['imdbRating']}/10{imdb_tag}\n"
            f"🎬 <b>Movie Name:</b> {html.escape(str(meta['title']))} ({meta['year']})\n"
            f"🎭 <b>Genre:</b> {html.escape(str(meta['genres']))}\n"
            f"🌟 <b>Cast:</b> {html.escape(str(meta['cast'] or 'N/A'))}\n"
            f"⏱️ <b>Runtime:</b> {html.escape(str(meta['runtime'] or 'N/A'))}\n"
            f"🌍 <b>Country:</b> {html.escape(str(meta['country'] or 'N/A'))}\n"
            f"🗣️ <b>Original Language:</b> {html.escape(str(meta['originalLanguage']))}\n"
            f"🎥 <b>Director:</b> {html.escape(str(meta['director'] or 'N/A'))}\n"
            f"✍️ <b>Writer:</b> {html.escape(str(meta['writer'] or 'N/A'))}\n"
            f"🔊 <b>Language:</b> {html.escape(str(meta['language']))}\n"
            f"📀 <b>Quality:</b> {meta['quality']}\n"
            f"📁 <b>Format:</b> {file_format}{size_tag}\n"
            f"🔑 <b>Firebase Key:</b> <code>{fb_key or 'saved'}</code>\n"
            f"▶️ <b>Watch URL:</b> {html.escape(watch_link)}"
            f"{extra_note}"
        )
        return text, reply_markup

    async def _run_bulk_index(
        client: Client,
        status_msg: Message,
        admin_chat_id: int,
        sources: list[tuple[int | str, int, int]],
    ) -> None:
        stop_flag = asyncio.Event()
        _INDEX_STOP_FLAGS[admin_chat_id] = stop_flag
        stop_markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🛑 Stop Indexing", callback_data=f"stop_index:{admin_chat_id}")]]
        )

        try:
            settings = await fb.get_settings()
            storage_channels = await fb.get_storage_channels(settings)
            storage_set = set(storage_channels)
            primary_storage_id = Config.STORAGE_CHANNEL_ID or (storage_channels[0] if storage_channels else 0)

            if primary_storage_id:
                try:
                    await client.get_chat(primary_storage_id)
                except Exception:
                    pass

            # Snapshot already indexed (channelId, msgId) + unique IDs in memory-light $key chunks
            known_targets, known_unique_ids = await fb.get_existing_movie_keys_chunked(_extract_all_msg_targets)

            auto_caption = str(settings.get("autoCaption") or "").strip()
            auto_caption_enabled = bool(auto_caption and settings.get("autoCaptionEnabled", True))
            forced_category = str(settings.get("defaultCategory") or "").strip()

            scanned = 0
            indexed = 0
            skipped_dup = 0
            skipped_non_media = 0
            failed = 0
            last_fb_error = ""
            fatal_fb_stop = False
            last_edit_ts = 0.0
            scanned_channels: list[str] = []

            for source_idx, (source_chat, raw_start_id, raw_end_id) in enumerate(sources, start=1):
                if stop_flag.is_set() or fatal_fb_stop:
                    break
                try:
                    src_chat_obj = await client.get_chat(source_chat)
                    source_chat_id = int(src_chat_obj.id)
                    source_title = str(getattr(src_chat_obj, "title", None) or source_chat)
                except Exception as chat_exc:
                    if len(sources) == 1:
                        await status_msg.edit_text(
                            f"❌ Unable to access source channel <code>{html.escape(str(source_chat))}</code>:\n"
                            f"<code>{html.escape(str(chat_exc))}</code>\n\n"
                            f"Make sure the bot is an Administrator in that channel."
                        )
                        return
                    scanned_channels.append(f"❌ {source_chat} (no access)")
                    failed += 1
                    continue

                end_id = raw_end_id
                start_id = raw_start_id
                if end_id <= 0:
                    end_id = await _detect_latest_msg_id(client, source_chat_id)
                    if end_id <= 0:
                        if len(sources) == 1:
                            await status_msg.edit_text(
                                f"❌ Could not auto-detect the last message ID for <b>{html.escape(source_title)}</b>.\n"
                                f"Send: <code>/autoadd https://t.me/c/{str(source_chat_id).removeprefix('-100')}/LAST_MSG_ID</code>"
                            )
                            return
                        scanned_channels.append(f"⚠️ {source_title} (could not detect last ID)")
                        continue
                if start_id > end_id:
                    start_id, end_id = end_id, start_id

                scanned_channels.append(f"✅ {source_title} ({start_id}→{end_id})")
                same_as_storage = bool(source_chat_id in storage_set)

                batch_size = 100
                for batch_start in range(start_id, end_id + 1, batch_size):
                    if stop_flag.is_set() or fatal_fb_stop:
                        break
                    batch_end = min(end_id, batch_start + batch_size - 1)
                    batch_ids = list(range(batch_start, batch_end + 1))

                    messages: list[Message] = []
                    while not stop_flag.is_set():
                        try:
                            fetched = await client.get_messages(source_chat_id, batch_ids)
                            messages = fetched if isinstance(fetched, list) else [fetched]
                            break
                        except FloodWait as fw:
                            wait_s = int(getattr(fw, "value", 10)) + 2
                            try:
                                await status_msg.edit_text(
                                    f"⏳ <b>FloodWait: sleeping {wait_s}s...</b>\n"
                                    f"• Source ({source_idx}/{len(sources)}): <b>{html.escape(source_title)}</b>\n"
                                    f"• Scanned: <b>{scanned}</b> | Indexed: <b>{indexed}</b>",
                                    reply_markup=stop_markup,
                                )
                            except Exception:
                                pass
                            await asyncio.sleep(wait_s)
                        except Exception as fetch_exc:
                            print(f"[BulkIndexFetchError] {batch_start}-{batch_end}: {fetch_exc}")
                            failed += len(batch_ids)
                            messages = []
                            break

                    for msg in messages:
                        if stop_flag.is_set() or fatal_fb_stop:
                            break
                        scanned += 1
                        if not msg or getattr(msg, "empty", False):
                            skipped_non_media += 1
                            continue
                        media = getattr(msg, "video", None) or getattr(msg, "document", None)
                        if not _is_video_media(msg, media):
                            skipped_non_media += 1
                            continue

                        file_unique_id = str(getattr(media, "file_unique_id", "") or "").strip()
                        if (same_as_storage and (source_chat_id, msg.id) in known_targets) or (
                            file_unique_id and file_unique_id in known_unique_ids
                        ):
                            skipped_dup += 1
                            continue

                        original_caption = (msg.caption or "").strip()
                        final_caption = original_caption
                        appended_caption = ""
                        if auto_caption_enabled and auto_caption not in original_caption:
                            final_caption = f"{original_caption}\n\n{auto_caption}".strip() if original_caption else auto_caption
                            appended_caption = auto_caption

                        target_msg = msg
                        dest_channel_id = source_chat_id if same_as_storage else (primary_storage_id or source_chat_id)
                        if not same_as_storage and primary_storage_id:
                            while not stop_flag.is_set():
                                try:
                                    copied = await msg.copy(
                                        primary_storage_id,
                                        caption=final_caption or None,
                                    )
                                    if copied:
                                        target_msg = copied
                                        _RECENTLY_HANDLED_STORAGE_IDS.add((primary_storage_id, copied.id))
                                    break
                                except FloodWait as fw:
                                    await asyncio.sleep(int(getattr(fw, "value", 5)) + 1)
                                except Exception as copy_exc:
                                    print(f"[BulkIndexCopyError] msg={msg.id}: {copy_exc}")
                                    target_msg = None
                                    break
                            if target_msg is None:
                                failed += 1
                                continue
                            await asyncio.sleep(3.1)

                        now_ms = int(time.time() * 1000)
                        created_ms = now_ms - max(0, end_id - msg.id) * 100

                        try:
                            fb_key, _meta, _size, _fmt, _base = await _index_media_record(
                                media=media,
                                target_msg=target_msg,
                                original_caption=original_caption,
                                final_caption=final_caption,
                                appended_caption=appended_caption,
                                created_at_ms=created_ms,
                                source_channel_id=dest_channel_id,
                                forced_category=forced_category,
                            )
                            if fb_key:
                                indexed += 1
                                known_targets.add((dest_channel_id, target_msg.id))
                                if file_unique_id:
                                    known_unique_ids.add(file_unique_id)
                            else:
                                failed += 1
                                db_lbl = "MongoDB" if fb.db_mode == "mongodb" else "Firebase"
                                last_fb_error = fb.last_error or f"Unknown {db_lbl} error"
                                if any(code in last_fb_error for code in ("HTTP 401", "HTTP 402", "HTTP 403", "Payment Required", "Permission denied")):
                                    fatal_fb_stop = True
                                    break
                        except Exception as idx_exc:
                            print(f"[BulkIndexItemError] msg={msg.id}: {idx_exc}")
                            failed += 1
                            last_fb_error = str(idx_exc)

                        now_ts = time.time()
                        if now_ts - last_edit_ts >= 4.0:
                            last_edit_ts = now_ts
                            try:
                                await status_msg.edit_text(
                                    f"⚡ <b>Bulk Auto-Index Running...</b>\n\n"
                                    f"📢 <b>Channel ({source_idx}/{len(sources)}):</b> {html.escape(source_title)}\n"
                                    f"🔍 <b>Scanned:</b> <code>{scanned}</code> messages\n"
                                    f"✅ <b>Newly Indexed:</b> <b>{indexed}</b> files\n"
                                    f"⏭️ <b>Skipped (Duplicates):</b> {skipped_dup}\n"
                                    f"💬 <b>Non-video / Empty:</b> {skipped_non_media}\n"
                                    f"⚠️ <b>Failed:</b> {failed}",
                                    reply_markup=stop_markup,
                                )
                            except Exception:
                                pass

            db_lbl = "MongoDB" if fb.db_mode == "mongodb" else "Firebase"
            state_title = (
                f"⚠️ <b>Bulk Auto-Index Stopped ({db_lbl} Error)!</b>"
                if fatal_fb_stop
                else ("🛑 <b>Bulk Auto-Index Stopped!</b>" if stop_flag.is_set() else "✅ <b>Bulk Auto-Index Complete!</b>")
            )
            ch_summary = "\n".join(html.escape(s) for s in scanned_channels) if scanned_channels else "None"
            err_line = (
                f"\n\n❗ <b>Last {db_lbl} Error:</b> <code>{html.escape(last_fb_error[:200])}</code>"
                if last_fb_error
                else ""
            )
            await status_msg.edit_text(
                f"{state_title}\n\n"
                f"📢 <b>Channels:</b>\n{ch_summary}\n\n"
                f"🔍 <b>Messages Scanned:</b> <code>{scanned}</code>\n"
                f"✅ <b>Newly Indexed to Website:</b> <b>{indexed}</b> files\n"
                f"⏭️ <b>Already Indexed (Skipped):</b> {skipped_dup}\n"
                f"💬 <b>Non-video / Empty:</b> {skipped_non_media}\n"
                f"⚠️ <b>Failed:</b> {failed}"
                f"{err_line}"
            )
        except Exception as exc:
            traceback.print_exc()
            try:
                await status_msg.edit_text(f"❌ Bulk Auto-Index error: <code>{html.escape(str(exc))}</code>")
            except Exception:
                pass
        finally:
            _INDEX_STOP_FLAGS.pop(admin_chat_id, None)
            _INDEX_TASKS.pop(admin_chat_id, None)
            if len(_RECENTLY_HANDLED_STORAGE_IDS) > 5000:
                _RECENTLY_HANDLED_STORAGE_IDS.clear()

    @app.on_message(filters.command(["autoadd", "index", "indexall", "indexchannel"]))
    async def cmd_autoadd(client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")

        admin_chat_id = message.chat.id
        existing_task = _INDEX_TASKS.get(admin_chat_id)
        if existing_task and not existing_task.done():
            return await message.reply_text(
                "⚡ A bulk indexing job is already running in this chat.\nUse /stopindex to cancel it first."
            )

        args = (message.text or "").split()[1:]
        source_chat: Optional[int | str] = None
        start_id = 1
        end_id = 0
        index_all_storages = False

        # Mode 1: Reply to any forwarded channel post
        replied = message.reply_to_message
        fwd_chat_id = _extract_forward_chat_id(replied)
        if fwd_chat_id:
            source_chat = fwd_chat_id
            if replied and getattr(replied, "forward_from_message_id", None):
                end_id = int(replied.forward_from_message_id)

        # Mode 2: Parse CLI args (/autoadd [all | <link|channel> [start_id] [end_id]])
        if args:
            first = args[0].strip()
            if first.lower() == "all":
                index_all_storages = True
            else:
                link_chat, link_msg_id = _parse_tme_link(first)
                if link_chat is not None and link_msg_id:
                    source_chat = link_chat
                    end_id = link_msg_id
                    if len(args) >= 2 and args[1].isdigit():
                        start_id = max(1, int(args[1]))
                elif "-" in first and not first.startswith("-100") and all(p.isdigit() for p in first.split("-", 1)):
                    a, b = first.split("-", 1)
                    start_id = max(1, int(a))
                    end_id = max(start_id, int(b))
                elif len(args) >= 2 and first.isdigit() and args[1].isdigit():
                    start_id = max(1, int(first))
                    end_id = max(start_id, int(args[1]))
                elif len(args) == 1 and first.isdigit():
                    end_id = max(1, int(first))
                else:
                    source_chat = _normalize_chat_ref(first)
                    if len(args) >= 2 and args[1].isdigit():
                        val1 = max(1, int(args[1]))
                        if len(args) >= 3 and args[2].isdigit():
                            start_id = val1
                            end_id = max(start_id, int(args[2]))
                        else:
                            end_id = val1

        storage_channels = await fb.get_storage_channels()
        sources: list[tuple[int | str, int, int]] = []
        if index_all_storages or (source_chat is None):
            if not storage_channels:
                return await message.reply_text(
                    "Koi bhi Storage Channel configured nahi hai.\n\n"
                    "• Apne channel mein <code>/addstorage</code> post karein, YA\n"
                    "• Kisi channel post ka link bhejein: <code>/autoadd https://t.me/c/123456789/500</code>"
                )
            if len(storage_channels) == 1:
                sc = storage_channels[0]
                if end_id <= 0:
                    end_id = await _detect_latest_msg_id(client, sc)
                    if end_id <= 0:
                        return await message.reply_text(
                            "Could not auto-detect the last message ID for that channel.\n\n"
                            "<b>Easy way:</b> Copy the link of the LAST movie post in your channel and send:\n"
                            "<code>/autoadd https://t.me/c/YOUR_CHANNEL/LAST_MSG_ID</code>\n"
                            "or forward the last post to me and reply with <code>/autoadd</code>!"
                        )
                sources = [(sc, start_id, end_id)]
            else:
                sources = [(sc, 1, 0) for sc in storage_channels]
        else:
            if end_id <= 0:
                probed_id = await _detect_latest_msg_id(client, source_chat)
                if probed_id <= 0:
                    return await message.reply_text(
                        "Could not auto-detect the last message ID for that channel.\n\n"
                        "<b>Easy way:</b> Copy the link of the LAST movie post in your channel and send:\n"
                        "<code>/autoadd https://t.me/c/YOUR_CHANNEL/LAST_MSG_ID</code>\n"
                        "or forward the last post to me and reply with <code>/autoadd</code>!"
                    )
                end_id = probed_id
            if start_id > end_id:
                start_id, end_id = end_id, start_id
            sources = [(source_chat, start_id, end_id)]

        desc_sources = (
            f"{len(sources)} Storage Channels"
            if len(sources) > 1
            else f"<code>{html.escape(str(sources[0][0]))}</code> (<code>{sources[0][1]} → {sources[0][2]}</code>)"
        )
        status_msg = await message.reply_text(
            f"🚀 <b>Starting Bulk Channel Auto-Index...</b>\n"
            f"• Target: {desc_sources}",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🛑 Stop Indexing", callback_data=f"stop_index:{admin_chat_id}")]]
            ),
        )
        task = asyncio.create_task(
            _run_bulk_index(client, status_msg, admin_chat_id, sources)
        )
        _INDEX_TASKS[admin_chat_id] = task

    @app.on_message(filters.command(["marknew", "locknew", "setnew", "reset4days"]))
    async def cmd_marknew(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        parts = (message.text or "").split()
        limit = 0
        if len(parts) >= 2 and parts[1].isdigit():
            limit = max(1, int(parts[1]))

        status_msg = await message.reply_text("Updating upload timestamps to today on indexed files...")
        updated = await fb.mark_all_as_new(limit=limit)
        if updated == 0:
            return await status_msg.edit_text("No indexed movies found in catalog.")
        scope = f"latest <b>{updated}</b>" if limit > 0 else f"all <b>{updated}</b>"
        await status_msg.edit_text(
            f"✅ Updated {scope} files as <b>Newly Added Today</b>!\n\n"
            "• Sabhi updated videos ab Latest Uploads order mein top par dikhengi."
        )

    @app.on_message(filters.command("stopindex"))
    async def cmd_stopindex(_client: Client, message: Message) -> None:
        if not is_admin(message.from_user.id if message.from_user else None):
            return await message.reply_text("Unauthorized.")
        flag = _INDEX_STOP_FLAGS.get(message.chat.id)
        if flag:
            flag.set()
            await message.reply_text("🛑 Stopping bulk auto-index after current batch...")
        else:
            await message.reply_text("No active bulk indexing job is running right now.")

    @app.on_callback_query(filters.regex(r"^stop_index:(\d+)$"))
    async def handle_stop_index_cb(_client: Client, query: CallbackQuery) -> None:
        if not is_admin(query.from_user.id if query.from_user else None):
            return await query.answer("Admin only.", show_alert=True)
        chat_id_str = (query.data or "").split(":", 1)[1]
        flag = _INDEX_STOP_FLAGS.get(int(chat_id_str))
        if flag:
            flag.set()
            await query.answer("Stopping bulk indexing...", show_alert=True)
        else:
            await query.answer("Indexing already finished.", show_alert=True)

    # --- Auto-Index Listener for ALL Storage Channels + Admin PM Uploads ---
    @app.on_message(filters.video | filters.document)
    async def auto_index_media(client: Client, message: Message) -> None:
        try:
            chat_id = message.chat.id if message.chat else 0
            from_uid = message.from_user.id if message.from_user else 0

            settings = await fb.get_settings()
            storage_channels = await fb.get_storage_channels(settings)
            primary_storage_id = Config.STORAGE_CHANNEL_ID or (storage_channels[0] if storage_channels else 0)

            is_storage = bool(chat_id and chat_id in storage_channels)
            is_admin_pm = bool(message.chat and message.chat.type.name == "PRIVATE" and is_admin(from_uid))
            if not (is_storage or is_admin_pm):
                return

            if is_storage and (chat_id, message.id) in _RECENTLY_HANDLED_STORAGE_IDS:
                _RECENTLY_HANDLED_STORAGE_IDS.discard((chat_id, message.id))
                return

            media = message.video or message.document
            if not _is_video_media(message, media):
                return

            auto_caption = str(settings.get("autoCaption") or "").strip()
            auto_caption_enabled = bool(auto_caption and settings.get("autoCaptionEnabled", True))
            original_caption = (message.caption or "").strip()

            final_caption = original_caption
            appended_caption = ""
            if auto_caption_enabled and auto_caption not in original_caption:
                final_caption = f"{original_caption}\n\n{auto_caption}".strip() if original_caption else auto_caption
                appended_caption = auto_caption

            # Ensure target storage channel peer is resolved before copying or editing
            dest_channel_id = chat_id if is_storage else primary_storage_id
            if dest_channel_id:
                try:
                    await client.resolve_peer(dest_channel_id)
                except Exception:
                    try:
                        await client.get_chat(dest_channel_id)
                    except Exception:
                        pass

            # Forward/copy to primary storage channel if sent via Admin PM
            target_msg = message
            copy_warning = ""
            if is_admin_pm and primary_storage_id:
                try:
                    copied = await message.copy(
                        primary_storage_id,
                        caption=final_caption or None,
                    )
                    if copied:
                        _RECENTLY_HANDLED_STORAGE_IDS.add((primary_storage_id, copied.id))
                        target_msg = copied
                except Exception as copy_exc:
                    copy_warning = f"\n<i>Warning: Could not copy to Storage Channel ({copy_exc}). Make sure bot is Admin there.</i>"
            elif is_storage and auto_caption_enabled and appended_caption:
                try:
                    await client.edit_message_caption(
                        chat_id=chat_id,
                        message_id=target_msg.id,
                        caption=final_caption,
                    )
                except Exception:
                    pass

            fb_key, meta, file_size, file_format, base = await _index_media_record(
                media=media,
                target_msg=target_msg,
                original_caption=original_caption,
                final_caption=final_caption,
                appended_caption=appended_caption,
                source_channel_id=dest_channel_id,
                forced_category=str(settings.get("defaultCategory") or "").strip(),
            )
            quality = meta["quality"]
            if not fb_key:
                db_lbl = "MongoDB" if fb.db_mode == "mongodb" else "Firebase"
                err_detail = fb.last_error or f"Unknown {db_lbl} write error"
                print(
                    f"[AutoIndexError] Failed to save '{meta['title']}' ({quality}, ch={dest_channel_id}) to {db_lbl}: {err_detail}"
                )
                fail_text = (
                    f"❌ <b>{db_lbl} Save Failed!</b>\n"
                    f"• <b>Title:</b> {html.escape(str(meta['title']))} ({quality})\n"
                    f"• <b>Reason:</b> <code>{html.escape(err_detail[:220])}</code>"
                )
                if is_admin_pm:
                    try:
                        await message.reply_text(fail_text, disable_web_page_preview=True)
                    except Exception:
                        pass
                elif is_storage:
                    notify_targets = [Config.OWNER_ID] if Config.OWNER_ID else sorted(Config.ADMIN_IDS)
                    for admin_id in notify_targets:
                        if not admin_id:
                            continue
                        try:
                            await client.send_message(chat_id=admin_id, text=fail_text, disable_web_page_preview=True)
                        except Exception:
                            pass
                return

            print(
                f"[AutoIndex] Indexed '{meta['title']}' ({quality}, {file_format}, ch={dest_channel_id}, TMDB={meta['matched']}) -> key={fb_key}"
            )
            if is_admin_pm:
                card_text, reply_markup = _build_indexed_card(
                    fb_key=fb_key,
                    meta=meta,
                    target_msg=target_msg,
                    channel_id=dest_channel_id,
                    file_size=file_size,
                    file_format=file_format,
                    base=base,
                    header_label="Movie / Film Info (Auto-Indexed):",
                    extra_note=copy_warning,
                )
                try:
                    await message.reply_text(
                        card_text,
                        reply_markup=reply_markup,
                        disable_web_page_preview=True,
                    )
                except Exception as reply_exc:
                    print(f"[AutoIndexReplyWarning] {reply_exc}")
            elif is_storage:
                channel_title = str(getattr(message.chat, "title", None) or chat_id)
                card_text, reply_markup = _build_indexed_card(
                    fb_key=fb_key,
                    meta=meta,
                    target_msg=target_msg,
                    channel_id=dest_channel_id,
                    file_size=file_size,
                    file_format=file_format,
                    base=base,
                    header_label="✅ Auto-Indexed from Storage Channel:",
                    channel_label=f"{channel_title} ({chat_id})",
                )
                notify_targets = [Config.OWNER_ID] if Config.OWNER_ID else sorted(Config.ADMIN_IDS)
                for admin_id in notify_targets:
                    if not admin_id:
                        continue
                    try:
                        await client.send_message(
                            chat_id=admin_id,
                            text=card_text,
                            reply_markup=reply_markup,
                            disable_web_page_preview=True,
                        )
                    except Exception:
                        pass
        except Exception as exc:
            print(f"[AutoIndexError] {exc}")
            traceback.print_exc()
