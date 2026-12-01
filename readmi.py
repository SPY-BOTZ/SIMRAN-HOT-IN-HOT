"""
readmi.py — SPY MOVIE BOTZ Complete Koyeb Deployment, Environment Variables,
Telegram Bot Command Set, API Endpoints & Architecture Reference.

Usage:
    python readmi.py              # Print the full deployment & command guide
    python readmi.py --check-env  # Check which required/optional env vars are currently set
"""

import os
import sys
from typing import Any


KOYEB_ENV_VARS: dict[str, dict[str, dict[str, Any]]] = {
    "1. Telegram Bot & Storage Core": {
        "API_ID": {
            "required": True,
            "example": "12345678",
            "description": "Numeric Telegram API ID obtained from https://my.telegram.org.",
        },
        "API_HASH": {
            "required": True,
            "example": "0123456789abcdef0123456789abcdef",
            "description": "Telegram API Hash obtained from https://my.telegram.org.",
        },
        "BOT_TOKEN": {
            "required": True,
            "example": "7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
            "description": "Bot token generated via @BotFather on Telegram.",
        },
        "BOT_USERNAME": {
            "required": False,
            "example": "SpyMovieBotzBot",
            "description": (
                "Bot username without '@'. Used to generate quality-specific Telegram Download deep links "
                "(https://t.me/{BOT_USERNAME}?start=dl_{firebase_movie_key}_{quality}). "
                "Auto-detected from get_me() at startup and synced to Firebase /settings/botUsername if omitted."
            ),
        },
        "OWNER_ID": {
            "required": True,
            "example": "123456789",
            "description": (
                "Primary Owner numeric Telegram user ID. Receives website comments, UPI payment alerts "
                "with Approve/Reject inline buttons, and holds full admin command access."
            ),
        },
        "ADMIN_IDS": {
            "required": False,
            "example": "123456789,987654321",
            "description": "Optional comma-separated list of additional admin numeric Telegram user IDs.",
        },
        "STORAGE_CHANNEL_ID": {
            "required": True,
            "example": "-1001234567890,-1009876543210",
            "description": (
                "One or more private Telegram storage channel IDs separated by commas (bot must be Administrator). "
                "Any video/movie file posted or forwarded to any storage channel is auto-indexed immediately with a bot PM card."
            ),
        },
        "STORAGE_CHANNEL_IDS": {
            "required": False,
            "example": "-1001111111111,-1002222222222",
            "description": (
                "Optional extra comma-separated storage channel IDs (merged with STORAGE_CHANNEL_ID and /addstorage channels)."
            ),
        },
        "TMDB_API_KEY": {
            "required": True,
            "example": "a1b2c3d4e5f6...",
            "description": "TMDB v3 API key used to automatically fetch posters, backdrops, ratings, genres, and synopses.",
        },
    },
    "2. Firebase Realtime Database": {
        "FIREBASE_DB_URL": {
            "required": True,
            "example": "https://spy-movie-botz-default-rtdb.firebaseio.com",
            "description": "Firebase Realtime Database root URL (no trailing slash).",
        },
        "FIREBASE_DATABASE_SECRET": {
            "required": True,
            "example": "your-firebase-database-secret",
            "description": "Firebase RTDB legacy secret/auth token for authenticated server-side reads & writes.",
        },
    },
    "3. Koyeb Web Server & Link Security": {
        "PORT": {
            "required": True,
            "example": "8080",
            "description": "HTTP port exposed by aiohttp in Koyeb Docker deployment (8080 recommended; Node preview uses 3000).",
        },
        "BASE_URL": {
            "required": True,
            "example": "https://spy-movie-botz-yourorg.koyeb.app",
            "description": (
                "Public HTTPS URL of your Koyeb service (no trailing slash). Used for shortlink verification "
                "callbacks ({BASE_URL}/verify-success?token=...) and /stream + /dl links."
            ),
        },
        "LINK_SECRET": {
            "required": True,
            "example": "generate-64-char-random-hex-string",
            "description": (
                "HMAC signing secret for /dl/{sig}/{message_id}/{filename} URLs, 12-hour verification passes, "
                "and site password unlock tokens. Keep constant across Koyeb restarts so active links stay valid."
            ),
        },
    },
    "4. Monetization, 12-Hour Shortlink Verification & Support": {
        "SHORTLINK_API_URL": {
            "required": False,
            "example": "https://gplinks.in/api",
            "description": "Full API endpoint URL of your shortlink provider (receives ?api=...&url=...).",
        },
        "SHORTLINK_API_KEY": {
            "required": False,
            "example": "your-shortlink-api-key",
            "description": "API token for SHORTLINK_API_URL. If omitted, verification falls back to direct callback URL.",
        },
        "SHORTLINK_BASE_URL": {
            "required": False,
            "example": "https://gplinks.in",
            "description": "Optional domain fallback used as {SHORTLINK_BASE_URL}/api if SHORTLINK_API_URL is unset.",
        },
        "HOW_TO_VERIFY_VIDEO_URL": {
            "required": False,
            "example": "https://www.youtube.com/watch?v=xxxxxxxxxxx",
            "description": "Tutorial video URL (YouTube or direct .mp4) opened by the 'How to Verify (Watch Video)' button.",
        },
        "UPI_ID": {
            "required": True,
            "example": "merchant@okaxis",
            "description": "UPI ID used to auto-generate scannable QR codes for both the Donation popup and Premium plans.",
        },
        "PAYMENT_QR_IMAGE_URL": {
            "required": False,
            "example": "https://example.com/my-upi-qr.png",
            "description": "Optional static QR image URL (overrides dynamically generated UPI QR if provided).",
        },
        "ADMIN_WHATSAPP_NUMBER": {
            "required": False,
            "example": "919876543210",
            "description": "Admin WhatsApp number with country code (digits only, no '+') for 'Send Payment Proof on WhatsApp'.",
        },
        "ADMIN_TELEGRAM_USERNAME": {
            "required": False,
            "example": "Prime_Movie_Request_bot",
            "description": "Admin/support Telegram handle without '@' for 'Send Proof on Telegram'.",
        },
        "SITE_ACCESS_PASSWORD": {
            "required": False,
            "example": "SPY2026",
            "description": "Default fallback website entry password when Firebase /settings/userPassword has not been set.",
        },
        "TELEGRAM_CHANNEL_URL": {
            "required": False,
            "example": "https://t.me/Prime_Movie_YT_Group",
            "description": "Telegram channel invite URL shown on the Password Lock modal and website Footer.",
        },
        "FEEDBACK_CHANNEL_ID": {
            "required": False,
            "example": "-1001234567890",
            "description": "Second Telegram channel ID or @username where website comments & movie requests are forwarded.",
        },
        "FEEDBACK_CHANNEL_URL": {
            "required": False,
            "example": "https://t.me/YourFeedbackChannel",
            "description": "Invite/public link for the second Feedback Channel shown in Footer and Donation modal.",
        },
        "NOTIFICATION_CHANNEL_ID": {
            "required": False,
            "example": "-1001234567890",
            "description": "Dedicated 2nd Telegram channel ID (or fallback to FEEDBACK_CHANNEL_ID) where Premium Approve requests & Member Requests go instead of bot PM.",
        },
        "MIN_VERIFY_SECONDS": {
            "required": False,
            "example": "8",
            "description": "Minimum elapsed seconds required before /api/verify/callback accepts shortlink completion.",
        },
        "VERIFICATION_ENABLED": {
            "required": False,
            "example": "false",
            "description": "Default verification state (false = OFF by default). Can be toggled anytime via /verifyon and /verifyoff.",
        },
        "FREE_DELAY_DAYS": {
            "required": False,
            "example": "4",
            "description": "Number of days new uploads remain VIP Premium-only before free members can Watch & Download them.",
        },
        "BOT_AUTO_DELETE_MINUTES": {
            "required": False,
            "example": "20",
            "description": "Minutes after which files delivered by the Telegram bot via /start dl_... automatically delete.",
        },
    },
}


