# SPY MOVIE BOTZ — High-Speed Web Streaming Platform & Telegram Bot

A responsive, dark-themed movie streaming and download web platform paired with a high-speed Pyrogram + `aiohttp` Telegram bot ready for **one-click Koyeb deployment**.

---

## Koyeb Run Commands (Quick Reference)

### Option 1: Docker Deployment (Recommended — Fastest & Zero-Error)
Koyeb automatically detects `/Dockerfile` (or `telegram-movie-bot/Dockerfile`).

- **Builder:** `Dockerfile`
- **Dockerfile Path:** `Dockerfile` (at repository root) or `telegram-movie-bot/Dockerfile`
- **Build Context:** `/` (repository root)
- **Container Run Command (built-in `CMD`):**
  ```bash
  python main.py
  ```
- **Port:** `8080`
- **Health Check Path:** `/health`

### Option 2: Koyeb Buildpack / Custom Build & Run Command
If deploying without Docker:

- **Build Command:**
  ```bash
  npm install --legacy-peer-deps && npm run build && pip install -r telegram-movie-bot/requirements.txt
  ```
- **Run Command (`Procfile`):**
  ```bash
  PYTHONPATH=telegram-movie-bot python3 telegram-movie-bot/main.py
  ```
  *(Or if Workdir is set to `telegram-movie-bot/`, Run Command is `python3 main.py`.)*

---

## High-Speed Streaming & Anti-Crash Architecture

- **Ultra-Fast Watch & Download (`/stream/{message_id}` & `/dl/{sig}/{message_id}/{filename}`):**
  - `uvloop` + `tgcrypto` C-accelerated MTProto decryption.
  - Pyrogram `workers=16` & `max_concurrent_transmissions=10`.
  - **10-minute in-memory message metadata cache** (eliminates repeated Telegram API lookups on video seek/Range requests).
  - **6-chunk async prefetch queue (`asyncio.Queue`)** overlapping Telegram chunk downloads with HTTP socket writes (`TCP_NODELAY` enabled).
  - Full `HEAD` and HTTP `Range` (`206 Partial Content`) support for instant seeking and download accelerators.
- **Zero-Crash Bot Keepalive:**
  - `aiohttp` starts first so Koyeb `/health` checks pass immediately.
  - In-memory Pyrogram session (`in_memory=True` or optional `SESSION_STRING`) prevents SQLite database lock crashes.
  - Built-in **45-second Watchdog & FloodWait retry loop** automatically reconnects Telegram if a network drop occurs, keeping the web app and bot online continuously.

---

## Required & Optional Environment Variables (Koyeb)

| Variable | Required | Example | Description |
| :--- | :---: | :--- | :--- |
| `API_ID` | Yes | `12345678` | Telegram API ID from `my.telegram.org` |
| `API_HASH` | Yes | `0123456789abcdef...` | Telegram API Hash from `my.telegram.org` |
| `BOT_TOKEN` | Yes | `7123456:AAHxxx...` | Telegram Bot Token from `@BotFather` |
| `BOT_USERNAME` | Auto | `SpyMovieBotzBot` | Bot username without `@` (auto-detected on startup if omitted) |
| `OWNER_ID` | Yes | `123456789` | Owner numeric Telegram user ID |
| `ADMIN_IDS` | No | `123456789,987654321` | Comma-separated extra admin Telegram IDs |
| `STORAGE_CHANNEL_ID` | Yes | `-1001234567890` | Private storage channel ID (bot must be Admin) |
| `TMDB_API_KEY` | Yes | `a1b2c3d4e5...` | TMDB v3 API key for posters, ratings & categories |
| `FIREBASE_DB_URL` | Yes | `https://spy-movie-botz-default-rtdb.firebaseio.com` | Firebase Realtime Database URL |
| `FIREBASE_DATABASE_SECRET` | Yes | `your-rtdb-secret` | Firebase RTDB secret for server-side writes |
| `PORT` | Yes | `8080` | Koyeb HTTP port (`8080` for Python, `3000` for Node preview) |
| `BASE_URL` | Yes | `https://your-app.koyeb.app` | Public Koyeb URL (no trailing slash) |
| `LINK_SECRET` | Yes | `64-char-hex-secret` | Secret for signing downloads, passwords & 12h passes |
| `SHORTLINK_API_URL` | No | `https://gplinks.in/api` | Shortlink provider API endpoint |
| `SHORTLINK_API_KEY` | No | `your-api-key` | Shortlink provider API token |
| `HOW_TO_VERIFY_VIDEO_URL` | No | `https://youtu.be/...` | Tutorial video URL for "How to Verify" modal |
| `UPI_ID` | Yes | `merchant@okaxis` | UPI ID for Donation & Premium QR checkout |
| `PAYMENT_QR_IMAGE_URL` | No | `https://.../qr.png` | Optional custom QR image URL |
| `ADMIN_WHATSAPP_NUMBER` | No | `919876543210` | WhatsApp number (digits only) for payment proofs |
| `ADMIN_TELEGRAM_USERNAME` | No | `Prime_Movie_Request_bot` | Support Telegram handle without `@` |
| `SITE_ACCESS_PASSWORD` | No | `SPY2026` | Fallback entry password if `/settings/userPassword` is unset |
| `TELEGRAM_CHANNEL_URL` | No | `https://t.me/Prime_Movie_YT_Group` | Main Telegram channel link |
| `FEEDBACK_CHANNEL_ID` | No | `-1001234567890` | 2nd Telegram channel ID / `@username` where feedback & movie requests forward |
| `FEEDBACK_CHANNEL_URL` | No | `https://t.me/YourFeedbackChannel` | Public/invite URL for the 2nd Feedback Channel button in Footer & Donation popup |
| `MIN_VERIFY_SECONDS` | No | `8` | Minimum seconds required between shortlink creation and verification unlock |

---

## Telegram Bot Commands

### Premium Management
- `/giveprem <user_id_or_key> <days>` — Activates Premium in Firebase `/premium_users/{id}` with `expiresAt` timestamp and DMs numeric Telegram users.
- `/revokeprem <user_id_or_key>` — Immediately revokes Premium access.
- `/checkprem <user_id_or_key>` — Shows remaining Premium time or `Expired`.
- `/myprem` — Public command allowing any user to check their own Premium expiry & Telegram ID.

### Website Password Lock
- `/setpass <new_password>` — Sets `/settings/userPassword` and locks out all previous visitor sessions.
- `/offpass` — Disables website password protection.
- `/passstatus` — Displays current password lock status.

### Auto-Caption, Posters, Feedback Channel & Music Player
- `/setcaption <text>` — Enables auto-caption (`/settings/autoCaption`) on all new uploads & storage posts.
- `/removecaption` — Clears and disables auto-captioning.
- `/stripcaption <firebase_movie_key>` — Removes appended auto-caption from an existing `/movies/{key}` entry.
- `/setfeedback <channel_id> | <https://t.me/...>` — Configures the 2nd Telegram Feedback Channel ID and invite link live in `/settings`.
- `/refreshposters` — Re-cleans titles and fetches real TMDB posters (or Telegram video thumbnails) for existing `/movies` items.
- `/addsong <title> | <mp3_url>` — Adds background music to `/settings/userSongs`.

### Deep-Link Quality Download
- `/start dl_<firebase_movie_key>_<quality>` — Sends that exact quality file (`480p`, `720p`, `1080p`, `4K`, `HD`) from `STORAGE_CHANNEL_ID`.

---

## Local Verification Scripts

Run the Python reference & environment checker anytime:
```bash
python3 readmi.py
python3 readmi.py --check-env
```
