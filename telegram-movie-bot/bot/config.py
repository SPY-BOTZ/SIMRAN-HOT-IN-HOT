"""
Environment-driven configuration for HOT IN HOT (Koyeb Ready).
All credentials, URLs, payment details, and admin IDs are loaded strictly from environment variables.
"""

import os
import secrets
from dotenv import load_dotenv

load_dotenv()


def _parse_int(val: str, default: int = 0) -> int:
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _parse_admin_ids(owner_id: int, raw_admins: str) -> set[int]:
    admins = set()
    if owner_id:
        admins.add(owner_id)
    for part in str(raw_admins or "").split(","):
        parsed = _parse_int(part)
        if parsed:
            admins.add(parsed)
    return admins


def _parse_channel_id(val: str) -> int:
    num = _parse_int(val, 0)
    if num > 0:
        # Supergroups/channels in Telegram Bot API always start with -100
        return int(f"-100{num}")
    return num


def _parse_channel_ids(*raw_values: str) -> list[int]:
    result: list[int] = []
    seen: set[int] = set()
    for raw in raw_values:
        for part in str(raw or "").replace(";", ",").replace(" ", ",").split(","):
            token = part.strip()
            if not token:
                continue
            cid = _parse_channel_id(token)
            if cid and cid not in seen:
                seen.add(cid)
                result.append(cid)
    return result


def _parse_bool(val: str, default: bool = False) -> bool:
    s = str(val or "").strip().lower()
    if not s:
        return default
    if s in ("1", "true", "yes", "on", "enable", "enabled"):
        return True
    if s in ("0", "false", "no", "off", "disable", "disabled"):
        return False
    return default


class Config:
    # Telegram Pyrogram Credentials
    API_ID: int = _parse_int(os.getenv("API_ID", "0"))
    API_HASH: str = os.getenv("API_HASH", "").strip()
    BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
    BOT_USERNAME: str = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
    SESSION_STRING: str = os.getenv("SESSION_STRING", "").strip()

    # Owner, Admins & Storage Channel(s)
    OWNER_ID: int = _parse_int(os.getenv("OWNER_ID", "0"))
    ADMIN_IDS: set[int] = _parse_admin_ids(OWNER_ID, os.getenv("ADMIN_IDS", ""))
    STORAGE_CHANNEL_IDS: list[int] = _parse_channel_ids(
        os.getenv("STORAGE_CHANNEL_ID", ""),
        os.getenv("STORAGE_CHANNEL_IDS", ""),
    )
    STORAGE_CHANNEL_ID: int = STORAGE_CHANNEL_IDS[0] if STORAGE_CHANNEL_IDS else 0

    # TMDB Auto-Cataloging
    TMDB_API_KEY: str = os.getenv("TMDB_API_KEY", "").strip()

    # MongoDB (Primary DB when MONGODB_URI is set)
    MONGODB_URI: str = (
        os.getenv("MONGODB_URI", "").strip()
        or os.getenv("MONGO_URL", "").strip()
        or os.getenv("MONGO_URI", "").strip()
    )
    MONGODB_DB_NAME: str = os.getenv("MONGODB_DB_NAME", "hotinhot").strip() or "hotinhot"

    # Firebase Realtime Database (Fallback when MONGODB_URI is empty)
    FIREBASE_DB_URL: str = os.getenv(
        "FIREBASE_DB_URL",
        "https://spy-movie-botz-default-rtdb.firebaseio.com",
    ).strip().rstrip("/")
    FIREBASE_DATABASE_SECRET: str = os.getenv("FIREBASE_DATABASE_SECRET", "").strip()

    # Koyeb Web Server & Signing
    PORT: int = _parse_int(os.getenv("PORT", "8080"), 8080)
    BASE_URL: str = os.getenv("BASE_URL", os.getenv("APP_URL", "")).strip().rstrip("/")
    LINK_SECRET: str = os.getenv("LINK_SECRET", "").strip() or secrets.token_hex(32)

    # Monetization, Verification Toggle, Quotas & Razorpay Auto-Activation
    PREMIUM_ENABLED: bool = _parse_bool(os.getenv("PREMIUM_ENABLED", "true"), True)
    VERIFICATION_ENABLED: bool = _parse_bool(os.getenv("VERIFICATION_ENABLED", "true"), True)
    FREE_DELAY_DAYS: int = max(0, _parse_int(os.getenv("FREE_DELAY_DAYS", "0"), 0))
    FREE_VIDEO_LIMIT: int = max(0, _parse_int(os.getenv("FREE_VIDEO_LIMIT", "5"), 5))
    PREMIUM_DAILY_LIMIT: int = max(1, _parse_int(os.getenv("PREMIUM_DAILY_LIMIT", "50"), 50))
    BOT_AUTO_DELETE_MINUTES: int = max(1, _parse_int(os.getenv("BOT_AUTO_DELETE_MINUTES", "20"), 20))

    CASHFREE_APP_ID: str = os.getenv("CASHFREE_APP_ID", "").strip()
    CASHFREE_SECRET_KEY: str = os.getenv("CASHFREE_SECRET_KEY", "").strip()
    CASHFREE_ENV: str = os.getenv("CASHFREE_ENV", "").strip().lower()

    RAZORPAY_KEY_ID: str = os.getenv("RAZORPAY_KEY_ID", "").strip()
    RAZORPAY_KEY_SECRET: str = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    RAZORPAY_WEBHOOK_SECRET: str = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()

    SHORTLINK_API_URL: str = os.getenv("SHORTLINK_API_URL", "").strip()
    SHORTLINK_API_KEY: str = os.getenv("SHORTLINK_API_KEY", "").strip()
    SHORTLINK_BASE_URL: str = os.getenv("SHORTLINK_BASE_URL", "").strip().rstrip("/")
    HOW_TO_VERIFY_VIDEO_URL: str = os.getenv("HOW_TO_VERIFY_VIDEO_URL", "").strip()

    UPI_ID: str = os.getenv("UPI_ID", "").strip()
    PAYMENT_QR_IMAGE_URL: str = os.getenv("PAYMENT_QR_IMAGE_URL", "").strip()

    ADMIN_WHATSAPP_NUMBER: str = "".join(
        ch for ch in os.getenv("ADMIN_WHATSAPP_NUMBER", "") if ch.isdigit()
    )
    ADMIN_TELEGRAM_USERNAME: str = os.getenv(
        "ADMIN_TELEGRAM_USERNAME", "Prime_Movie_Request_bot"
    ).strip().lstrip("@")

    SITE_ACCESS_PASSWORD: str = os.getenv("SITE_ACCESS_PASSWORD", "").strip()
    TELEGRAM_CHANNEL_URL: str = os.getenv(
        "TELEGRAM_CHANNEL_URL", "https://t.me/Prime_Movie_YT_Group"
    ).strip()
    INSTAGRAM_URL: str = os.getenv("INSTAGRAM_URL", "").strip()
    FEEDBACK_CHANNEL_ID: str = os.getenv("FEEDBACK_CHANNEL_ID", "").strip()
    FEEDBACK_CHANNEL_URL: str = os.getenv("FEEDBACK_CHANNEL_URL", "").strip()
    NOTIFICATION_CHANNEL_ID: str = (
        os.getenv("NOTIFICATION_CHANNEL_ID", "").strip()
        or os.getenv("APPROVAL_CHANNEL_ID", "").strip()
    )
    MIN_VERIFY_SECONDS: int = _parse_int(os.getenv("MIN_VERIFY_SECONDS", "8"), 8)

