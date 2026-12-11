# HOT IN HOT — High-Speed Web Streaming Platform & Telegram Bot

A responsive, dark-themed movie streaming and download web platform paired with a high-speed Pyrogram + `aiohttp` Telegram bot ready for **one-click Koyeb deployment**, supporting **MongoDB** (recommended — unlimited reads/writes) with optional **Firebase Realtime Database** fallback.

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

## Database Setup: MongoDB vs Firebase

- **MongoDB (Recommended):** Set `MONGODB_URI` (and optionally `MONGODB_DB_NAME`, default `hotinhot`). When `MONGODB_URI` is configured, both the Python bot and web server run **100% on MongoDB** and **never touch Firebase** — you can safely remove `FIREBASE_DB_URL` and `FIREBASE_DATABASE_SECRET` from your Koyeb environment variables *(just run `/migratefirebase` once beforehand if you want to copy old Firebase data into MongoDB)*.
- **Firebase Fallback:** If `MONGODB_URI` is left empty, the app automatically falls back to `FIREBASE_DB_URL` and `FIREBASE_DATABASE_SECRET`.

---

## Required & Optional Environment Variables (Koyeb)

| Variable | Required | Example | Description |
| :--- | :---: | :--- | :--- |
| `API_ID` | Yes | `12345678` | Telegram API ID from `my.telegram.org` |
| `API_HASH` | Yes | `0123456789abcdef...` | Telegram API Hash from `my.telegram.org` |
| `BOT_TOKEN` | Yes | `7123456:AAHxxx...` | Telegram Bot Token from `@BotFather` |
| `BOT_USERNAME` | Auto | `HotInHotBot` | Bot username without `@` (auto-detected on startup if omitted) |
| `OWNER_ID` | Yes | `123456789` | Owner numeric Telegram user ID |
| `ADMIN_IDS` | No | `123456789,987654321` | Comma-separated extra admin Telegram IDs |
| `STORAGE_CHANNEL_ID` | Yes | `-1001234567890` | Private storage channel ID(s), comma-separated (bot must be Admin) |
| `STORAGE_CHANNEL_IDS` | No | `-100111,-100222` | Optional additional comma-separated storage channel IDs |
| `TMDB_API_KEY` | Yes | `a1b2c3d4e5...` | TMDB v3 API key for posters, ratings, cast & metadata |
| `MONGODB_URI` | Recommended | `mongodb+srv://user:pass@cluster...` | Primary database URI (if set, Firebase env vars are NOT needed) |
| `MONGODB_DB_NAME` | No | `hotinhot` | MongoDB database name (default: `hotinhot`) |
| `FIREBASE_DB_URL` | Optional | `https://your-project-rtdb.firebaseio.com` | Firebase RTDB fallback URL (used only when `MONGODB_URI` is empty) |
| `FIREBASE_DATABASE_SECRET` | Optional | `your-rtdb-secret` | Firebase RTDB secret for server-side writes (fallback only) |
| `PORT` | Yes | `8080` | HTTP port (`8080` for Python/Koyeb, `3000` for Node preview) |
| `BASE_URL` | Yes | `https://your-app.koyeb.app` | Public HTTPS URL (no trailing slash) |
| `LINK_SECRET` | Yes | `64-char-hex-secret` | HMAC secret for downloads, passwords & 12h verification passes |
| `PREMIUM_ENABLED` | No | `true` | Enable (`true`) or disable (`false`) 5-free quota, 50-daily VIP Premium &amp; paywall |
| `VERIFICATION_ENABLED` | No | `true` | Enable (`true`) or disable (`false`) 12-hour shortlink verification gate |
| `FREE_VIDEO_LIMIT` | No | `5` | Free unique videos allowed per user before VIP Premium is required (default: `5`) |
| `PREMIUM_DAILY_LIMIT` | No | `50` | Daily unique files allowed per active Premium member, resets 12:00 AM IST (default: `50`) |
| `FREE_DELAY_DAYS` | No | `0` | Retired 2-day lock delay (kept at `0`; replaced by `FREE_VIDEO_LIMIT` &amp; `PREMIUM_DAILY_LIMIT`) |
| `CASHFREE_APP_ID` | Optional | `TEST...` or `123456...` | Cashfree Payments App ID for automatic website Premium checkout |
| `CASHFREE_SECRET_KEY` | Optional | `cfsk_ma_prod_...` | Cashfree Secret Key for PG v3 server order creation &amp; webhook signature verification |
| `CASHFREE_ENV` | No | `production` | Cashfree environment: `production` (live) or `sandbox` (test) |
| `RAZORPAY_KEY_ID` | Optional | `rzp_live_...` | Razorpay Key ID for automatic website Premium checkout |
| `RAZORPAY_KEY_SECRET` | Optional | `your-rzp-secret` | Razorpay Key Secret for server-side order creation &amp; HMAC signature verification |
| `RAZORPAY_WEBHOOK_SECRET` | Optional | `your-webhook-secret` | Optional Razorpay webhook signing secret (`/api/razorpay/webhook`) |
| `BOT_AUTO_DELETE_MINUTES` | No | `20` | Minutes before files delivered via `/start dl_...` auto-delete |
| `SHORTLINK_API_URL` | No | `https://gplinks.in/api` | Shortlink provider API endpoint |
| `SHORTLINK_API_KEY` | No | `your-api-key` | Shortlink provider API token |
| `SHORTLINK_BASE_URL` | No | `https://gplinks.in` | Optional base URL fallback (`{SHORTLINK_BASE_URL}/api`) |
| `HOW_TO_VERIFY_VIDEO_URL` | No | `https://youtu.be/...` | Tutorial video URL for "How to Verify" modal |
| `MIN_VERIFY_SECONDS` | No | `8` | Minimum seconds required between shortlink creation and verification |
| `UPI_ID` | No | `merchant@okaxis` | UPI ID for Premium checkout QR code |
| `PAYMENT_QR_IMAGE_URL` | No | `https://.../qr.png` | Optional custom QR image URL |
| `ADMIN_WHATSAPP_NUMBER` | No | `919876543210` | WhatsApp number (digits only) for payment proofs |
| `ADMIN_TELEGRAM_USERNAME` | No | `Prime_Movie_Request_bot` | Support Telegram handle without `@` |
| `SITE_ACCESS_PASSWORD` | No | `HOT2026` | Fallback entry password if DB `/settings/userPassword` is unset |
| `TELEGRAM_CHANNEL_URL` | No | `https://t.me/YourChannel` | Main Telegram channel link shown on password modal & footer |
| `INSTAGRAM_URL` | No | `https://instagram.com/yourpage` | Instagram link shown below Telegram button on wrong password & footer |
| `FEEDBACK_CHANNEL_ID` | No | `-1001234567890` | 2nd Telegram channel ID / `@username` for comments & requests |
| `FEEDBACK_CHANNEL_URL` | No | `https://t.me/YourFeedbackChannel` | Public/invite URL for the 2nd Feedback Channel |
| `NOTIFICATION_CHANNEL_ID` | No | `-1001234567890` | Dedicated channel for Premium Approve, Member Logins & Join Requests |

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
  - Built-in **45-second Watchdog & FloodWait retry loop** automatically reconnects Telegram if a network drop occurs.