BOT_COMMANDS: list[tuple[str, str, str]] = [
    # (Command, Access, Description)
    (
        "/start",
        "Public (Role-Scoped)",
        "Shows website link & /myprem to regular users; shows full Admin Commands list only to OWNER_ID & ADMIN_IDS.",
    ),
    (
        "/start dl_<firebase_movie_key>_<quality>",
        "Public (Deep Link)",
        "Fetches the exact quality file with release year in caption (e.g. Title (Year) (720p)), enforces 4-day Premium Early Access, and auto-deletes after 20 minutes with a forward reminder.",
    ),
    (
        "/help",
        "Public (Role-Scoped)",
        "Alias for /start (admin commands hidden from non-admins).",
    ),
    (
        "/myprem  (aliases: /prem, /plan)",
        "Public",
        "Lets any user check their own Telegram ID and active Premium status/expiry directly in Telegram.",
    ),
    (
        "/giveprem <user_id_or_key> <days>",
        "Admin / Owner",
        "Grants Premium for <days>, writes expiresAt (ms) to /premium_users/{id} and /users/{id}, and sends a DM confirmation if numeric Telegram ID.",
    ),
    (
        "/approvepremium <user_id_or_key> <days>",
        "Admin / Owner",
        "Backward-compatible alias for /giveprem.",
    ),
    (
        "/revokeprem <user_id_or_key>",
        "Admin / Owner",
        "Immediately deletes /premium_users/{id} and sets isPremium=false in /users/{id}.",
    ),
    (
        "/revokepremium <user_id_or_key>",
        "Admin / Owner",
        "Backward-compatible alias for /revokeprem.",
    ),
    (
        "/checkprem <user_id_or_key>",
        "Admin / Owner",
        "Reads /premium_users/{id} and replies with remaining validity (Xd Xh Xm) + UTC expiry, or 'Expired'.",
    ),
    (
        "/setpass <new_password>",
        "Admin / Owner",
        "Updates /settings/userPassword and bumps passwordUpdatedAt in Firebase, instantly locking out older website sessions.",
    ),
    (
        "/offpass",
        "Admin / Owner",
        "Clears /settings/userPassword in Firebase to disable the website entry password lock.",
    ),
    (
        "/passstatus",
        "Admin / Owner",
        "Reports whether the website entry password lock is ACTIVE, ENV FALLBACK, or OFF.",
    ),
    (
        "/verifyon  (alias: /onverify)",
        "Admin / Owner",
        "Turns ON 12-hour shortlink verification in Firebase /settings/verificationEnabled for free members on 4+ day old uploads.",
    ),
    (
        "/verifyoff  (alias: /offverify)",
        "Admin / Owner",
        "Turns OFF 12-hour shortlink verification (default) so older uploads play free while <4 day uploads show Premium.",
    ),
    (
        "/verifystatus",
        "Admin / Owner",
        "Checks whether 12-hour verification is ON or OFF, plus the current free-member delay days and bot auto-delete timer.",
    ),
    (
        "/setfreedays <days>",
        "Admin / Owner",
        "Updates how many days new uploads stay VIP Premium Early Access (default: 4 days).",
    ),
    (
        "/setcat <firebase_movie_key> <category>",
        "Admin / Owner",
        "Sets a movie's category in Firebase /movies/{key} (e.g. /setcat -P7QF... 18+) and preserves it across TMDB syncs.",
    ),
    (
        "/addstorage [channel_id]  (aliases: /adddb, /addstoragechannel)",
        "Admin / Owner",
        "Adds an extra Storage Channel live to Firebase /settings/storageChannels (post directly inside any channel, reply to forward, or pass ID/link). Any video uploaded there auto-indexes immediately.",
    ),
    (
        "/removestorage [channel_id]  (aliases: /delstorage, /rmstorage)",
        "Admin / Owner",
        "Removes a bot-added Storage Channel from /settings/storageChannels.",
    ),
    (
        "/storagelist  (aliases: /storages, /storagechannels, /dblist)",
        "Admin / Owner",
        "Lists all active Storage Channels configured via ENV and /addstorage.",
    ),
    (
        "/autoadd  (aliases: /index, /indexall, /indexchannel)",
        "Admin / Owner",
        "Bulk-indexes all video/movie files from all configured STORAGE_CHANNELs (or any channel post link / reply / range) at once, skipping duplicates and auto-fetching TMDB metadata.",
    ),
    (
        "/marknew [count]  (aliases: /locknew, /setnew, /reset4days)",
        "Admin / Owner",
        "Resets createdAt on all (or latest N) indexed movies to today so the 4-day VIP Premium Early Access lock starts right now.",
    ),
    (
        "/stopindex",
        "Admin / Owner",
        "Stops an active bulk channel auto-indexing job cleanly after the current batch.",
    ),
    (
        "/delete <firebase_key | movie_name | message_id>  (aliases: /del, /delfile, /deletefile)",
        "Admin / Owner",
        "Deletes a specific indexed file from Firebase /movies (and optionally from STORAGE_CHANNEL_ID via confirmation buttons).",
    ),
    (
        "/deleteall  (aliases: /delall, /clearmovies, /wipeall)",
        "Admin / Owner",
        "Deletes ALL indexed files from Firebase /movies (and optionally from STORAGE_CHANNEL_ID) after inline confirmation.",
    ),
    (
        "/setcaption <text>",
        "Admin / Owner",
        "Saves caption text to /settings/autoCaption and enables auto-captioning on all new storage posts & admin uploads.",
    ),
    (
        "/removecaption",
        "Admin / Owner",
        "Clears and disables /settings/autoCaption so new uploads do not get extra captions appended.",
    ),
    (
        "/stripcaption <firebase_movie_key>",
        "Admin / Owner",
        "Removes appended auto-caption text from an existing /movies/{firebase_movie_key} record.",
    ),
    (
        "/setfeedback <channel_id> | <https://t.me/...>",
        "Admin / Owner",
        "Configures the 2nd Feedback Channel ID & invite URL in Firebase /settings for Member Requests, Comments & fallback Approval alerts. Can also be posted directly inside that 2nd channel.",
    ),
    (
        "/setnotify <channel_id>  (aliases: /setlog, /setapprovechannel)",
        "Admin / Owner",
        "Sets a dedicated 2nd Telegram channel in Firebase /settings/notificationChannelId for Premium Approve buttons & Channel Join Requests. Can also be posted directly inside that 2nd channel.",
    ),
    (
        "/notifystatus",
        "Admin / Owner",
        "Displays the currently configured Notification Channel ID, Feedback Channel ID, Feedback Channel URL, and whether alerts fall back to Owner PM.",
    ),
    (
        "/refreshposters  (aliases: /syncmetadata, /fixposters)",
        "Admin / Owner",
        "Re-cleans titles and runs TMDB auto-fetch catalog sync (IMDb rating, cast, runtime, language, quality, posters) across /movies.",
    ),
    (
        "/addsong <title> | <mp3_url>",
        "Admin / Owner",
        "Adds a soundtrack entry to /settings/userSongs for the draggable floating mini music player.",
    ),
    (
        "/admins",
        "Admin / Owner",
        "Lists all numeric Telegram user IDs authorized in OWNER_ID and ADMIN_IDS.",
    ),
]

