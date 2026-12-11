import asyncio
import base64
import hashlib
import hmac
import html
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, urlencode, urlparse

import aiohttp
from aiohttp import web
from pyrogram import Client
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .catalog_sync import sync_firebase_catalog
from .config import Config
from .firebase_client import FirebaseClient


def _find_dist_dir() -> Path:
    candidates = [
        Path(__file__).resolve().parent.parent / "dist",
        Path(__file__).resolve().parent.parent.parent / "dist",
    ]
    for c in candidates:
        if c.exists() and (c / "index.html").exists():
            return c
    return candidates[0]


def _sign_token(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(Config.LINK_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{sig}"


def _verify_token(token: str) -> Optional[dict[str, Any]]:
    if "." not in token:
        return None
    encoded, sig = token.split(".", 1)
    expected = hmac.new(Config.LINK_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        return None


def _timing_safe_eq(a: str, b: str) -> bool:
    ha = hashlib.sha256(a.encode("utf-8")).digest()
    hb = hashlib.sha256(b.encode("utf-8")).digest()
    return hmac.compare_digest(ha, hb)


def _is_safe_external_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1", "169.254.169.254") or host.endswith(".local"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        except ValueError:
            pass
        return True
    except Exception:
        return False


def _sanitize_user_key(raw: str) -> str:
    trimmed = raw.strip()
    if trimmed.isdigit() and 5 <= len(trimmed) <= 20:
        return trimmed
    cleaned = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in trimmed.lower())
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned[:64] or "guest_user"


def _effective_base_url(request: web.Request) -> str:
    if Config.BASE_URL:
        return Config.BASE_URL
    proto = request.headers.get("X-Forwarded-Proto", request.scheme or "https")
    host = request.headers.get("X-Forwarded-Host", request.host)
    return f"{proto}://{host}"


async def _get_active_password(fb: FirebaseClient) -> tuple[str, int]:
    settings = await fb.get_settings()
    rtdb_pass = str(settings.get("userPassword") or "").strip()
    updated_at = int(settings.get("passwordUpdatedAt") or 0)
    if rtdb_pass:
        return rtdb_pass, updated_at or 1
    if "userPassword" in settings and settings.get("userPassword") == "":
        return "", updated_at
    if Config.SITE_ACCESS_PASSWORD:
        return Config.SITE_ACCESS_PASSWORD, updated_at or 1
    return "", updated_at


def _is_premium_enabled(settings: dict[str, Any]) -> bool:
    if "premiumEnabled" in settings and isinstance(settings.get("premiumEnabled"), bool):
        return bool(settings.get("premiumEnabled"))
    return Config.PREMIUM_ENABLED


def _is_verification_enabled(settings: dict[str, Any]) -> bool:
    if "verificationEnabled" in settings:
        return bool(settings.get("verificationEnabled"))
    return Config.VERIFICATION_ENABLED


SERVER_PREMIUM_PLANS: dict[str, dict[str, Any]] = {
    "1w": {"id": "1w", "label": "1 Week Plan", "days": 7, "price": 20},
    "1m": {"id": "1m", "label": "1 Month Plan", "days": 30, "price": 50},
    "2m": {"id": "2m", "label": "2 Months Plan", "days": 60, "price": 90},
    "3m": {"id": "3m", "label": "3 Months Plan", "days": 90, "price": 150},
}


def _get_free_delay_days(_settings: dict[str, Any]) -> int:
    # 2-day delay lock retired in favor of 5-free-videos / 50-daily-premium quota
    return 0


async def _send_owner_message(
    bot: Client,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> bool:
    sent = False
    for admin_id in Config.ADMIN_IDS:
        try:
            await bot.send_message(
                chat_id=admin_id,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
            sent = True
        except Exception:
            continue
    return sent


@web.middleware
async def _cors_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization, Range",
        "Access-Control-Expose-Headers": "Content-Range, Content-Length, Accept-Ranges",
        "Access-Control-Max-Age": "86400",
    }
    if request.method == "OPTIONS":
        return web.Response(status=204, headers=cors_headers)
    try:
        resp = await handler(request)
    except web.HTTPException as exc:
        resp = exc
    for k, v in cors_headers.items():
        resp.headers.setdefault(k, v)
    return resp


def create_web_app(bot: Client, fb: FirebaseClient) -> web.Application:
    app = web.Application(middlewares=[_cors_middleware])
    dist_dir = _find_dist_dir()
    local_verifications: dict[str, dict[str, Any]] = {}

    last_catalog_sync_ts = 0.0

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "service": "hot-in-hot",
                "dbMode": fb.db_mode,
                "timestamp": int(time.time() * 1000),
            }
        )

    def _sanitize_public_settings(settings: dict[str, Any]) -> dict[str, Any]:
        safe_keys = (
            "baseUrl",
            "botUsername",
            "upiId",
            "paymentQrUrl",
            "paymentQrImageUrl",
            "howToVerifyUrl",
            "howToVerifyVideoUrl",
            "adminWhatsappNumber",
            "adminTelegramUsername",
            "telegramChannelUrl",
            "instagramUrl",
            "feedbackChannelUrl",
            "premiumEnabled",
            "verificationEnabled",
            "freeVideoLimit",
            "premiumDailyLimit",
            "cashfreeAppId",
            "cashfreeEnv",
            "razorpayKeyId",
            "passwordUpdatedAt",
            "userSongs",
            "commentNotice",
        )
        out = {k: settings[k] for k in safe_keys if k in settings}
        out["freeDelayDays"] = 0
        out["hasPassword"] = bool(str(settings.get("userPassword") or Config.SITE_ACCESS_PASSWORD or "").strip())
        return out

    async def handle_catalog(request: web.Request) -> web.Response:
        try:
            tail = int(request.query.get("tail") or 0)
        except ValueError:
            tail = 0
        try:
            limit = int(request.query.get("limit") or 0)
        except ValueError:
            limit = 0
        try:
            before = int(request.query.get("before") or 0)
        except ValueError:
            before = 0

        if tail > 0:
            tail = max(1, min(100, tail))
            movies = await fb.get_catalog_page(tail=tail)
            return web.json_response({"ok": True, "dbMode": fb.db_mode, "movies": movies})

        limit = max(0, min(1000, limit)) if limit > 0 else 0
        movies = await fb.get_catalog_page(limit=limit, before_created_at=before)
        next_before = 0
        if movies and limit > 0 and len(movies) >= limit:
            created_vals = [int(v.get("createdAt") or 0) for v in movies.values() if isinstance(v, dict)]
            positive_vals = [c for c in created_vals if c > 0]
            if positive_vals:
                next_before = min(positive_vals)

        if before > 0:
            return web.json_response(
                {
                    "ok": True,
                    "dbMode": fb.db_mode,
                    "movies": movies,
                    "nextBefore": next_before,
                }
            )

        cats, raw_settings = await asyncio.gather(fb.get("categories"), fb.get_settings())
        return web.json_response(
            {
                "ok": True,
                "dbMode": fb.db_mode,
                "movies": movies,
                "categories": cats if isinstance(cats, dict) else {},
                "settings": _sanitize_public_settings(raw_settings if isinstance(raw_settings, dict) else {}),
                "nextBefore": next_before,
            }
        )

    async def handle_catalog_sync(_request: web.Request) -> web.Response:
        nonlocal last_catalog_sync_ts
        if not Config.TMDB_API_KEY:
            return web.json_response({"ok": False, "enriched": 0, "message": "TMDB_API_KEY not configured."})
        now_ts = time.monotonic()
        if (now_ts - last_catalog_sync_ts) < 120.0:
            return web.json_response({"ok": True, "enriched": 0, "throttled": True})
        last_catalog_sync_ts = now_ts
        stats = await sync_firebase_catalog(fb, force=False, max_items=25, tail_only=True)
        return web.json_response({"ok": True, **stats})

    def _parse_public_tme_channel(raw_url: str) -> str:
        val = str(raw_url or "").strip()
        if not val:
            return ""
        m_priv = re.search(r"t\.me/c/(\d+)", val)
        if m_priv:
            return f"-100{m_priv.group(1)}"
        m_pub = re.search(r"t\.me/([A-Za-z0-9_]{4,})", val)
        if m_pub and m_pub.group(1).lower() not in ("c", "s", "joinchat", "addstickers"):
            return f"@{m_pub.group(1)}"
        return ""

    async def _send_target_channel(
        raw_target: str,
        text: str,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> tuple[bool, str]:
        target = raw_target.strip()
        if not target:
            return False, "not_configured"
        parsed_url = _parse_public_tme_channel(target) if "t.me/" in target else ""
        resolved = parsed_url or target
        if resolved.lstrip("-").isdigit():
            num = int(resolved)
            chat_target: int | str = int(f"-100{num}") if num > 0 else num
        else:
            chat_target = resolved if resolved.startswith("@") else f"@{resolved}"
        try:
            await bot.send_message(
                chat_id=chat_target,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
            return True, ""
        except Exception as exc:
            try:
                await bot.get_chat(chat_target)
                await bot.send_message(
                    chat_id=chat_target,
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True,
                )
                return True, ""
            except Exception as exc2:
                err_msg = str(exc2 or exc)
                print(f"[ChannelNotifyError] target={chat_target}: {err_msg}")
                return False, err_msg

    def _get_approval_channel_target(settings: dict[str, Any]) -> str:
        return str(
            settings.get("notificationChannelId")
            or Config.NOTIFICATION_CHANNEL_ID
            or settings.get("feedbackChannelId")
            or Config.FEEDBACK_CHANNEL_ID
            or _parse_public_tme_channel(str(settings.get("feedbackChannelUrl") or Config.FEEDBACK_CHANNEL_URL or ""))
            or ""
        ).strip()

    def _get_client_ip(request: web.Request) -> str:
        xff = request.headers.get("X-Forwarded-For", "").strip()
        if xff:
            return xff.split(",")[0].strip()[:64]
        return str(request.remote or "Unknown")[:64]

    def _describe_ua(ua: str) -> str:
        s = ua or ""
        sl = s.lower()
        if "android" in sl:
            os_lbl = "Android Mobile"
        elif "iphone" in sl or "ipad" in sl or "ipod" in sl:
            os_lbl = "iPhone / iOS"
        elif "windows" in sl:
            os_lbl = "Windows PC"
        elif "macintosh" in sl or "mac os" in sl:
            os_lbl = "Mac"
        elif "linux" in sl:
            os_lbl = "Linux"
        else:
            os_lbl = "Desktop"

        if "edg" in sl:
            br_lbl = "Edge"
        elif "opr" in sl or "opera" in sl:
            br_lbl = "Opera"
        elif "chrome" in sl or "crios" in sl:
            br_lbl = "Chrome"
        elif "firefox" in sl or "fxios" in sl:
            br_lbl = "Firefox"
        elif "safari" in sl:
            br_lbl = "Safari"
        else:
            br_lbl = "Browser"
        return f"{os_lbl} · {br_lbl}"

    async def _send_approval_alert(settings: dict[str, Any], text: str, reply_markup: Optional[InlineKeyboardMarkup] = None) -> bool:
        target_ch = _get_approval_channel_target(settings)
        sent_channel, ch_err = await _send_target_channel(target_ch, text, reply_markup=reply_markup)
        if sent_channel:
            return True
        hint = (
            "\n\n<i>💡 2nd channel pe bhejne ke liye apne channel mein bot ko Admin bana kar wahin <code>/setnotify</code> likhein.</i>"
            if ch_err == "not_configured"
            else f"\n\n<i>⚠️ Channel <code>{html.escape(target_ch)}</code> send failed ({html.escape(ch_err[:80])}). Ensure bot wahan Admin hai.</i>"
        )
        return await _send_owner_message(bot, text + hint, reply_markup=reply_markup)

    async def handle_config(_request: web.Request) -> web.Response:
        settings = await fb.get_settings()
        password, updated_at = await _get_active_password(fb)
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        cf_app_id, cf_secret, cf_env = await fb.get_cashfree_credentials(settings)
        rzp_key_id, rzp_key_secret, _ = await fb.get_razorpay_credentials(settings)
        return web.json_response(
            {
                "passwordRequired": bool(password),
                "passwordUpdatedAt": updated_at,
                "premiumEnabled": _is_premium_enabled(settings),
                "verificationEnabled": _is_verification_enabled(settings),
                "freeDelayDays": 0,
                "freeVideoLimit": free_limit,
                "premiumDailyLimit": daily_limit,
                "cashfreeEnabled": bool(cf_app_id and cf_secret),
                "cashfreeEnv": cf_env if cf_env in ("production", "sandbox") else "production",
                "razorpayEnabled": bool(rzp_key_id and rzp_key_secret),
                "razorpayKeyId": rzp_key_id if (rzp_key_id and rzp_key_secret) else "",
                "upiId": str(settings.get("upiId") or Config.UPI_ID or ""),
                "paymentQrImageUrl": str(settings.get("paymentQrUrl") or Config.PAYMENT_QR_IMAGE_URL or ""),
                "howToVerifyVideoUrl": str(settings.get("howToVerifyUrl") or Config.HOW_TO_VERIFY_VIDEO_URL or ""),
                "adminWhatsappNumber": str(settings.get("adminWhatsappNumber") or Config.ADMIN_WHATSAPP_NUMBER or ""),
                "adminTelegramUsername": str(
                    settings.get("adminTelegramUsername") or Config.ADMIN_TELEGRAM_USERNAME or "Prime_Movie_Request_bot"
                ).lstrip("@"),
                "telegramChannelUrl": str(settings.get("telegramChannelUrl") or Config.TELEGRAM_CHANNEL_URL),
                "instagramUrl": str(settings.get("instagramUrl") or Config.INSTAGRAM_URL or ""),
                "feedbackChannelUrl": str(settings.get("feedbackChannelUrl") or Config.FEEDBACK_CHANNEL_URL or ""),
                "botUsername": str(settings.get("botUsername") or Config.BOT_USERNAME or "").lstrip("@"),
                "baseUrl": str(settings.get("baseUrl") or Config.BASE_URL or "").rstrip("/"),
                "firebaseDbUrl": Config.FIREBASE_DB_URL,
                "dbMode": fb.db_mode,
                "commentNotice": str(settings.get("commentNotice") or ""),
            }
        )

    async def handle_password_verify(request: web.Request) -> web.Response:
        body = await request.json()
        candidate = str(body.get("password") or "").strip()
        raw_user_key = str(body.get("userKey") or "").strip()
        site_origin = str(body.get("origin") or "").strip()[:120]
        password, updated_at = await _get_active_password(fb)

        if not password:
            token = _sign_token({"unlocked": True, "updatedAt": updated_at, "iat": int(time.time() * 1000)})
            return web.json_response({"valid": True, "token": token, "updatedAt": updated_at})

        if not candidate or not _timing_safe_eq(candidate, password):
            return web.json_response({"valid": False, "message": "Incorrect access password."}, status=401)

        now_ms = int(time.time() * 1000)
        token = _sign_token({"unlocked": True, "updatedAt": updated_at, "iat": now_ms})
        client_ip = _get_client_ip(request)
        device_label = _describe_ua(request.headers.get("User-Agent", ""))

        async def _notify_password_login() -> None:
            try:
                settings = await fb.get_settings()
                clean_key = _sanitize_user_key(raw_user_key) if raw_user_key else ""
                existing_user = await fb.get_user(clean_key) if clean_key else {}
                member_name = str(existing_user.get("name") or "").strip()
                member_email = str(existing_user.get("email") or "").strip()
                if member_name or member_email:
                    member_line = html.escape(member_name or clean_key)
                    if member_email:
                        member_line += f" (<code>{html.escape(member_email)}</code>)"
                else:
                    member_line = "Not signed into Member Profile yet"

                await fb.record_login_event(
                    {
                        "type": "password_unlock",
                        "userKey": clean_key,
                        "memberName": member_name,
                        "memberEmail": member_email,
                        "device": device_label,
                        "ip": client_ip,
                        "origin": site_origin,
                        "createdAt": now_ms,
                    }
                )
                formatted_time = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now_ms / 1000))
                lines = [
                    "<b>🔐 Website Password Login</b>",
                    "<b>Status:</b> ✅ Unlocked Successfully",
                    f"<b>Password Used:</b> <code>{html.escape(candidate)}</code>",
                    f"<b>Member Profile:</b> {member_line}",
                    f"<b>Device:</b> {html.escape(device_label)}",
                    f"<b>IP Address:</b> <code>{html.escape(client_ip)}</code>",
                    f"<b>Website:</b> {html.escape(site_origin)}" if site_origin else "",
                    f"<b>Time:</b> {formatted_time}",
                ]
                await _send_approval_alert(settings, "\n".join(x for x in lines if x))
            except Exception as exc:
                print(f"[PasswordLoginNotifyError] {exc}")

        asyncio.create_task(_notify_password_login())
        return web.json_response({"valid": True, "token": token, "updatedAt": updated_at})

    async def handle_password_status(request: web.Request) -> web.Response:
        auth = request.headers.get("Authorization", "")
        token = auth[7:].strip() if auth.startswith("Bearer ") else ""
        password, updated_at = await _get_active_password(fb)

        if not password:
            return web.json_response({"passwordRequired": False, "valid": True, "updatedAt": updated_at})
        if not token:
            return web.json_response({"passwordRequired": True, "valid": False, "updatedAt": updated_at})
        decoded = _verify_token(token)
        is_valid = bool(decoded and decoded.get("unlocked") and int(decoded.get("updatedAt") or 0) >= updated_at)
        return web.json_response({"passwordRequired": True, "valid": is_valid, "updatedAt": updated_at})

    async def handle_comment(request: web.Request) -> web.Response:
        body = await request.json()
        name = str(body.get("name") or "").strip()[:80]
        comment = str(body.get("comment") or "").strip()[:1200]
        source = str(body.get("source") or "website").strip()[:40]

        if not name or not comment:
            return web.json_response({"ok": False, "message": "Name and comment are required."}, status=400)

        now_ms = int(time.time() * 1000)
        await fb.save_comment({"name": name, "comment": comment, "source": source, "createdAt": now_ms})

        formatted_time = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now_ms / 1000))
        msg = (
            "<b>New Member Request / Comment</b>\n"
            f"<b>From:</b> {html.escape(name)}\n"
            f"<b>Source:</b> {html.escape(source)}\n"
            f"<b>Time:</b> {formatted_time}\n\n"
            f"<b>Message:</b>\n{html.escape(comment)}"
        )
        settings = await fb.get_settings()
        target_ch = str(
            settings.get("feedbackChannelId")
            or Config.FEEDBACK_CHANNEL_ID
            or settings.get("notificationChannelId")
            or Config.NOTIFICATION_CHANNEL_ID
            or _parse_public_tme_channel(str(settings.get("feedbackChannelUrl") or Config.FEEDBACK_CHANNEL_URL or ""))
            or ""
        ).strip()
        sent_channel, ch_err = await _send_target_channel(target_ch, msg)
        sent_owner = False
        if not sent_channel:
            hint = (
                "\n\n<i>💡 2nd channel pe bhejne ke liye apne channel mein bot ko Admin bana kar wahin <code>/setnotify</code> likhein.</i>"
                if ch_err == "not_configured"
                else f"\n\n<i>⚠️ Channel <code>{html.escape(target_ch)}</code> send failed ({html.escape(ch_err[:80])}). Ensure bot wahan Admin hai.</i>"
            )
            sent_owner = await _send_owner_message(bot, msg + hint)
        return web.json_response({"ok": True, "forwarded": sent_channel or sent_owner, "message": "Comment sent!"})

    def _extract_shortlink_url(raw_text: str) -> str:
        stripped = raw_text.strip()
        try:
            j = json.loads(stripped)
            if isinstance(j, dict):
                candidates = [
                    j.get("shortenedUrl"),
                    j.get("short_url"),
                    j.get("shortlink"),
                    j.get("shortUrl"),
                    j.get("url"),
                    j.get("link"),
                ]
                nested = j.get("data")
                if isinstance(nested, dict):
                    candidates.extend(
                        [
                            nested.get("shortenedUrl"),
                            nested.get("short_url"),
                            nested.get("shortlink"),
                            nested.get("shortUrl"),
                            nested.get("url"),
                            nested.get("link"),
                        ]
                    )
                for cand in candidates:
                    c_str = str(cand or "").strip()
                    if c_str and _is_safe_external_url(c_str):
                        return c_str
        except Exception:
            if stripped.startswith(("http://", "https://")) and _is_safe_external_url(stripped):
                return stripped
        return ""

    def _normalize_short_api_candidates(raw_api: str) -> list[str]:
        val = str(raw_api or "").strip()
        if not val:
            return []
        if not val.startswith(("http://", "https://")):
            val = f"https://{val.lstrip('/')}"
        parsed = urlparse(val)
        if not _is_safe_external_url(val):
            return []
        candidates = [val]
        if parsed.path in ("", "/"):
            candidates.append(f"{val.rstrip('/')}/api")
        return candidates

    async def handle_verify_create(request: web.Request) -> web.Response:
        try:
            try:
                settings = await fb.get_settings()
            except Exception as exc:
                print(f"[VerifyCreateWarn] Firebase get_settings failed: {exc}")
                settings = {}

            if not _is_verification_enabled(settings):
                return web.json_response(
                    {
                        "ok": False,
                        "message": "Shortlink verification is turned OFF by Admin. New uploads require VIP Premium; older uploads are free.",
                    },
                    status=403,
                )

            raw_short_api = (
                str(settings.get("shortlinkApiUrl") or "").strip()
                or Config.SHORTLINK_API_URL
                or (f"{Config.SHORTLINK_BASE_URL}/api" if Config.SHORTLINK_BASE_URL else "")
            )
            short_key = str(settings.get("shortlinkApiKey") or "").strip() or Config.SHORTLINK_API_KEY
            api_candidates = _normalize_short_api_candidates(raw_short_api)

            if not api_candidates or not short_key:
                return web.json_response(
                    {
                        "ok": False,
                        "message": "Verification shortlink provider is not configured. Please buy Premium or contact Admin.",
                    },
                    status=503,
                )

            token = secrets.token_hex(24)
            now_ms = int(time.time() * 1000)
            origin = _effective_base_url(request)
            callback_url = f"{origin}/verify-success?token={quote(token)}"

            short_url = ""
            last_err = ""
            headers = {
                "User-Agent": "Mozilla/5.0 (compatible; HotInHot/1.0)",
                "Accept": "application/json, text/plain, */*",
            }
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                for candidate_api in api_candidates:
                    sep = "&" if "?" in candidate_api else "?"
                    api_url = f"{candidate_api}{sep}{urlencode({'api': short_key, 'url': callback_url, 'format': 'json'})}"
                    try:
                        async with session.get(api_url, headers=headers, allow_redirects=True) as resp:
                            raw_text = await resp.text()
                            if resp.status == 200:
                                short_url = _extract_shortlink_url(raw_text)
                                if short_url and "/verify-success" not in short_url:
                                    break
                                last_err = f"Provider response did not include shortUrl ({raw_text[:120]})"
                            else:
                                last_err = f"Shortlink HTTP {resp.status}"
                                print(f"[VerifyCreateError] {candidate_api} -> HTTP {resp.status}: {raw_text[:200]}")
                    except Exception as exc:
                        last_err = str(exc)
                        print(f"[VerifyCreateError] Shortlink request failed ({candidate_api}): {exc}")

            if not short_url or "/verify-success" in short_url:
                return web.json_response(
                    {
                        "ok": False,
                        "message": f"Shortlink generator failed ({last_err or 'invalid response'}). Please try again or choose Premium.",
                    },
                    status=502,
                )

            record = {
                "token": token,
                "createdAt": now_ms,
                "verified": False,
                "shortlinkIssued": True,
                "shortUrl": short_url,
            }
            local_verifications[token] = record
            try:
                await fb.save_verification(token, record)
            except Exception as fb_exc:
                print(f"[VerifyCreateWarn] Firebase save_verification failed: {fb_exc}")

            return web.json_response({"ok": True, "token": token, "shortUrl": short_url})
        except Exception as exc:
            print(f"[VerifyCreateFatal] {exc}")
            return web.json_response(
                {
                    "ok": False,
                    "message": "Unable to prepare verification link right now. Please try again shortly.",
                },
                status=500,
            )

    async def handle_verify_callback(request: web.Request) -> web.Response:
        token = str(request.query.get("token") or "").strip()
        if not token:
            return web.json_response({"ok": False, "message": "Invalid verification token."}, status=400)

        record = local_verifications.get(token) or await fb.get_verification(token)
        if not record:
            return web.json_response({"ok": False, "message": "Verification session expired."}, status=404)

        if not record.get("shortlinkIssued"):
            return web.json_response(
                {"ok": False, "message": "Verification link was not completed through shortlink."},
                status=403,
            )

        now_ms = int(time.time() * 1000)
        created_at = int(record.get("createdAt") or 0)
        min_wait_ms = max(5, Config.MIN_VERIFY_SECONDS) * 1000

        if record.get("verified"):
            prev_verified_at = int(record.get("verifiedAt") or 0)
            prev_expires_at = int(record.get("expiresAt") or 0)
            # Allow idempotent reload within 20s (e.g. React StrictMode double fetch), block later replay
            if prev_verified_at and (now_ms - prev_verified_at) <= 20000 and prev_expires_at > now_ms:
                pass_token = _sign_token({"token": token, "verifiedAt": prev_verified_at, "expiresAt": prev_expires_at})
                return web.json_response(
                    {"ok": True, "token": token, "passToken": pass_token, "verifiedAt": prev_verified_at, "expiresAt": prev_expires_at}
                )
            return web.json_response(
                {"ok": False, "message": "This verification link has already been used. Please generate a fresh link."},
                status=403,
            )

        if created_at <= 0 or (now_ms - created_at) < min_wait_ms:
            return web.json_response(
                {"ok": False, "message": "Verification incomplete. Please complete all shortlink steps before returning."},
                status=403,
            )

        verified_at = now_ms
        expires_at = verified_at + 12 * 3600 * 1000
        record.update({"verified": True, "verifiedAt": verified_at, "expiresAt": expires_at})
        local_verifications[token] = record
        await fb.update_verification(token, {"verified": True, "verifiedAt": verified_at, "expiresAt": expires_at})

        pass_token = _sign_token({"token": token, "verifiedAt": verified_at, "expiresAt": expires_at})
        return web.json_response({"ok": True, "token": token, "passToken": pass_token, "verifiedAt": verified_at, "expiresAt": expires_at})

    async def handle_verify_status(request: web.Request) -> web.Response:
        pass_token = str(request.query.get("passToken") or "").strip()
        decoded = _verify_token(pass_token) if pass_token else None
        now_ms = int(time.time() * 1000)
        if not decoded or int(decoded.get("expiresAt") or 0) <= now_ms:
            return web.json_response({"verified": False})
        return web.json_response(
            {
                "verified": True,
                "verifiedAt": decoded.get("verifiedAt"),
                "expiresAt": decoded.get("expiresAt"),
            }
        )

    async def handle_premium_request(request: web.Request) -> web.Response:
        body = await request.json()
        name = str(body.get("name") or "").strip()[:80]
        email = str(body.get("email") or "").strip()[:120]
        telegram_user_id = str(body.get("telegramUserId") or "").strip()[:40]
        raw_user_key = str(body.get("userKey") or "").strip() or telegram_user_id or email or name
        user_key = _sanitize_user_key(raw_user_key)
        plan_label = str(body.get("planLabel") or "1 Month Plan").strip()[:50]
        days = max(1, min(365, int(body.get("days") or 30)))
        amount = max(1, int(body.get("amount") or 79))
        utr = str(body.get("utr") or "").strip()[:60] or "Not provided"

        if not name and not email and not telegram_user_id:
            return web.json_response({"ok": False, "message": "Telegram User ID, Name, or Email is required."}, status=400)

        req_id = secrets.token_hex(6)
        payload = {
            "requestId": req_id,
            "userKey": user_key,
            "telegramUserId": telegram_user_id,
            "name": name or telegram_user_id or user_key,
            "email": email,
            "planLabel": plan_label,
            "days": days,
            "amount": amount,
            "utr": utr,
            "status": "pending",
            "createdAt": int(time.time() * 1000),
        }
        await fb.save_premium_request(req_id, payload)

        msg_lines = [
            "<b>New Premium Plan Payment Request</b>",
            f"<b>User:</b> {html.escape(payload['name'])}",
            f"<b>User Key / ID:</b> <code>{html.escape(user_key)}</code>",
            f"<b>Telegram ID:</b> <code>{html.escape(telegram_user_id)}</code>" if telegram_user_id else "",
            f"<b>Email:</b> {html.escape(email)}" if email else "",
            f"<b>Plan:</b> {html.escape(plan_label)} ({days} Days)",
            f"<b>Amount:</b> ₹{amount}",
            f"<b>UTR / Ref:</b> <code>{html.escape(utr)}</code>",
            "",
            f"Approve command:\n<code>/giveprem {html.escape(user_key)} {days}</code>",
        ]
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(f"Approve ({days}d)", callback_data=f"approve_prem:{user_key}:{days}:{req_id}"),
                    InlineKeyboardButton("Reject", callback_data=f"reject_prem:{user_key}:{req_id}"),
                ]
            ]
        )
        msg_text = "\n".join(x for x in msg_lines if x)
        settings = await fb.get_settings()
        target_ch = str(
            settings.get("notificationChannelId")
            or Config.NOTIFICATION_CHANNEL_ID
            or settings.get("feedbackChannelId")
            or Config.FEEDBACK_CHANNEL_ID
            or _parse_public_tme_channel(str(settings.get("feedbackChannelUrl") or Config.FEEDBACK_CHANNEL_URL or ""))
            or ""
        ).strip()
        sent_channel, ch_err = await _send_target_channel(target_ch, msg_text, reply_markup=markup)
        if sent_channel:
            notified = True
        else:
            hint = (
                "\n\n<i>💡 2nd channel pe bhejne ke liye apne channel mein bot ko Admin bana kar wahin <code>/setnotify</code> likhein.</i>"
                if ch_err == "not_configured"
                else f"\n\n<i>⚠️ Channel <code>{html.escape(target_ch)}</code> send failed ({html.escape(ch_err[:80])}). Ensure bot wahan Admin hai.</i>"
            )
            notified = await _send_owner_message(bot, msg_text + hint, reply_markup=markup)
        return web.json_response({"ok": True, "requestId": req_id, "userKey": user_key, "notified": notified})

    async def handle_user_auth(request: web.Request) -> web.Response:
        body = await request.json()
        email = str(body.get("email") or "").strip()[:120]
        name = str(body.get("name") or "").strip()[:80]
        telegram_user_id = str(body.get("telegramUserId") or "").strip()[:40]
        site_origin = str(body.get("origin") or "").strip()[:120]
        if not email and not name and not telegram_user_id:
            return web.json_response({"ok": False, "message": "Name and Email are required."}, status=400)

        user_key = _sanitize_user_key(telegram_user_id or email or name)
        settings = await fb.get_settings()
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        existing = await fb.get_user(user_key)
        prem_status = await fb.check_premium(user_key)
        quota = fb.extract_user_quota_summary(existing, free_limit, daily_limit)
        now_ms = int(time.time() * 1000)

        liked_list = existing.get("likedMovies") if isinstance(existing.get("likedMovies"), list) else []
        history_list = existing.get("watchHistory") if isinstance(existing.get("watchHistory"), list) else []
        profile = {
            "userKey": user_key,
            "name": name or existing.get("name") or (email.split("@")[0] if email else "Member"),
            "email": email or existing.get("email") or "",
            "isPremium": prem_status["active"],
            "premiumPlan": prem_status["planLabel"],
            "premiumExpiresAt": prem_status["expiresAt"] or None,
            "freeUsed": quota["freeUsed"],
            "freeLimit": quota["freeLimit"],
            "dailyUsed": quota["dailyUsed"],
            "dailyLimit": quota["dailyLimit"],
            "freeVideoIds": quota["freeVideoIds"],
            "dailyVideoIds": quota["dailyVideoIds"],
            "dailyDate": quota["dailyDate"],
            "likedMovies": liked_list,
            "watchHistory": history_list,
        }

        is_new_member = not bool(existing)
        next_login_count = int(existing.get("loginCount") or 0) + 1
        client_ip = _get_client_ip(request)
        device_label = _describe_ua(request.headers.get("User-Agent", ""))

        patch_data: dict[str, Any] = {
            "userKey": user_key,
            "name": profile["name"],
            "email": profile["email"],
            "createdAt": int(existing.get("createdAt") or now_ms),
            "lastLoginAt": now_ms,
            "lastDevice": device_label,
            "lastIp": client_ip,
            "loginCount": next_login_count,
            "updatedAt": now_ms,
        }
        if telegram_user_id:
            patch_data["telegramUserId"] = telegram_user_id
        await fb.patch_user(user_key, patch_data)

        async def _notify_member_login() -> None:
            try:
                await fb.record_login_event(
                    {
                        "type": "member_profile",
                        "isNewMember": is_new_member,
                        "userKey": user_key,
                        "memberName": profile["name"],
                        "memberEmail": profile["email"],
                        "isPremium": bool(prem_status["active"]),
                        "device": device_label,
                        "ip": client_ip,
                        "origin": site_origin,
                        "createdAt": now_ms,
                    }
                )
                plan_line = (
                    f"👑 Active Premium ({html.escape(str(prem_status['planLabel']))})"
                    if prem_status["active"]
                    else f"🆓 Free Member ({quota['freeUsed']}/{quota['freeLimit']} videos)"
                )
                formatted_time = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(now_ms / 1000))
                lines = [
                    "<b>👤 Member Profile Login</b>",
                    f"<b>Member Type:</b> {'🆕 New Member' if is_new_member else '🔄 Returning Member'}",
                    f"<b>Name:</b> {html.escape(str(profile['name']))}",
                    f"<b>Email:</b> <code>{html.escape(str(profile['email']))}</code>" if profile["email"] else "",
                    f"<b>Member Key:</b> <code>{html.escape(user_key)}</code>",
                    f"<b>Plan Status:</b> {plan_line}",
                    f"<b>Device:</b> {html.escape(device_label)}",
                    f"<b>IP Address:</b> <code>{html.escape(client_ip)}</code>",
                    f"<b>Website:</b> {html.escape(site_origin)}" if site_origin else "",
                    f"<b>Logins / Likes / Watched:</b> {next_login_count} | ❤️ {len(liked_list)} | 🎬 {len(history_list)}",
                    f"<b>Time:</b> {formatted_time}",
                ]
                await _send_approval_alert(settings, "\n".join(x for x in lines if x))
            except Exception as exc:
                print(f"[MemberLoginNotifyError] {exc}")

        asyncio.create_task(_notify_member_login())
        return web.json_response({"ok": True, "profile": profile})

    async def handle_user_profile(request: web.Request) -> web.Response:
        raw_key = str(request.query.get("userKey") or "").strip()
        if not raw_key:
            return web.json_response({"ok": False}, status=400)
        user_key = _sanitize_user_key(raw_key)
        settings = await fb.get_settings()
        free_limit, daily_limit = await fb.get_quota_limits(settings)
        existing = await fb.get_user(user_key)
        prem_status = await fb.check_premium(user_key)
        quota = fb.extract_user_quota_summary(existing, free_limit, daily_limit)
        return web.json_response(
            {
                "ok": True,
                "profile": {
                    "userKey": user_key,
                    "name": existing.get("name") or "Member",
                    "email": existing.get("email") or "",
                    "isPremium": prem_status["active"],
                    "premiumPlan": prem_status["planLabel"],
                    "premiumExpiresAt": prem_status["expiresAt"] or None,
                    "freeUsed": quota["freeUsed"],
                    "freeLimit": quota["freeLimit"],
                    "dailyUsed": quota["dailyUsed"],
                    "dailyLimit": quota["dailyLimit"],
                    "freeVideoIds": quota["freeVideoIds"],
                    "dailyVideoIds": quota["dailyVideoIds"],
                    "dailyDate": quota["dailyDate"],
                    "likedMovies": existing.get("likedMovies") if isinstance(existing.get("likedMovies"), list) else [],
                    "watchHistory": existing.get("watchHistory") if isinstance(existing.get("watchHistory"), list) else [],
                },
            }
        )

    async def handle_user_sync(request: web.Request) -> web.Response:
        body = await request.json()
        raw_key = str(body.get("userKey") or "").strip()
        if not raw_key:
            return web.json_response({"ok": False}, status=400)
        user_key = _sanitize_user_key(raw_key)
        patch: dict[str, Any] = {"updatedAt": int(time.time() * 1000)}
        if isinstance(body.get("likedMovies"), list):
            patch["likedMovies"] = body["likedMovies"][:100]
        if isinstance(body.get("watchHistory"), list):
            patch["watchHistory"] = body["watchHistory"][:50]
        await fb.patch_user(user_key, patch)
        return web.json_response({"ok": True})

    async def handle_quota_consume(request: web.Request) -> web.Response:
        body = await request.json()
        raw_key = str(body.get("userKey") or "").strip()
        movie_id = str(body.get("movieId") or "").strip()[:120]
        if not raw_key or not movie_id:
            return web.json_response({"ok": False, "allowed": False, "message": "userKey and movieId are required."}, status=400)
        user_key = _sanitize_user_key(raw_key)
        result = await fb.consume_video_quota(user_key, movie_id)
        return web.json_response({"ok": True, **result})

    async def _activate_razorpay_order_once(
        order_id: str,
        payment_id: str,
        source_label: str = "checkout",
    ) -> tuple[bool, str, Optional[dict[str, Any]]]:
        order = await fb.get_razorpay_order(order_id)
        if not order:
            return False, "Razorpay order record not found.", None
        if order.get("status") == "paid":
            return True, "Already activated", order

        user_key = str(order.get("userKey") or "").strip()
        days = int(order.get("days") or 30)
        plan_label = str(order.get("planLabel") or f"{days} Days Premium").strip()
        amount = int(order.get("amount") or 0)
        name = str(order.get("name") or "").strip()
        email = str(order.get("email") or "").strip()
        tg_uid = str(order.get("telegramUserId") or "").strip()

        if not user_key:
            return False, "Invalid order userKey", order

        now_ms = int(time.time() * 1000)
        existing_user = await fb.get_user(user_key)
        user_patch: dict[str, Any] = {
            "userKey": user_key,
            "createdAt": int(existing_user.get("createdAt") or now_ms),
            "updatedAt": now_ms,
        }
        if name and not existing_user.get("name"):
            user_patch["name"] = name
        if email and not existing_user.get("email"):
            user_patch["email"] = email
        if tg_uid and not existing_user.get("telegramUserId"):
            user_patch["telegramUserId"] = tg_uid
        await fb.patch_user(user_key, user_patch)

        expires_at = await fb.approve_premium(user_key, days, plan_label=plan_label)
        updated_fields = {
            "status": "paid",
            "paymentId": payment_id,
            "paidAt": now_ms,
            "activatedBy": source_label,
            "expiresAt": expires_at,
        }
        await fb.update_razorpay_order(order_id, updated_fields)
        merged_order = {**order, **updated_fields}

        async def _notify_razorpay_success() -> None:
            try:
                settings = await fb.get_settings()
                exp_str = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(expires_at / 1000))
                lines = [
                    "<b>💳 Razorpay Auto-Activated VIP Premium</b>",
                    "<b>Status:</b> ✅ Paid & Auto-Activated",
                    f"<b>User Key:</b> <code>{html.escape(user_key)}</code>",
                    f"<b>Name:</b> {html.escape(name or user_key)}",
                    f"<b>Email:</b> <code>{html.escape(email)}</code>" if email else "",
                    f"<b>Plan:</b> {html.escape(plan_label)} ({days} Days)",
                    f"<b>Amount:</b> ₹{amount}",
                    f"<b>Payment ID:</b> <code>{html.escape(payment_id)}</code>",
                    f"<b>Order ID:</b> <code>{html.escape(order_id)}</code>",
                    f"<b>Expires At:</b> {exp_str}",
                ]
                await _send_approval_alert(settings, "\n".join(x for x in lines if x))
                if tg_uid and tg_uid.lstrip("-").isdigit():
                    try:
                        await bot.send_message(
                            chat_id=int(tg_uid),
                            text=(
                                f"🎉 <b>Razorpay Payment Successful!</b>\n\n"
                                f"Aapka <b>{html.escape(plan_label)}</b> ({days} Days) automatically activate ho gaya hai.\n"
                                f"Daily Limit: <b>50 Files/Day</b>\n"
                                f"Valid Till: <code>{exp_str}</code>"
                            ),
                        )
                    except Exception:
                        pass
            except Exception as exc:
                print(f"[RazorpayNotifyError] {exc}")

        asyncio.create_task(_notify_razorpay_success())
        return True, "Activated", merged_order

    async def handle_razorpay_order(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON request body."}, status=400)
        plan_id = str(body.get("planId") or "").strip()
        plan = SERVER_PREMIUM_PLANS.get(plan_id)
        if not plan:
            return web.json_response({"ok": False, "message": "Invalid plan selected."}, status=400)

        name = str(body.get("name") or "").strip()[:80]
        email = str(body.get("email") or "").strip()[:120]
        telegram_user_id = str(body.get("telegramUserId") or "").strip()[:40]
        raw_user_key = str(body.get("userKey") or "").strip() or telegram_user_id or email or name
        if not raw_user_key:
            return web.json_response({"ok": False, "message": "User ID, Name, or Email is required."}, status=400)

        user_key = _sanitize_user_key(raw_user_key)
        settings = await fb.get_settings()
        key_id, key_secret, _ = await fb.get_razorpay_credentials(settings)
        if not key_id or not key_secret:
            return web.json_response(
                {"ok": False, "message": "Razorpay auto-checkout abhi configure nahi hai. Admin /setrazorpay set karein."},
                status=503,
            )

        amount_inr = int(plan["price"])
        amount_paise = amount_inr * 100
        days = int(plan["days"])
        plan_label = str(plan["label"])
        receipt = f"hih_{secrets.token_hex(6)}"

        order_payload = {
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "notes": {
                "planId": plan_id,
                "userKey": user_key,
                "days": str(days),
            },
        }
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.post(
                    "https://api.razorpay.com/v1/orders",
                    json=order_payload,
                    auth=aiohttp.BasicAuth(key_id, key_secret),
                ) as resp:
                    raw_resp = await resp.text()
                    try:
                        resp_data = json.loads(raw_resp)
                    except Exception:
                        resp_data = {}
                    if resp.status not in (200, 201) or not isinstance(resp_data, dict) or not resp_data.get("id"):
                        err_desc = (
                            (resp_data.get("error") or {}).get("description")
                            if isinstance(resp_data, dict)
                            else ""
                        ) or f"Razorpay HTTP {resp.status}"
                        return web.json_response(
                            {"ok": False, "message": str(err_desc)},
                            status=502,
                        )
        except Exception as exc:
            print(f"[RazorpayOrderError] {exc}")
            return web.json_response({"ok": False, "message": "Unable to reach Razorpay servers."}, status=502)

        order_id = str(resp_data["id"])
        await fb.save_razorpay_order(
            order_id,
            {
                "orderId": order_id,
                "receipt": receipt,
                "userKey": user_key,
                "telegramUserId": telegram_user_id,
                "name": name or telegram_user_id or user_key,
                "email": email,
                "planId": plan_id,
                "planLabel": plan_label,
                "days": days,
                "amount": amount_inr,
                "amountPaise": amount_paise,
                "currency": "INR",
                "status": "created",
                "createdAt": int(time.time() * 1000),
            },
        )
        return web.json_response(
            {
                "ok": True,
                "orderId": order_id,
                "keyId": key_id,
                "amount": amount_inr,
                "amountPaise": amount_paise,
                "currency": "INR",
                "planId": plan_id,
                "planLabel": plan_label,
                "days": days,
                "userKey": user_key,
            }
        )

    async def handle_razorpay_verify(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON request body."}, status=400)
        order_id = str(body.get("razorpay_order_id") or "").strip()
        payment_id = str(body.get("razorpay_payment_id") or "").strip()
        signature = str(body.get("razorpay_signature") or "").strip()
        if not order_id or not payment_id or not signature:
            return web.json_response({"ok": False, "message": "Missing Razorpay payment fields."}, status=400)

        _, key_secret, _ = await fb.get_razorpay_credentials()
        if not key_secret:
            return web.json_response({"ok": False, "message": "Razorpay secret not configured."}, status=503)

        msg = f"{order_id}|{payment_id}".encode("utf-8")
        expected_sig = hmac.new(key_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, signature):
            return web.json_response({"ok": False, "message": "Payment signature verification failed."}, status=400)

        ok, msg_text, order = await _activate_razorpay_order_once(order_id, payment_id, source_label="checkout")
        if not ok or not order:
            return web.json_response({"ok": False, "message": msg_text}, status=404)

        return web.json_response(
            {
                "ok": True,
                "userKey": order.get("userKey"),
                "planLabel": order.get("planLabel"),
                "days": order.get("days"),
                "expiresAt": order.get("expiresAt"),
                "paymentId": payment_id,
                "message": "Payment verified! VIP Premium automatically activate ho gaya hai.",
            }
        )

    async def handle_razorpay_webhook(request: web.Request) -> web.Response:
        raw_body = await request.read()
        sig = str(request.headers.get("X-Razorpay-Signature") or "").strip()
        _, key_secret, webhook_secret = await fb.get_razorpay_credentials()
        verify_secret = webhook_secret or key_secret
        if not verify_secret or not sig:
            return web.json_response({"ok": False}, status=400)
        expected_sig = hmac.new(verify_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, sig):
            return web.json_response({"ok": False, "message": "Invalid webhook signature."}, status=400)

        try:
            event_data = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return web.json_response({"ok": False}, status=400)

        event_name = str(event_data.get("event") or "")
        if event_name in ("payment.captured", "order.paid"):
            payload = event_data.get("payload") or {}
            payment_entity = (payload.get("payment") or {}).get("entity") or {}
            order_entity = (payload.get("order") or {}).get("entity") or {}
            order_id = str(payment_entity.get("order_id") or order_entity.get("id") or "").strip()
            payment_id = str(payment_entity.get("id") or "").strip()
            if order_id and payment_id:
                await _activate_razorpay_order_once(order_id, payment_id, source_label="webhook")
        return web.json_response({"ok": True})

    def _cashfree_api_base(cf_env: str) -> str:
        return "https://sandbox.cashfree.com/pg" if cf_env == "sandbox" else "https://api.cashfree.com/pg"

    async def _activate_cashfree_order_once(
        order_id: str,
        payment_id: str,
        source_label: str = "checkout",
    ) -> tuple[bool, str, Optional[dict[str, Any]]]:
        order = await fb.get_cashfree_order(order_id)
        if not order:
            return False, "Cashfree order record not found.", None
        if order.get("status") == "paid":
            return True, "Already activated", order

        user_key = str(order.get("userKey") or "").strip()
        days = int(order.get("days") or 30)
        plan_label = str(order.get("planLabel") or f"{days} Days Premium").strip()
        amount = int(order.get("amount") or 0)
        name = str(order.get("name") or "").strip()
        email = str(order.get("email") or "").strip()
        tg_uid = str(order.get("telegramUserId") or "").strip()

        if not user_key:
            return False, "Invalid order userKey", order

        now_ms = int(time.time() * 1000)
        existing_user = await fb.get_user(user_key)
        user_patch: dict[str, Any] = {
            "userKey": user_key,
            "createdAt": int(existing_user.get("createdAt") or now_ms),
            "updatedAt": now_ms,
        }
        if name and not existing_user.get("name"):
            user_patch["name"] = name
        if email and not existing_user.get("email"):
            user_patch["email"] = email
        if tg_uid and not existing_user.get("telegramUserId"):
            user_patch["telegramUserId"] = tg_uid
        await fb.patch_user(user_key, user_patch)

        expires_at = await fb.approve_premium(user_key, days, plan_label=plan_label)
        updated_fields = {
            "status": "paid",
            "paymentId": payment_id,
            "paidAt": now_ms,
            "activatedBy": source_label,
            "expiresAt": expires_at,
        }
        await fb.update_cashfree_order(order_id, updated_fields)
        merged_order = {**order, **updated_fields}

        async def _notify_cashfree_success() -> None:
            try:
                settings = await fb.get_settings()
                exp_str = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(expires_at / 1000))
                lines = [
                    "<b>💳 Cashfree Auto-Activated VIP Premium</b>",
                    "<b>Status:</b> ✅ Paid & Auto-Activated",
                    f"<b>User Key:</b> <code>{html.escape(user_key)}</code>",
                    f"<b>Name:</b> {html.escape(name or user_key)}",
                    f"<b>Email:</b> <code>{html.escape(email)}</code>" if email else "",
                    f"<b>Plan:</b> {html.escape(plan_label)} ({days} Days)",
                    f"<b>Amount:</b> ₹{amount}",
                    f"<b>Payment ID:</b> <code>{html.escape(payment_id)}</code>",
                    f"<b>Order ID:</b> <code>{html.escape(order_id)}</code>",
                    f"<b>Expires At:</b> {exp_str}",
                ]
                await _send_approval_alert(settings, "\n".join(x for x in lines if x))
                if tg_uid and tg_uid.lstrip("-").isdigit():
                    try:
                        await bot.send_message(
                            chat_id=int(tg_uid),
                            text=(
                                f"🎉 <b>Cashfree Payment Successful!</b>\n\n"
                                f"Aapka <b>{html.escape(plan_label)}</b> ({days} Days) automatically activate ho gaya hai.\n"
                                f"Daily Limit: <b>50 Files/Day</b>\n"
                                f"Valid Till: <code>{exp_str}</code>"
                            ),
                        )
                    except Exception:
                        pass
            except Exception as exc:
                print(f"[CashfreeNotifyError] {exc}")

        asyncio.create_task(_notify_cashfree_success())
        return True, "Activated", merged_order

    async def handle_cashfree_order(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON request body."}, status=400)
        plan_id = str(body.get("planId") or "").strip()
        plan = SERVER_PREMIUM_PLANS.get(plan_id)
        if not plan:
            return web.json_response({"ok": False, "message": "Invalid plan selected."}, status=400)

        name = str(body.get("name") or "").strip()[:80]
        email = str(body.get("email") or "").strip()[:120]
        raw_phone = "".join(ch for ch in str(body.get("phone") or "") if ch.isdigit())
        customer_phone = raw_phone[-10:] if len(raw_phone) >= 10 else "9999999999"
        telegram_user_id = str(body.get("telegramUserId") or "").strip()[:40]
        raw_user_key = str(body.get("userKey") or "").strip() or telegram_user_id or email or name
        if not raw_user_key:
            return web.json_response({"ok": False, "message": "User ID, Name, or Email is required."}, status=400)

        user_key = _sanitize_user_key(raw_user_key)
        settings = await fb.get_settings()
        app_id, secret_key, cf_env = await fb.get_cashfree_credentials(settings)
        if not app_id or not secret_key:
            return web.json_response(
                {"ok": False, "message": "Cashfree auto-checkout abhi configure nahi hai. Admin /setcashfree set karein."},
                status=503,
            )

        amount_inr = int(plan["price"])
        days = int(plan["days"])
        plan_label = str(plan["label"])
        order_id = f"hih_cf_{secrets.token_hex(8)}"
        origin = _effective_base_url(request).rstrip("/")
        return_url = f"{origin}/?cf_order_id={quote(order_id)}"

        cf_payload = {
            "order_id": order_id,
            "order_amount": amount_inr,
            "order_currency": "INR",
            "customer_details": {
                "customer_id": re.sub(r"[^a-zA-Z0-9_-]", "_", user_key)[:45] or "member",
                "customer_name": name or user_key,
                "customer_email": email or f"{user_key}@hotinhot.local",
                "customer_phone": customer_phone,
            },
            "order_meta": {
                "return_url": return_url,
            },
            "order_note": f"{plan_label} ({days}d)",
        }

        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.post(
                    f"{_cashfree_api_base(cf_env)}/orders",
                    json=cf_payload,
                    headers={
                        "Content-Type": "application/json",
                        "x-api-version": "2023-08-01",
                        "x-client-id": app_id,
                        "x-client-secret": secret_key,
                    },
                ) as resp:
                    raw_resp = await resp.text()
                    try:
                        resp_data = json.loads(raw_resp)
                    except Exception:
                        resp_data = {}
                    if resp.status not in (200, 201) or not isinstance(resp_data, dict) or not resp_data.get("payment_session_id"):
                        err_msg = (resp_data.get("message") if isinstance(resp_data, dict) else "") or f"Cashfree HTTP {resp.status}"
                        return web.json_response(
                            {"ok": False, "message": str(err_msg)},
                            status=502,
                        )
        except Exception as exc:
            print(f"[CashfreeOrderError] {exc}")
            return web.json_response({"ok": False, "message": "Unable to reach Cashfree servers."}, status=502)

        payment_session_id = str(resp_data["payment_session_id"])
        await fb.save_cashfree_order(
            order_id,
            {
                "orderId": order_id,
                "paymentSessionId": payment_session_id,
                "userKey": user_key,
                "telegramUserId": telegram_user_id,
                "name": name or telegram_user_id or user_key,
                "email": email,
                "planId": plan_id,
                "planLabel": plan_label,
                "days": days,
                "amount": amount_inr,
                "currency": "INR",
                "cashfreeEnv": cf_env,
                "status": "created",
                "createdAt": int(time.time() * 1000),
            },
        )
        return web.json_response(
            {
                "ok": True,
                "orderId": order_id,
                "paymentSessionId": payment_session_id,
                "cashfreeEnv": cf_env,
                "amount": amount_inr,
                "currency": "INR",
                "planId": plan_id,
                "planLabel": plan_label,
                "days": days,
                "userKey": user_key,
            }
        )

    async def handle_cashfree_verify(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "message": "Invalid JSON request body."}, status=400)
        order_id = str(body.get("orderId") or body.get("order_id") or "").strip()
        if not order_id or not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", order_id):
            return web.json_response({"ok": False, "message": "Invalid Cashfree order ID."}, status=400)

        order = await fb.get_cashfree_order(order_id)
        if not order:
            return web.json_response({"ok": False, "message": "Cashfree order record not found."}, status=404)
        if order.get("status") == "paid":
            return web.json_response(
                {
                    "ok": True,
                    "userKey": order.get("userKey"),
                    "planLabel": order.get("planLabel"),
                    "days": order.get("days"),
                    "expiresAt": order.get("expiresAt"),
                    "paymentId": order.get("paymentId"),
                    "message": "Payment already verified! VIP Premium active hai.",
                }
            )

        settings = await fb.get_settings()
        app_id, secret_key, cf_env = await fb.get_cashfree_credentials(settings)
        if not app_id or not secret_key:
            return web.json_response({"ok": False, "message": "Cashfree credentials not configured."}, status=503)

        order_env = str(order.get("cashfreeEnv") or cf_env or "production")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.get(
                    f"{_cashfree_api_base(order_env)}/orders/{quote(order_id)}",
                    headers={
                        "x-api-version": "2023-08-01",
                        "x-client-id": app_id,
                        "x-client-secret": secret_key,
                    },
                ) as resp:
                    cf_data = await resp.json()
        except Exception as exc:
            print(f"[CashfreeVerifyError] {exc}")
            return web.json_response({"ok": False, "message": "Unable to verify payment with Cashfree."}, status=502)

        order_status = str((cf_data or {}).get("order_status") or "").upper()
        paid_amount = float((cf_data or {}).get("order_amount") or 0)
        expected_amount = float(order.get("amount") or 0)
        if order_status != "PAID" or paid_amount + 0.01 < expected_amount:
            return web.json_response(
                {"ok": False, "orderStatus": order_status or "PENDING", "message": f"Payment abhi complete nahi hua ({order_status or 'PENDING'})."},
                status=400,
            )

        payment_id = str((cf_data or {}).get("cf_order_id") or order_id)
        ok, msg_text, updated = await _activate_cashfree_order_once(order_id, payment_id, source_label="checkout")
        if not ok or not updated:
            return web.json_response({"ok": False, "message": msg_text}, status=404)

        return web.json_response(
            {
                "ok": True,
                "userKey": updated.get("userKey"),
                "planLabel": updated.get("planLabel"),
                "days": updated.get("days"),
                "expiresAt": updated.get("expiresAt"),
                "paymentId": payment_id,
                "message": "Cashfree payment verified! VIP Premium automatically activate ho gaya hai.",
            }
        )

    async def handle_cashfree_webhook(request: web.Request) -> web.Response:
        raw_body = await request.read()
        sig = str(request.headers.get("x-webhook-signature") or "").strip()
        ts = str(request.headers.get("x-webhook-timestamp") or "").strip()
        _, secret_key, _ = await fb.get_cashfree_credentials()
        if not secret_key or not sig or not ts:
            return web.json_response({"ok": False}, status=400)

        signed_payload = ts.encode("utf-8") + raw_body
        expected_b64 = base64.b64encode(
            hmac.new(secret_key.encode("utf-8"), signed_payload, hashlib.sha256).digest()
        ).decode("ascii")
        if not hmac.compare_digest(expected_b64, sig):
            return web.json_response({"ok": False, "message": "Invalid Cashfree webhook signature."}, status=400)

        try:
            event_data = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return web.json_response({"ok": False}, status=400)

        event_type = str(event_data.get("type") or "").upper()
        data_obj = event_data.get("data") or {}
        order_obj = data_obj.get("order") or {}
        pay_obj = data_obj.get("payment") or {}
        order_id = str(order_obj.get("order_id") or "").strip()
        pay_status = str(pay_obj.get("payment_status") or "").upper()
        payment_id = str(pay_obj.get("cf_payment_id") or order_obj.get("cf_order_id") or order_id).strip()
        if order_id and (event_type == "PAYMENT_SUCCESS_WEBHOOK" or pay_status == "SUCCESS"):
            await _activate_cashfree_order_once(order_id, payment_id, source_label="webhook")
        return web.json_response({"ok": True})

    # --- Ultra-Fast Telegram Chunk Stream & Download (Metadata Cache + Prefetch Queue) ---
    msg_cache: dict[tuple[int, int], tuple[float, Any]] = {}
    MSG_CACHE_TTL = 600.0
    MSG_CACHE_MAX = 1000
    media_session_lock = asyncio.Lock()

    def _parse_query_channel(request: web.Request) -> int:
        raw = str(request.query.get("ch") or "").strip()
        if not raw or not raw.lstrip("-").isdigit():
            return 0
        num = int(raw)
        if num == 0:
            return 0
        return int(f"-100{num}") if num > 0 else num

    def _extract_file_dc_id(file_id: str) -> Optional[int]:
        if not file_id:
            return None
        try:
            from pyrogram.file_id import FileId

            decoded = FileId.decode(file_id)
            return int(decoded.dc_id) if decoded and getattr(decoded, "dc_id", None) else None
        except Exception:
            return None

    async def _reset_media_sessions_unlocked(target_dc_id: Optional[int] = None) -> None:
        sessions = getattr(bot, "media_sessions", None)
        if isinstance(sessions, dict):
            keys = [target_dc_id] if (target_dc_id is not None and target_dc_id in sessions) else list(sessions.keys())
            for dc_id in keys:
                sess = sessions.pop(dc_id, None)
                if sess is not None:
                    try:
                        await sess.stop()
                    except Exception:
                        pass

    async def _reset_media_sessions(target_dc_id: Optional[int] = None) -> None:
        async with media_session_lock:
            await _reset_media_sessions_unlocked(target_dc_id)

    async def _get_cached_media_msg(message_id: int, channel_id: int = 0) -> Any:
        now_ts = time.monotonic()
        if channel_id:
            candidates = [channel_id]
        else:
            candidates = await fb.get_storage_channels()
            if not candidates and Config.STORAGE_CHANNEL_ID:
                candidates = [Config.STORAGE_CHANNEL_ID]

        if not candidates:
            raise RuntimeError("No storage channels configured")

        for ch_id in candidates:
            cached = msg_cache.get((ch_id, message_id))
            if cached and (now_ts - cached[0]) < MSG_CACHE_TTL:
                return cached[1]

        last_exc: Optional[Exception] = None
        for ch_id in candidates:
            try:
                try:
                    msg = await bot.get_messages(ch_id, message_id)
                except Exception:
                    try:
                        await bot.get_chat(ch_id)
                    except Exception:
                        pass
                    msg = await bot.get_messages(ch_id, message_id)

                if msg and not getattr(msg, "empty", False):
                    has_media = bool(
                        getattr(msg, "video", None)
                        or getattr(msg, "document", None)
                        or getattr(msg, "photo", None)
                    )
                    if has_media or len(candidates) == 1:
                        if len(msg_cache) >= MSG_CACHE_MAX:
                            oldest_key = next(iter(msg_cache))
                            msg_cache.pop(oldest_key, None)
                        msg_cache[(ch_id, message_id)] = (now_ts, msg)
                        return msg
            except Exception as exc:
                last_exc = exc
                continue

        if last_exc:
            raise last_exc
        raise FileNotFoundError(f"Message {message_id} not found across storage channels")

    async def _stream_telegram_file(
        request: web.Request,
        message_id: int,
        channel_id: int = 0,
        as_attachment: bool = False,
        custom_filename: str = "",
        head_only: bool = False,
    ) -> web.StreamResponse:
        if not channel_id and not Config.STORAGE_CHANNEL_IDS:
            channels = await fb.get_storage_channels()
            if not channels:
                return web.Response(status=503, text="STORAGE_CHANNEL_ID not configured.")

        try:
            msg = await _get_cached_media_msg(message_id, channel_id=channel_id)
        except Exception:
            return web.Response(status=502, text="Unable to fetch media metadata from Telegram.")

        media = getattr(msg, "video", None) or getattr(msg, "document", None)
        if not media:
            return web.Response(status=404, text="Media file not found.")

        file_size = int(getattr(media, "file_size", 0) or 0)
        file_name = custom_filename or getattr(media, "file_name", None) or f"spy_movie_{message_id}.mp4"
        mime_type = getattr(media, "mime_type", None) or mimetypes.guess_type(file_name)[0] or "video/mp4"

        range_header = request.headers.get("Range", "")
        start = 0
        end = max(0, file_size - 1)
        status_code = 200

        if range_header.startswith("bytes=") and file_size > 0:
            range_spec = range_header[6:].split(",")[0].strip()
            parts = range_spec.split("-")
            if parts[0]:
                start = int(parts[0])
            if len(parts) > 1 and parts[1]:
                end = min(file_size - 1, int(parts[1]))
            if start >= file_size or start > end:
                return web.Response(status=416, headers={"Content-Range": f"bytes */{file_size}"})
            status_code = 206

        content_length = (end - start + 1) if file_size > 0 else None
        headers: dict[str, str] = {
            "Accept-Ranges": "bytes",
            "Content-Type": mime_type,
            "Cache-Control": "public, max-age=3600",
        }
        if content_length is not None:
            headers["Content-Length"] = str(content_length)
        if status_code == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        if as_attachment:
            headers["Content-Disposition"] = f'attachment; filename="{os.path.basename(file_name)}"'

        if head_only:
            return web.Response(status=status_code, headers=headers)

        # Enable TCP_NODELAY for instant first-byte flush on seek
        if request.transport is not None:
            sock = request.transport.get_extra_info("socket")
            if sock is not None:
                try:
                    import socket

                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass

        resp = web.StreamResponse(status=status_code, headers=headers)
        await resp.prepare(request)

        chunk_size = 1024 * 1024  # 1 MB Pyrogram chunk
        offset_chunks = start // chunk_size
        skip_bytes = start % chunk_size
        remaining = content_length if content_length is not None else float("inf")

        # Async prefetch queue keeps Telegram MTProto decryption overlapped with socket writes
        queue: asyncio.Queue[Optional[bytes]] = asyncio.Queue(maxsize=6)

        file_id_str = str(getattr(media, "file_id", "") or "")
        media_dc_id = _extract_file_dc_id(file_id_str)

        async def _producer() -> None:
            nonlocal skip_bytes, remaining
            local_skip = skip_bytes
            local_rem = remaining
            for attempt in range(3):
                stream_iter = None
                try:
                    stream_gen = bot.stream_media(msg, offset=offset_chunks)
                    stream_iter = stream_gen.__aiter__()

                    # Serialize initial chunk fetch whenever this DC's media session is not yet warmed
                    # to prevent parallel auth.ExportAuthorization / auth.ImportAuthorization races.
                    sessions = getattr(bot, "media_sessions", None)
                    need_lock = not isinstance(sessions, dict) or media_dc_id is None or media_dc_id not in sessions
                    if need_lock:
                        async with media_session_lock:
                            first_chunk = await stream_iter.__anext__()
                    else:
                        first_chunk = await stream_iter.__anext__()

                    async def _emit(chunk: bytes) -> bool:
                        nonlocal local_skip, local_rem
                        if local_skip:
                            chunk = chunk[local_skip:]
                            local_skip = 0
                        if not chunk:
                            return True
                        if len(chunk) > local_rem:
                            chunk = chunk[: int(local_rem)]
                        await queue.put(chunk)
                        local_rem -= len(chunk)
                        return local_rem > 0

                    if await _emit(first_chunk):
                        async for chunk in stream_iter:
                            if not await _emit(chunk):
                                break
                    break
                except StopAsyncIteration:
                    break
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    if attempt < 2 and "AUTH_BYTES_INVALID" in str(exc):
                        print(f"[StreamRecover] AUTH_BYTES_INVALID (attempt {attempt + 1}); resetting DC={media_dc_id} media session...")
                        async with media_session_lock:
                            await _reset_media_sessions_unlocked(media_dc_id)
                        await asyncio.sleep(0.4 * (attempt + 1))
                        local_skip = skip_bytes
                        local_rem = remaining
                        continue
                    print(f"[StreamProducerError] msg={message_id}: {exc}")
                    break
                finally:
                    if stream_iter is not None and hasattr(stream_iter, "aclose"):
                        try:
                            await stream_iter.aclose()
                        except Exception:
                            pass
            try:
                await queue.put(None)
            except Exception:
                pass

        producer_task = asyncio.create_task(_producer())
        try:
            while True:
                chunk = await queue.get()
                if chunk is None:
                    break
                await resp.write(chunk)
        except (ConnectionResetError, asyncio.CancelledError, BrokenPipeError):
            pass
        finally:
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except asyncio.CancelledError:
                    pass

        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp

    async def handle_stream(request: web.Request) -> web.StreamResponse:
        try:
            msg_id = int(request.match_info["message_id"])
        except ValueError:
            return web.Response(status=400, text="Invalid message_id")
        ch_id = _parse_query_channel(request)
        return await _stream_telegram_file(
            request,
            msg_id,
            channel_id=ch_id,
            as_attachment=False,
            head_only=(request.method == "HEAD"),
        )

    async def handle_download(request: web.Request) -> web.StreamResponse:
        sig = request.match_info["sig"]
        filename = request.match_info.get("filename", "")
        try:
            msg_id = int(request.match_info["message_id"])
        except ValueError:
            return web.Response(status=400, text="Invalid message_id")

        expected_sig = hmac.new(
            Config.LINK_SECRET.encode("utf-8"),
            str(msg_id).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:24]

        if sig != "direct" and not hmac.compare_digest(sig, expected_sig):
            return web.Response(status=403, text="Invalid download signature.")

        ch_id = _parse_query_channel(request)
        return await _stream_telegram_file(
            request,
            msg_id,
            channel_id=ch_id,
            as_attachment=True,
            custom_filename=filename,
            head_only=(request.method == "HEAD"),
        )

    async def handle_spa(_request: web.Request) -> web.Response:
        index_file = dist_dir / "index.html"
        if index_file.exists():
            return web.FileResponse(index_file)
        return web.Response(
            text="Frontend build (dist/index.html) not found. Run npm run build first.",
            status=404,
        )

    thumb_cache: dict[tuple[int, int], bytes] = {}
    thumb_inflight: dict[tuple[int, int], asyncio.Task[Optional[bytes]]] = {}
    thumb_sem = asyncio.Semaphore(4)
    http_session: Optional[aiohttp.ClientSession] = None

    async def _download_thumb_via_bot_api(file_id: str) -> Optional[bytes]:
        nonlocal http_session
        if not Config.BOT_TOKEN or not file_id:
            return None
        try:
            if http_session is None or http_session.closed:
                http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
            meta_url = f"https://api.telegram.org/bot{Config.BOT_TOKEN}/getFile?file_id={quote(file_id)}"
            async with http_session.get(meta_url) as meta_resp:
                if meta_resp.status != 200:
                    return None
                meta_json = await meta_resp.json()
            file_path = str((meta_json.get("result") or {}).get("file_path") or "").strip()
            if not file_path:
                return None
            file_url = f"https://api.telegram.org/file/bot{Config.BOT_TOKEN}/{file_path}"
            async with http_session.get(file_url) as file_resp:
                if file_resp.status != 200:
                    return None
                raw = await file_resp.read()
                return raw or None
        except Exception:
            return None

    async def _download_thumb_bytes(msg_id: int, channel_id: int = 0) -> Optional[bytes]:
        async with thumb_sem:
            msg = await _get_cached_media_msg(msg_id, channel_id=channel_id)
            thumb_file_id = None
            if getattr(msg, "photo", None):
                thumb_file_id = msg.photo.file_id
            else:
                media = getattr(msg, "video", None) or getattr(msg, "document", None)
                thumbs = getattr(media, "thumbs", None) if media else None
                if thumbs:
                    thumb_file_id = thumbs[-1].file_id

            if not thumb_file_id:
                return None

            # Use Telegram Bot HTTP File API first (avoids MTProto Export/ImportAuthorization AUTH_BYTES_INVALID)
            http_bytes = await _download_thumb_via_bot_api(thumb_file_id)
            if http_bytes:
                return http_bytes

            dc_id = _extract_file_dc_id(thumb_file_id)
            for attempt in range(2):
                try:
                    async with media_session_lock:
                        downloaded = await bot.download_media(thumb_file_id, in_memory=True)
                    raw_bytes = downloaded.getvalue() if hasattr(downloaded, "getvalue") else bytes(downloaded or b"")
                    if raw_bytes:
                        return raw_bytes
                except Exception as exc:
                    if attempt == 0 and "AUTH_BYTES_INVALID" in str(exc):
                        print(f"[ThumbRecover] Resetting DC={dc_id} media session for msg={msg_id}")
                        await _reset_media_sessions(dc_id)
                        await asyncio.sleep(0.3)
                        continue
                    print(f"[ThumbError] msg={msg_id}: {exc}")
                    return None
            return None

    async def handle_thumb(request: web.Request) -> web.Response:
        try:
            msg_id = int(request.match_info["message_id"])
        except ValueError:
            return web.Response(status=400, text="Invalid message_id")

        ch_id = _parse_query_channel(request)
        if not ch_id and not Config.STORAGE_CHANNEL_IDS:
            channels = await fb.get_storage_channels()
            if not channels:
                return web.Response(status=404, text="Thumbnail unavailable")

        cache_key = (ch_id, msg_id)
        if cache_key in thumb_cache:
            return web.Response(
                body=thumb_cache[cache_key],
                content_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=86400"},
            )

        try:
            task = thumb_inflight.get(cache_key)
            if task is None or task.done():
                task = asyncio.create_task(_download_thumb_bytes(msg_id, channel_id=ch_id))
                thumb_inflight[cache_key] = task
            try:
                raw_bytes = await task
            finally:
                if thumb_inflight.get(cache_key) is task and task.done():
                    thumb_inflight.pop(cache_key, None)

            if not raw_bytes:
                return web.Response(status=404, text="No thumbnail on Telegram media")

            if len(thumb_cache) >= 500:
                thumb_cache.pop(next(iter(thumb_cache)), None)
            thumb_cache[cache_key] = raw_bytes
            return web.Response(
                body=raw_bytes,
                content_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=86400"},
            )
        except Exception:
            return web.Response(status=404, text="Unable to fetch thumbnail")

    # Register API and Streaming routes
    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/config", handle_config)
    app.router.add_get("/api/catalog", handle_catalog)
    app.router.add_post("/api/catalog/sync", handle_catalog_sync)
    app.router.add_post("/api/password/verify", handle_password_verify)
    app.router.add_get("/api/password/status", handle_password_status)
    app.router.add_post("/api/comment", handle_comment)
    app.router.add_post("/api/verify/create", handle_verify_create)
    app.router.add_get("/api/verify/callback", handle_verify_callback)
    app.router.add_get("/api/verify/status", handle_verify_status)
    app.router.add_post("/api/premium/request", handle_premium_request)
    app.router.add_post("/api/cashfree/order", handle_cashfree_order)
    app.router.add_post("/api/cashfree/verify", handle_cashfree_verify)
    app.router.add_post("/api/cashfree/webhook", handle_cashfree_webhook)
    app.router.add_post("/api/razorpay/order", handle_razorpay_order)
    app.router.add_post("/api/razorpay/verify", handle_razorpay_verify)
    app.router.add_post("/api/razorpay/webhook", handle_razorpay_webhook)
    app.router.add_post("/api/quota/consume", handle_quota_consume)
    app.router.add_post("/api/user/auth", handle_user_auth)
    app.router.add_get("/api/user/profile", handle_user_profile)
    app.router.add_post("/api/user/sync", handle_user_sync)

    app.router.add_get("/thumb/{message_id}", handle_thumb)
    app.router.add_get("/stream/{message_id}", handle_stream)
    app.router.add_get("/dl/{sig}/{message_id}/{filename}", handle_download)

    # Serve static Vite build assets
    assets_dir = dist_dir / "assets"
    if assets_dir.exists():
        app.router.add_static("/assets", assets_dir)
    src_assets_dir = dist_dir / "src" / "assets"
    if src_assets_dir.exists():
        app.router.add_static("/src/assets", src_assets_dir)

    # SPA routes
    app.router.add_get("/", handle_spa)
    app.router.add_get("/verify-success", handle_spa)
    app.router.add_get("/watch/{message_id}", handle_spa)
    app.router.add_get("/watch/{message_id}/", handle_spa)

    async def _on_cleanup(_app: web.Application) -> None:
        if http_session is not None and not http_session.closed:
            await http_session.close()

    app.on_cleanup.append(_on_cleanup)
    return app