---

## Complete Telegram Bot Commands

### Public & Deep-Link Commands
- `/start` — Shows website portal link & `/myprem` to regular users; displays Admin Control Center summary to `OWNER_ID` and `ADMIN_IDS`.
- `/start dl_<movie_key>_<quality>` — Sends the exact quality file (`480p`, `720p`, `1080p`, `4K`, `HD`) from storage, enforces 5-free / 50-daily Premium quotas, and auto-deletes after `BOT_AUTO_DELETE_MINUTES`.
- `/commands` *(aliases: `/cmds`, `/allcommands`, `/cmd`, `/command`)* — Displays the complete categorized copy-paste list of all Bot Admin commands.
- `/settings` *(aliases: `/setting`, `/allsettings`, `/config`)* — Shows a live status dashboard of ALL active settings (Database, Base URL, Password, Premium, Razorpay, Cashfree, UPI, Shortlink, Channels, Categories).
- `/help` — Alias for `/start`.
- `/myprem` *(aliases: `/prem`, `/plan`)* — Lets any user check their Telegram User ID, active Premium expiry, and today's `50 files/day` or `5 free videos` usage.

### Database & Migration (MongoDB / Firebase)
- `/dbstatus` *(aliases: `/db`, `/mongodb`)* — Shows active database backend (`MongoDB` or `Firebase RTDB`), persistence status, and record counts (movies, categories, website users, premium users, bot subscribers, comments).
- `/setmongo <mongodb_uri> [| <db_name>]` *(alias: `/setmongodb`)* — Live-connects and switches the bot to MongoDB (Admin Private DM only; auto-deletes command message for security). Add `MONGODB_URI` to Koyeb Env Vars to persist across restarts.
- `/migratefirebase [firebase_db_url]` *(alias: `/importfirebase`)* — Copies all existing movies, categories, settings, users, premium plans, and comments from Firebase RTDB into MongoDB.
- `/setbaseurl <https://your-app.koyeb.app | clear>` *(alias: `/baseurl`)* — Sets or clears the saved website `baseUrl` used for cross-origin fallback & webhooks.