PLATFORM_FEATURES = """
Key Platform Rules & Features:
  1. 4-Day Premium Early Access vs Free Members:
     - All indexed files appear in the catalog for every visitor.
     - Premium members get immediate Watch, Download & Telegram Bot access to every new upload.
     - Free members can Watch & Download new uploads 4 days after upload (configurable via /setfreedays);
       clicking a file newer than 4 days shows a clear '4 din baad free access milega ya Premium buy karlo'
       notice and opens the Premium Plans popup directly.
  2. Verification Off/On Toggle (/verifyon, /verifyoff, /verifystatus):
     - Shortlink verification is OFF by default (VERIFICATION_ENABLED=false).
     - When OFF, files 4+ days old play free without shortlinks. When ON, 4+ day old files use 12h verification.
  3. 20-Minute Telegram Bot Auto-Delete:
     - Files delivered via /start dl_{key}_{quality} include the 20-minute auto-delete notice
       ('Forward your file to save it!') and auto-delete after 20 minutes (BOT_AUTO_DELETE_MINUTES=20).
  4. 18+ Category Support:
     - '18+' is available in the website Categories Drawer & Filter Strip, auto-detected for adult/18+ releases,
       and assignable anytime via /setcat <firebase_key> 18+.
  5. File Delete & All Delete:
     - /delete <name|key|msgid> deletes a single file (DB Only or DB + Channel).
     - /deleteall removes all catalog files cleanly after confirmation buttons.
  6. Multiple Storage Channels & Instant Auto-Add (/addstorage, /autoadd):
     - Add multiple channels via STORAGE_CHANNEL_ID (comma-separated), STORAGE_CHANNEL_IDS, or by typing /addstorage inside any channel.
     - Whenever a video/movie is posted or forwarded to ANY storage channel, it auto-indexes to Firebase/website & sends confirmation in Bot PM.
     - Run /autoadd (or /index) to bulk scan all active storage channels or any link (/autoadd https://t.me/c/.../500).
  7. 2nd Channel Notification Routing (/setnotify, /setfeedback):
     - Keeps your upload bot PM clean: Premium Payment Approvals (with inline Approve/Reject buttons),
       Telegram Channel Join Requests, and Website Member Requests/Comments are routed directly to your
       2nd channel (NOTIFICATION_CHANNEL_ID / FEEDBACK_CHANNEL_ID).
"""


WEB_ENDPOINTS: list[tuple[str, str]] = [
    ("GET /", "Serves the compiled React SPA (dist/index.html)."),
    ("GET /verify-success?token=...", "SPA callback route validating the 12-hour shortlink verification token."),
    ("GET /watch/{message_id}", "SPA deep link opening the matching movie card in the web catalog."),
    ("GET /thumb/{message_id}", "Serves cached JPEG thumbnails directly from Telegram media when TMDB has no poster."),
    ("GET /stream/{message_id}", "High-speed async Pyrogram chunk media streamer supporting HTTP Range (206 Partial Content)."),
    ("GET /dl/{sig}/{message_id}/{filename}", "HMAC-verified direct file download endpoint with Content-Disposition attachment header."),
    ("GET /health", "Koyeb healthcheck endpoint returning {\"status\": \"ok\"}."),
    ("GET /api/config", "Returns public runtime configuration (UPI ID, QR URL, botUsername, Telegram & Feedback links, lock status)."),
    ("POST /api/catalog/sync", "Auto-fetches missing TMDB metadata (IMDb rating, cast, runtime, language, quality, posters) into Firebase /movies."),
    ("POST /api/password/verify", "Verifies site entry password with constant-time digest check and returns signed unlock token."),
    ("GET /api/password/status", "Validates Bearer unlock token against latest Firebase passwordUpdatedAt."),
    ("POST /api/comment", "Saves feedback/movie request to Firebase /comments and forwards to FEEDBACK_CHANNEL_ID & OWNER_ID."),
    ("POST /api/verify/create", "Generates verification token and shortens {BASE_URL}/verify-success?token=... via SHORTLINK_API_URL."),
    ("GET /api/verify/callback", "Validates shortlink issuance + elapsed time and issues a signed 12-hour passToken."),
    ("GET /api/verify/status", "Checks whether a signed passToken is still within its 12-hour validity window."),
    ("POST /api/premium/request", "Saves UPI payment proof to /premium_requests and notifies OWNER_ID with Inline Approve/Reject buttons."),
    ("POST /api/user/auth", "Authenticates/registers a member by Telegram ID, Email, or Name and returns live Premium status."),
    ("GET /api/user/profile", "Fetches user profile + live /premium_users/{id} expiry check (auto-expires when expiresAt <= now)."),
    ("POST /api/user/sync", "Persists likedMovies and watchHistory arrays to Firebase /users/{userKey}."),
]