### Storage Channels & Bulk Auto-Indexing
- `/addstorage [channel_id_or_link]` *(aliases: `/adddb`, `/addstoragechannel`)* — Adds a Storage Channel live (post `/addstorage` directly inside a channel, reply to a forwarded channel post, or pass ID/link). Any video uploaded there auto-indexes immediately.
- `/removestorage [channel_id]` *(aliases: `/delstorage`, `/rmstorage`, `/removestoragechannel`)* — Removes a bot-added Storage Channel.
- `/storagelist` *(aliases: `/storages`, `/storagechannels`, `/dblist`)* — Lists all active Storage Channels (`ENV` + `BOT ADDED`).
- `/autoadd [all | <channel_link_or_id> [start_id] [end_id]]` *(aliases: `/index`, `/indexall`, `/indexchannel`)* — Bulk-indexes all video files from all Storage Channels or a specific channel link/reply/range, skipping duplicates and fetching TMDB metadata.
- `/stopindex` — Cleanly stops an active `/autoadd` bulk indexing job after the current batch.
- `/marknew [count]` *(aliases: `/locknew`, `/setnew`, `/reset4days`)* — Refreshes upload timestamp to today on all (or latest `N`) indexed files.
- `/refreshposters` *(aliases: `/fixposters`, `/syncmetadata`)* — Syncs TMDB posters, IMDb ratings, cast, runtime, language, and quality across existing catalog entries.

### Categories & 18+ Adult Mode
- `/adultmode <on|off>` *(alias: `/only18`)* — Automatically tags every new upload and `/autoadd` file into the `18+` category.
- `/defaultcat <category|auto>` *(aliases: `/setdefcat`, `/defaultcategory`)* — Locks a default category for all new uploads, or resets to `auto` (TMDB/keyword detection).
- `/fixall18` *(aliases: `/all18`, `/makeall18`)* — Moves ALL existing catalog videos into `18+` and turns ON 18+ mode.
- `/setallcat <category>` *(alias: `/changeallcat`)* — Moves ALL existing catalog videos into `<category>`.
- `/setcat <movie_key> <category>` — Updates a single video's category and preserves it across TMDB syncs.

### File Deletion
- `/delete [movie_key | movie_name | message_id]` *(aliases: `/del`, `/delfile`, `/deletefile`)* — Deletes a specific indexed file (choose **DB Only** or **DB + Storage Channel** via inline confirmation).
- `/deleteall` *(aliases: `/delall`, `/clearmovies`, `/wipeall`)* — Deletes ALL indexed catalog files (**DB Only** or **DB + Channel**) after inline confirmation. Premium users and settings remain intact.

### VIP Premium, Quotas (5 Free / 50 Daily), Cashfree / Razorpay & Shortlink Verification
- `/premiumon` *(aliases: `/onpremium`, `/premon`)* — Turns ON VIP Premium paywall, 5-free quota, and 50/day Premium limit.
- `/premiumoff` *(aliases: `/offpremium`, `/premoff`)* — Turns OFF VIP Premium paywall across website and bot.
- `/premiumstatus` *(alias: `/premstatus`)* — Shows current VIP Premium, 5-free / 50-daily quotas, Cashfree/Razorpay status, and 12h Verification status.
- `/setfreelimit <count>` *(alias: `/freelimit`)* — Sets how many unique free videos a free member gets (default `5`).
- `/setdailylimit <count>` *(alias: `/dailylimit`, `/setpremlimit`)* — Sets daily unique file limit for Premium members (default `50`, resets 12:00 AM IST).
- `/setcashfree <app_id> | <secret_key> [| production|sandbox]` *(alias: `/cashfree`)* — Configures Cashfree Payments PG v3 automatic checkout live (Admin Private DM only; auto-deletes secret message; use `clear` to remove).
- `/cashfreestatus` — Shows Cashfree `PRODUCTION`/`SANDBOX` status, masked App ID, and Webhook URL (`/api/cashfree/webhook`).
- `/setrazorpay <key_id> | <key_secret> [| <webhook_secret>]` *(alias: `/razorpay`)* — Configures and live-verifies Razorpay automatic checkout (accepts `|` or space-separated keys; Admin Private DM only; auto-deletes secret message; use `clear` to remove).
- `/razorpaystatus` — Tests live auth with Razorpay API and shows `LIVE`/`TEST` status, masked Key ID, and Webhook URL (`/api/razorpay/webhook`).
- `/verifyon` *(alias: `/onverify`)* — Turns ON 12-hour shortlink verification for free members.
- `/verifyoff` *(alias: `/offverify`)* — Turns OFF 12-hour shortlink verification.
- `/verifystatus` — Shows Verification status, Free/Premium quotas, and Bot Auto-Delete timer.
- `/setfreedays <days>` — Retired 2-day lock command (redirects to 5-free / 50-daily limits; use `/setfreelimit` & `/setdailylimit`).
- `/giveprem <user_id_or_key> <days>` *(alias: `/approvepremium`)* — Activates Premium for `<days>` and sends a Telegram DM confirmation to numeric user IDs.
- `/revokeprem <user_id_or_key>` *(alias: `/revokepremium`)* — Immediately revokes a user's Premium access.
- `/checkprem <user_id_or_key>` — Shows remaining Premium validity (`Xd Xh Xm`) or `Expired`.