FIREBASE_SCHEMA = """
Firebase Realtime Database Structure (spy-movie-botz-default-rtdb.firebaseio.com):
  /movies/{firebase_key}
      title, year, language, originalLanguage, quality, category, genres, country
      rating, imdbRating, imdbId, tmdbId, cast, director, writer, runtime, runtimeMinutes, format
      poster, backdrop, overview, caption, appendedCaption
      tmdbSynced (bool), tmdbSyncedAttempted (bool), tmdbSyncedAt (epoch ms)
      messageId / message_id, fileId / file_id, file_name, file_size, sig
      stream_url, download_url
      watch480, watch780, watch1080, watchHd          # Legacy flat quality pointers
      qualities: {
          "480p":  { quality, messageId, fileId, fileName, fileSize, streamUrl, downloadUrl },
          "720p":  { quality, messageId, fileId, fileName, fileSize, streamUrl, downloadUrl },
          "1080p": { quality, messageId, fileId, fileName, fileSize, streamUrl, downloadUrl },
          "4K":    { quality, messageId, fileId, fileName, fileSize, streamUrl, downloadUrl }
      }
      createdAt (epoch ms)

  /categories/{slug}
      name, slug

  /settings
      userPassword, passwordUpdatedAt
      autoCaption, autoCaptionEnabled, autoCaptionUpdatedAt
      botUsername
      upiId, paymentQrUrl, howToVerifyUrl, adminWhatsappNumber, adminTelegramUsername, telegramChannelUrl
      userSongs/{song_id}: { title, artist, url }

  /premium_users/{user_id_or_key}
      userKey, active (bool), days (int), planLabel, grantedAt (ms), expiresAt (ms)

  /premium_requests/{request_id}
      requestId, userKey, telegramUserId, name, email, planLabel, days, amount, utr, status, createdAt

  /verifications/{token}
      token, createdAt, verified, verifiedAt, expiresAt (verifiedAt + 12 hours)

  /comments/{comment_id}
      name, comment, source, createdAt

  /users/{user_key}
      userKey, name, email, telegramUserId, isPremium, premiumPlan, premiumExpiresAt, likedMovies[], watchHistory[]
"""


DEPLOYMENT_GUIDE = """
================================================================================
STEP-BY-STEP KOYEB DEPLOYMENT GUIDE (SINGLE-SERVICE ARCHITECTURE)
================================================================================

Step 1: Prepare Telegram & TMDB Credentials
  1. Get API_ID and API_HASH at https://my.telegram.org -> API development tools.
  2. Message @BotFather -> /newbot -> copy BOT_TOKEN and note your BOT_USERNAME.
  3. Create a private Telegram channel for storing movies, add your bot as Admin
     (with Post Messages, Edit Messages, Delete Messages permissions), and copy
     its numeric ID (e.g. -1001234567890) as STORAGE_CHANNEL_ID.
  4. Get your numeric Telegram User ID from @userinfobot and set it as OWNER_ID.
  5. Generate a free TMDB v3 API Key at https://www.themoviedb.org/settings/api.

Step 2: Configure Firebase Realtime Database
  1. Ensure your Firebase RTDB URL is set in FIREBASE_DB_URL:
     https://spy-movie-botz-default-rtdb.firebaseio.com
  2. Copy your Database Secret (Project Settings -> Service Accounts -> Database secrets)
     into FIREBASE_DATABASE_SECRET so the Python bot & server can securely write
     movies, passwords, captions, comments, and premium_users records.
  3. Set RTDB read rules so public clients can read /movies, /categories, and
     safe /settings fields in real time while locking down writes to server auth.

Step 3: Push Code to GitHub
  1. Commit the entire workspace (root React/Vite files + `telegram-movie-bot/`).
  2. Never commit real `.env` secrets to GitHub (keep `.env` in `.gitignore`).

Step 4: Deploy on Koyeb (Single Web Service via Dockerfile or Buildpack)
  1. Log into Koyeb -> Create Service -> Web Service -> GitHub -> Select your repo.
  2. Choose either Docker (recommended) or Buildpack:
     Option A — Docker Builder (Recommended, Zero-Error):
       - Dockerfile location: `Dockerfile` (at repo root) or `telegram-movie-bot/Dockerfile`
       - Build context (Workdir): `/` (repository root)
       - Container Run Command (auto-executed by Dockerfile CMD): `python main.py`
     Option B — Buildpack / Custom Run Command (via `/Procfile`):
       - Build Command: `npm install --legacy-peer-deps && npm run build && pip install -r telegram-movie-bot/requirements.txt`
       - Run Command: `PYTHONPATH=telegram-movie-bot python3 telegram-movie-bot/main.py`
  3. Under Instance & Scaling:
       - Choose Free / Eco or Starter instance in your preferred region.
  4. Under Ports & Health Checks:
       - Port: `8080` (Protocol: HTTP, Public: On)
       - Health check path: `/health` (Protocol: HTTP, Port: `8080`)
  5. Under Environment Variables, add all required keys from Section 1 above:
       API_ID, API_HASH, BOT_TOKEN, BOT_USERNAME, OWNER_ID, STORAGE_CHANNEL_ID,
       TMDB_API_KEY, FIREBASE_DB_URL, FIREBASE_DATABASE_SECRET, PORT=8080,
       BASE_URL=https://<your-service>.koyeb.app, LINK_SECRET, UPI_ID,
       SHORTLINK_API_URL, SHORTLINK_API_KEY, HOW_TO_VERIFY_VIDEO_URL,
       ADMIN_WHATSAPP_NUMBER, ADMIN_TELEGRAM_USERNAME, TELEGRAM_CHANNEL_URL.
  6. Click **Deploy** and wait ~2-3 minutes for the multi-stage Docker build.

Step 5: Post-Deployment Verification Checklist
  1. Visit `https://<your-service>.koyeb.app/health` -> should return `{"status":"ok"}`.
  2. Open `https://<your-service>.koyeb.app/` -> confirm Hero, Catalog, Donation popup.
  3. Message `/start` to your Telegram bot -> verify bot responds with admin commands.
  4. Forward or upload a test movie file to your bot / STORAGE_CHANNEL_ID:
       - Confirm TMDB poster/category/language/quality auto-indexes into Firebase `/movies`.
       - Open the movie modal on the site and verify Watch, Download, and
         `Telegram Download` (`https://t.me/{BOT_USERNAME}?start=dl_{key}_{quality}`) work.
   5. Test `/verifyon`, `/verifyoff`, `/verifystatus`, `/setcat`, `/delete`, `/deleteall`, `/setcaption`, `/setpass`, `/giveprem`, and `/checkprem`.
"""