### Members, Stats & Broadcast (with Pin Yes/No)
- `/stats` *(aliases: `/memberstats`, `/users`, `/logins`)* — Shows Bot Members (active/blocked), Website Member Profiles, Active/Pending Premium counts, Indexed Movies, and recent Password/Member logins.
- `/broadcast [<text> | reply to message]` *(aliases: `/bc`, `/sendall`)* — Broadcasts text, photo, video, or forwarded post to all active bot members with **Pin: YES / Pin: NO** confirmation buttons and live Stop button.

### Website Password Lock
- `/setpass <new_password>` — Sets or updates website entry password and immediately invalidates all older visitor sessions.
- `/offpass` — Disables website password protection.
- `/passstatus` — Displays whether website password lock is `ACTIVE`, `ENV FALLBACK`, or `OFF`.

### Website Comments & Movie Requests
- `/comments` *(aliases: `/listcomments`, `/viewcomments`)* — Lists recent website comments and movie requests with their IDs.
- `/delcomment <comment_id | all>` *(aliases: `/deletecomment`, `/clearcomments`)* — Deletes a single comment by ID or clears all saved comments.
- `/setcomment <text>` *(aliases: `/setcommentnotice`, `/clearcomment`)* — Sets or clears the notice text displayed inside the website Comment & Movie Request box.

### Channels, Support Links, UPI/QR & Shortlink Settings
- `/settgchannel <url | @username>` *(aliases: `/setchannel`, `/settg`, `/settelegram`)* — Updates the website **"Join Telegram Channel"** button link (also works by posting inside a public channel or replying to a forwarded channel post).
- `/settgadmin <@username>` — Updates the support Telegram username shown for payment proofs.
- `/setfeedback <channel_id> | <https://t.me/...>` — Configures the 2nd Feedback Channel ID & invite link (or post `/setfeedback` directly inside that channel / reply to a forward).
- `/setnotify <channel_id>` *(aliases: `/setlog`, `/setapprovechannel`)* — Sets the dedicated 2nd channel for **Premium Approve buttons**, **Member Login alerts**, and **Channel Join Requests** (or post `/setnotify` directly inside that channel).
- `/notifystatus` — Shows active Notification & Feedback channel IDs.
- `/setinsta <url | clear>` *(aliases: `/setinstagram`, `/insta`)* — Sets or clears the Instagram link shown below Telegram on wrong password & footer.
- `/setwhatsapp <number | clear>` *(alias: `/whatsapp`)* — Sets or clears the Admin WhatsApp number (with country code, digits only).
- `/setupi <upi_id | clear>` *(alias: `/upi`)* — Sets or clears the UPI ID used for Premium payment QR codes.
- `/setqr <image_or_upi_url | clear>` *(alias: `/qr`)* — Sets a custom QR image URL or resets to auto-generated UPI QR.
- `/setshortlink <api_url> | <api_key>` *(alias: `/shortlink`)* — Configures or clears the shortlink provider API URL & key live (`clear` to reset).
- `/sethowto <video_url | clear>` *(alias: `/howto`)* — Sets or clears the "How to Verify" tutorial video URL.

### Auto-Caption, Music Player & Admin List
- `/setcaption <text>` — Enables auto-caption on all new uploads and storage channel posts.
- `/removecaption` — Clears and disables auto-captioning.
- `/stripcaption <movie_key>` — Removes appended auto-caption text from an existing movie entry.
- `/addsong <title> | <mp3_url>` — Adds a track to the website floating mini music player.
- `/delsong <song_id | all>` *(alias: `/clearsongs`)* — Lists or deletes tracks from the floating mini music player.
- `/admins` — Lists all numeric Telegram user IDs authorized via `OWNER_ID` and `ADMIN_IDS`.