def check_environment() -> int:
    """Inspect current process environment variables without printing secret values."""
    print("Checking environment variables (values masked for safety):\n")
    missing_required: list[str] = []
    for section, vars_map in KOYEB_ENV_VARS.items():
        print(f"[{section}]")
        for var_name, meta in vars_map.items():
            val = os.getenv(var_name, "").strip()
            is_req = bool(meta["required"])
            if val:
                status = f"SET (length={len(val)})"
            elif is_req:
                status = "MISSING [REQUIRED]"
                missing_required.append(var_name)
            else:
                status = "NOT SET [optional]"
            print(f"  {var_name:<26} -> {status}")
        print()

    if missing_required:
        print("Missing required variables:", ", ".join(missing_required))
        return 1
    print("All required environment variables are set!")
    return 0


def print_guide() -> None:
    print("=" * 80)
    print("SPY MOVIE BOTZ — KOYEB DEPLOYMENT, ENV VARS & BOT COMMAND REFERENCE")
    print("=" * 80)

    print("\n[SECTION 1] KOYEB ENVIRONMENT VARIABLES\n")
    for section, vars_map in KOYEB_ENV_VARS.items():
        print(f"  {section}")
        print("  " + "-" * len(section))
        for key, meta in vars_map.items():
            req_tag = "REQUIRED" if meta["required"] else "OPTIONAL"
            print(f"    {key} [{req_tag}]")
            print(f"      Example: {meta['example']}")
            print(f"      Details: {meta['description']}")
        print()

    print("[SECTION 2] COMPLETE TELEGRAM BOT COMMAND SET\n")
    for cmd, access, desc in BOT_COMMANDS:
        print(f"  {cmd}")
        print(f"    Access : {access}")
        print(f"    Action : {desc}\n")

    print("[SECTION 3] WEB SERVER & STREAMING ENDPOINTS\n")
    for endpoint, desc in WEB_ENDPOINTS:
        print(f"  {endpoint:<42} -> {desc}")

    print("\n[SECTION 4] FIREBASE REALTIME DATABASE SCHEMA")
    print(FIREBASE_SCHEMA)

    print("\n[SECTION 5] PLATFORM FEATURES & ACCESS RULES")
    print(PLATFORM_FEATURES)

    print(DEPLOYMENT_GUIDE)


if __name__ == "__main__":
    if "--check-env" in sys.argv:
        sys.exit(check_environment())
    print_guide()
