"""
Async Firebase Realtime Database REST client for HOT IN HOT.
Handles /movies, /categories, /settings (passwords, autoCaption, userSongs),
/premium_users/{id}, /premium_requests, /comments, /verifications, and /users.
"""

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlencode
import aiohttp

from .config import Config
from .mongo_client import MOTOR_AVAILABLE, MongoStore, mask_mongo_uri

IST_TZ = timezone(timedelta(hours=5, minutes=30))


def ist_today_str() -> str:
    return datetime.now(IST_TZ).strftime("%Y-%m-%d")


class FirebaseClient:
    def __init__(self) -> None:
        self.base_url = Config.FIREBASE_DB_URL.rstrip("/")
        self.secret = Config.FIREBASE_DATABASE_SECRET
        self._session: Optional[aiohttp.ClientSession] = None
        self.last_error: str = ""
        self._known_categories: set[str] = set()
        self._mongo: Optional[MongoStore] = None
        if Config.MONGODB_URI and MOTOR_AVAILABLE:
            try:
                self._mongo = MongoStore(Config.MONGODB_URI, Config.MONGODB_DB_NAME)
                print(f"[DB] MongoDB backend initialized: {mask_mongo_uri(Config.MONGODB_URI)} (db={Config.MONGODB_DB_NAME})")
            except Exception as exc:
                print(f"[DBWarning] Failed to initialize MongoDB, falling back to Firebase: {exc}")
                self._mongo = None

    @property
    def db_mode(self) -> str:
        return "mongodb" if self._mongo is not None else "firebase"

    async def init_db(self) -> None:
        if self._mongo is not None:
            try:
                await self._mongo.ping()
                print(f"[DB] MongoDB ping OK (db={self._mongo.db_name})")
            except Exception as exc:
                print(f"[DBError] MongoDB ping failed ({exc}); check MONGODB_URI")

    async def switch_to_mongo(self, uri: str, db_name: str = "") -> tuple[bool, str]:
        if not MOTOR_AVAILABLE:
            return False, "motor/dnspython not installed on server."
        target_db = (db_name or Config.MONGODB_DB_NAME or "hotinhot").strip()
        candidate = MongoStore(uri.strip(), target_db)
        try:
            await candidate.ping()
        except Exception as exc:
            await candidate.close()
            return False, str(exc)
        old = self._mongo
        self._mongo = candidate
        self._known_categories.clear()
        if old is not None:
            await old.close()
        return True, mask_mongo_uri(uri)

    async def get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(limit=100, ttl_dns_cache=300)
            timeout = aiohttp.ClientTimeout(total=90, connect=15, sock_read=60)
            self._session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        return self._session

    async def close(self) -> None:
        if self._mongo is not None:
            await self._mongo.close()
        if self._session and not self._session.closed:
            await self._session.close()

    def _url(self, path: str, params: Optional[dict[str, Any]] = None) -> str:
        clean = path.strip("/").removesuffix(".json")
        url = f"{self.base_url}/{clean}.json"
        q: dict[str, Any] = {}
        if params:
            q.update(params)
        if self.secret:
            q["auth"] = self.secret
        if q:
            return f"{url}?{urlencode(q)}"
        return url

    async def _request_json(
        self,
        method: str,
        path: str,
        data: Any = None,
        params: Optional[dict[str, Any]] = None,
        retries: int = 2,
    ) -> tuple[int, Any, str]:
        session = await self.get_session()
        url = self._url(path, params=params)
        last_err = ""
        for attempt in range(retries + 1):
            try:
                kwargs: dict[str, Any] = {}
                if data is not None:
                    kwargs["json"] = data
                async with session.request(method, url, **kwargs) as resp:
                    status = resp.status
                    if 200 <= status < 300:
                        self.last_error = ""
                        if status == 204:
                            return status, True, ""
                        try:
                            body = await resp.json()
                        except Exception:
                            body = None
                        return status, body, ""
                    err_text = (await resp.text())[:220].strip()
                    last_err = f"HTTP {status}: {err_text}" if err_text else f"HTTP {status}"
                    self.last_error = last_err
                    if status in (429, 500, 502, 503, 504) and attempt < retries:
                        await asyncio.sleep(0.8 * (attempt + 1))
                        continue
                    print(f"[FirebaseError] {method} /{path} -> {last_err}")
                    return status, None, last_err
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                self.last_error = last_err
                if attempt < retries:
                    await asyncio.sleep(0.8 * (attempt + 1))
                    continue
                print(f"[FirebaseError] {method} /{path} -> {last_err}")
                return 0, None, last_err
            except Exception as exc:
                last_err = str(exc)
                self.last_error = last_err
                print(f"[FirebaseError] {method} /{path} -> {last_err}")
                return 0, None, last_err
        return 0, None, last_err

    async def get(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        if self._mongo is not None:
            res = await self._mongo.get(path, params=params)
            self.last_error = self._mongo.last_error
            return res
        status, body, _ = await self._request_json("GET", path, params=params, retries=2)
        return body if status == 200 else None

    async def put(self, path: str, data: Any) -> bool:
        if self._mongo is not None:
            ok = await self._mongo.put(path, data)
            self.last_error = self._mongo.last_error
            return ok
        status, _, _ = await self._request_json("PUT", path, data=data, retries=2)
        return status in (200, 204)

    async def patch(self, path: str, data: dict[str, Any]) -> bool:
        if self._mongo is not None:
            ok = await self._mongo.patch(path, data)
            self.last_error = self._mongo.last_error
            return ok
        status, _, _ = await self._request_json("PATCH", path, data=data, retries=2)
        return status in (200, 204)

    async def post(self, path: str, data: Any) -> Optional[str]:
        if self._mongo is not None:
            res_id = await self._mongo.post(path, data)
            self.last_error = self._mongo.last_error
            return res_id
        status, body, _ = await self._request_json("POST", path, data=data, retries=2)
        if status in (200, 201) and isinstance(body, dict):
            return body.get("name")
        return None

    async def delete(self, path: str) -> bool:
        if self._mongo is not None:
            ok = await self._mongo.delete(path)
            self.last_error = self._mongo.last_error
            return ok
        status, _, _ = await self._request_json("DELETE", path, retries=1)
        return status in (200, 204)

    # --- Catalog Methods ---
    async def push_movie(self, movie_payload: dict[str, Any]) -> Optional[str]:
        category = str(movie_payload.get("category") or "").strip()
        if category:
            await self.ensure_category(category)
        return await self.post("movies", movie_payload)

    async def get_movie(self, movie_key: str) -> Optional[dict[str, Any]]:
        data = await self.get(f"movies/{movie_key}")
        return data if isinstance(data, dict) else None

    async def get_all_movies(self) -> dict[str, dict[str, Any]]:
        data = await self.get("movies")
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if isinstance(v, dict)}
        # Chunked fallback if /movies.json is huge and a single GET timed out
        combined: dict[str, dict[str, Any]] = {}
        start_key: Optional[str] = None
        chunk_size = 1500
        while True:
            params: dict[str, Any] = {
                "orderBy": '"$key"',
                "limitToFirst": chunk_size + (1 if start_key else 0),
            }
            if start_key:
                params["startAt"] = f'"{start_key}"'
            chunk = await self.get("movies", params=params)
            if not isinstance(chunk, dict) or not chunk:
                break
            keys = sorted(chunk.keys())
            if start_key and keys and keys[0] == start_key:
                keys = keys[1:]
            if not keys:
                break
            for k in keys:
                val = chunk.get(k)
                if isinstance(val, dict):
                    combined[k] = val
            if len(keys) < chunk_size:
                break
            start_key = keys[-1]
        return combined

    async def get_existing_movie_keys_chunked(
        self,
        extract_targets_fn: Callable[[dict[str, Any]], list[tuple[int, int]]],
    ) -> tuple[set[tuple[int, int]], set[str]]:
        """Scan /movies in $key pages keeping only target tuples & fileUniqueIds to save RAM."""
        known_targets: set[tuple[int, int]] = set()
        known_unique_ids: set[str] = set()
        start_key: Optional[str] = None
        chunk_size = 1500
        while True:
            params: dict[str, Any] = {
                "orderBy": '"$key"',
                "limitToFirst": chunk_size + (1 if start_key else 0),
            }
            if start_key:
                params["startAt"] = f'"{start_key}"'
            chunk = await self.get("movies", params=params)
            if not isinstance(chunk, dict) or not chunk:
                break
            keys = sorted(chunk.keys())
            if start_key and keys and keys[0] == start_key:
                keys = keys[1:]
            if not keys:
                break
            for k in keys:
                rec = chunk.get(k)
                if not isinstance(rec, dict):
                    continue
                known_targets.update(extract_targets_fn(rec))
                uid_val = str(rec.get("fileUniqueId") or "").strip()
                if uid_val:
                    known_unique_ids.add(uid_val)
            if len(keys) < chunk_size:
                break
            start_key = keys[-1]
        return known_targets, known_unique_ids

    async def find_movies(self, query: str) -> list[tuple[str, dict[str, Any]]]:
        q = query.strip().lower()
        if not q:
            return []
        all_movies = await self.get_all_movies()
        matches: list[tuple[str, dict[str, Any]]] = []
        for k, item in all_movies.items():
            if k.lower() == q:
                matches.append((k, item))
                continue
            msg_id = str(item.get("messageId") or item.get("message_id") or "").strip()
            if msg_id and msg_id == query.strip():
                matches.append((k, item))
                continue
            hay = f"{item.get('title', '')} {item.get('file_name', '')} {item.get('fileName', '')} {item.get('quality', '')}".lower()
            if q in hay:
                matches.append((k, item))
        matches.sort(key=lambda pair: int(pair[1].get("createdAt") or 0), reverse=True)
        return matches

    async def delete_movie(self, movie_key: str) -> Optional[dict[str, Any]]:
        movie = await self.get_movie(movie_key)
        if not movie:
            return None
        ok = await self.delete(f"movies/{movie_key}")
        return movie if ok else None

    async def delete_all_movies(self) -> tuple[int, dict[str, dict[str, Any]]]:
        all_movies = await self.get_all_movies()
        if not all_movies:
            return (0, {})
        ok = await self.delete("movies")
        await self.delete("categories")
        self._known_categories.clear()
        return (len(all_movies), all_movies) if ok else (0, {})

    async def mark_all_as_new(self, limit: int = 0) -> int:
        all_movies = await self.get_all_movies()
        if not all_movies:
            return 0
        ordered = sorted(
            all_movies.items(),
            key=lambda pair: int(pair[1].get("createdAt") or 0),
            reverse=True,
        )
        if limit > 0:
            ordered = ordered[:limit]
        now_ms = int(time.time() * 1000)
        updated = 0
        batch: dict[str, Any] = {}
        for idx, (movie_key, _rec) in enumerate(ordered):
            batch[f"{movie_key}/createdAt"] = now_ms - (idx * 100)
            if len(batch) >= 200:
                if await self.patch("movies", batch):
                    updated += len(batch)
                batch = {}
        if batch:
            if await self.patch("movies", batch):
                updated += len(batch)
        return updated

    async def ensure_category(self, category_name: str) -> None:
        slug = "".join(c if c.isalnum() else "_" for c in category_name.lower()).strip("_")
        if slug and slug not in self._known_categories:
            if await self.put(f"categories/{slug}", {"name": category_name, "slug": slug}):
                self._known_categories.add(slug)

    # --- Password & Auto-Caption Settings ---
    async def get_settings(self) -> dict[str, Any]:
        data = await self.get("settings")
        return data if isinstance(data, dict) else {}

    async def get_storage_channels(self, settings: Optional[dict[str, Any]] = None) -> list[int]:
        if settings is None:
            settings = await self.get_settings()
        channels: list[int] = []
        seen: set[int] = set()
        for cid in Config.STORAGE_CHANNEL_IDS:
            if cid and cid not in seen:
                seen.add(cid)
                channels.append(cid)
        raw_extra = settings.get("storageChannels")
        items: list[Any] = []
        if isinstance(raw_extra, list):
            items = raw_extra
        elif isinstance(raw_extra, dict):
            items = list(raw_extra.values())
        elif isinstance(raw_extra, str):
            items = [p.strip() for p in raw_extra.replace(";", ",").split(",") if p.strip()]
        for item in items:
            try:
                num = int(str(item).strip())
                if num > 0:
                    num = int(f"-100{num}")
                if num and num not in seen:
                    seen.add(num)
                    channels.append(num)
            except (TypeError, ValueError):
                continue
        return channels

    async def add_storage_channel(self, channel_id: int) -> list[int]:
        cid = int(channel_id)
        if cid > 0:
            cid = int(f"-100{cid}")
        settings = await self.get_settings()
        current = await self.get_storage_channels(settings)
        if cid not in current:
            current.append(cid)
        extra_only = [c for c in current if c not in Config.STORAGE_CHANNEL_IDS]
        await self.patch("settings", {"storageChannels": extra_only})
        return current

    async def remove_storage_channel(self, channel_id: int) -> tuple[bool, list[int]]:
        cid = int(channel_id)
        if cid > 0:
            cid = int(f"-100{cid}")
        if cid in Config.STORAGE_CHANNEL_IDS:
            return False, await self.get_storage_channels()
        settings = await self.get_settings()
        current = await self.get_storage_channels(settings)
        updated = [c for c in current if c != cid]
        extra_only = [c for c in updated if c not in Config.STORAGE_CHANNEL_IDS]
        await self.patch("settings", {"storageChannels": extra_only})
        return len(updated) != len(current), updated

    async def set_site_password(self, new_password: str) -> bool:
        now_ms = int(time.time() * 1000)
        return await self.patch(
            "settings",
            {
                "userPassword": new_password,
                "passwordUpdatedAt": now_ms,
            },
        )

    async def clear_site_password(self) -> bool:
        now_ms = int(time.time() * 1000)
        return await self.patch(
            "settings",
            {
                "userPassword": "",
                "passwordUpdatedAt": now_ms,
            },
        )

    async def set_auto_caption(self, caption_text: str) -> bool:
        return await self.patch(
            "settings",
            {
                "autoCaption": caption_text,
                "autoCaptionEnabled": True,
                "autoCaptionUpdatedAt": int(time.time() * 1000),
            },
        )

    async def clear_auto_caption(self) -> bool:
        return await self.patch(
            "settings",
            {
                "autoCaption": "",
                "autoCaptionEnabled": False,
                "autoCaptionUpdatedAt": int(time.time() * 1000),
            },
        )

    async def set_premium_enabled(self, enabled: bool) -> bool:
        return await self.patch(
            "settings",
            {
                "premiumEnabled": bool(enabled),
                "premiumUpdatedAt": int(time.time() * 1000),
            },
        )

    async def set_verification_enabled(self, enabled: bool) -> bool:
        return await self.patch(
            "settings",
            {
                "verificationEnabled": bool(enabled),
                "verificationUpdatedAt": int(time.time() * 1000),
            },
        )

    async def set_free_delay_days(self, days: int) -> bool:
        safe_days = max(0, min(30, int(days)))
        return await self.patch(
            "settings",
            {
                "freeDelayDays": safe_days,
                "freeDelayUpdatedAt": int(time.time() * 1000),
            },
        )

    async def set_free_video_limit(self, limit: int) -> bool:
        safe_limit = max(0, min(500, int(limit)))
        return await self.patch(
            "settings",
            {
                "freeVideoLimit": safe_limit,
                "freeVideoLimitUpdatedAt": int(time.time() * 1000),
            },
        )

    async def set_premium_daily_limit(self, limit: int) -> bool:
        safe_limit = max(1, min(1000, int(limit)))
        return await self.patch(
            "settings",
            {
                "premiumDailyLimit": safe_limit,
                "premiumDailyLimitUpdatedAt": int(time.time() * 1000),
            },
        )

    async def get_quota_limits(self, settings: Optional[dict[str, Any]] = None) -> tuple[int, int]:
        if settings is None:
            settings = await self.get_settings()
        raw_free = settings.get("freeVideoLimit")
        raw_daily = settings.get("premiumDailyLimit")
        try:
            free_limit = max(0, int(raw_free)) if raw_free is not None and raw_free != "" else Config.FREE_VIDEO_LIMIT
        except (TypeError, ValueError):
            free_limit = Config.FREE_VIDEO_LIMIT
        try:
            daily_limit = max(1, int(raw_daily)) if raw_daily is not None and raw_daily != "" else Config.PREMIUM_DAILY_LIMIT
        except (TypeError, ValueError):
            daily_limit = Config.PREMIUM_DAILY_LIMIT
        return free_limit, daily_limit

    async def get_razorpay_credentials(self, settings: Optional[dict[str, Any]] = None) -> tuple[str, str, str]:
        if settings is None:
            settings = await self.get_settings()
        priv = await self.get("private_settings/razorpay")
        priv_dict = priv if isinstance(priv, dict) else {}
        key_id = str(settings.get("razorpayKeyId") or Config.RAZORPAY_KEY_ID or "").strip()
        key_secret = str(priv_dict.get("keySecret") or Config.RAZORPAY_KEY_SECRET or "").strip()
        webhook_secret = str(priv_dict.get("webhookSecret") or Config.RAZORPAY_WEBHOOK_SECRET or "").strip()
        return key_id, key_secret, webhook_secret

    async def set_razorpay_credentials(self, key_id: str, key_secret: str, webhook_secret: str = "") -> bool:
        now_ms = int(time.time() * 1000)
        ok_pub = await self.patch(
            "settings",
            {
                "razorpayKeyId": key_id.strip(),
                "razorpayUpdatedAt": now_ms,
            },
        )
        priv_payload: dict[str, Any] = {
            "keySecret": key_secret.strip(),
            "updatedAt": now_ms,
        }
        if webhook_secret.strip():
            priv_payload["webhookSecret"] = webhook_secret.strip()
        ok_priv = await self.patch("private_settings/razorpay", priv_payload)
        return ok_pub and ok_priv

    async def clear_razorpay_credentials(self) -> bool:
        now_ms = int(time.time() * 1000)
        ok_pub = await self.patch(
            "settings",
            {
                "razorpayKeyId": "",
                "razorpayUpdatedAt": now_ms,
            },
        )
        ok_priv = await self.delete("private_settings/razorpay")
        return ok_pub and ok_priv

    async def get_cashfree_credentials(self, settings: Optional[dict[str, Any]] = None) -> tuple[str, str, str]:
        if settings is None:
            settings = await self.get_settings()
        priv = await self.get("private_settings/cashfree")
        priv_dict = priv if isinstance(priv, dict) else {}
        app_id = str(settings.get("cashfreeAppId") or Config.CASHFREE_APP_ID or "").strip()
        secret_key = str(priv_dict.get("secretKey") or Config.CASHFREE_SECRET_KEY or "").strip()
        raw_env = str(settings.get("cashfreeEnv") or Config.CASHFREE_ENV or "").strip().lower()
        if raw_env not in ("production", "sandbox"):
            if secret_key.startswith("cfsk_ma_test_") or app_id.upper().startswith("TEST"):
                raw_env = "sandbox"
            else:
                raw_env = "production"
        return app_id, secret_key, raw_env

    async def set_cashfree_credentials(self, app_id: str, secret_key: str, env_mode: str = "") -> bool:
        now_ms = int(time.time() * 1000)
        clean_id = app_id.strip()
        clean_secret = secret_key.strip()
        resolved_env = env_mode.strip().lower()
        if resolved_env not in ("production", "sandbox"):
            resolved_env = "sandbox" if (clean_secret.startswith("cfsk_ma_test_") or clean_id.upper().startswith("TEST")) else "production"
        ok_pub = await self.patch(
            "settings",
            {
                "cashfreeAppId": clean_id,
                "cashfreeEnv": resolved_env,
                "cashfreeUpdatedAt": now_ms,
            },
        )
        ok_priv = await self.patch(
            "private_settings/cashfree",
            {
                "secretKey": clean_secret,
                "updatedAt": now_ms,
            },
        )
        return ok_pub and ok_priv

    async def clear_cashfree_credentials(self) -> bool:
        now_ms = int(time.time() * 1000)
        ok_pub = await self.patch(
            "settings",
            {
                "cashfreeAppId": "",
                "cashfreeEnv": "",
                "cashfreeUpdatedAt": now_ms,
            },
        )
        ok_priv = await self.delete("private_settings/cashfree")
        return ok_pub and ok_priv

    @staticmethod
    def normalize_category_name(category: str) -> str:
        clean = str(category or "").strip()
        low = clean.lower()
        if low in ("18", "18+", "adult", "adult++", "18plus", "18 plus"):
            return "18+"
        if low in ("webseries", "web series", "series"):
            return "Web Series"
        if low in ("bollywood", "hindi"):
            return "Bollywood"
        if low in ("hollywood", "english"):
            return "Hollywood"
        if low == "south":
            return "South"
        if low == "bangla":
            return "Bangla"
        if low == "anime":
            return "Anime"
        return clean

    async def set_movie_category(self, movie_key: str, category: str) -> bool:
        movie = await self.get_movie(movie_key)
        if not movie:
            return False
        clean_cat = self.normalize_category_name(category)
        if not clean_cat:
            return False
        await self.ensure_category(clean_cat)
        return await self.patch(
            f"movies/{movie_key}",
            {
                "category": clean_cat,
                "manualCategory": True,
            },
        )

    async def set_default_category(self, category: str) -> bool:
        raw = str(category or "").strip()
        clean_cat = "" if raw.lower() in ("", "auto", "off", "none", "clear") else self.normalize_category_name(raw)
        if clean_cat:
            await self.ensure_category(clean_cat)
        return await self.patch(
            "settings",
            {
                "defaultCategory": clean_cat,
                "defaultCategoryUpdatedAt": int(time.time() * 1000),
            },
        )

    async def set_all_movies_category(self, category: str) -> int:
        clean_cat = self.normalize_category_name(category)
        if not clean_cat:
            return 0
        all_movies = await self.get_all_movies()
        if not all_movies:
            return 0
        updated_movies = 0
        batch: dict[str, Any] = {}
        batch_movies = 0
        for movie_key in all_movies:
            batch[f"{movie_key}/category"] = clean_cat
            batch[f"{movie_key}/manualCategory"] = True
            batch_movies += 1
            if batch_movies >= 100:
                if await self.patch("movies", batch):
                    updated_movies += batch_movies
                batch = {}
                batch_movies = 0
        if batch:
            if await self.patch("movies", batch):
                updated_movies += batch_movies
        await self.delete("categories")
        self._known_categories.clear()
        await self.ensure_category(clean_cat)
        return updated_movies

    async def strip_movie_caption(self, movie_key: str) -> bool:
        movie = await self.get_movie(movie_key)
        if not movie:
            return False
        appended = str(movie.get("appendedCaption") or "").strip()
        caption = str(movie.get("caption") or "")
        overview = str(movie.get("overview") or "")
        if appended:
            caption = caption.replace(appended, "").strip()
            overview = overview.replace(appended, "").strip()
        else:
            caption = ""
        return await self.patch(
            f"movies/{movie_key}",
            {
                "caption": caption,
                "appendedCaption": "",
                "overview": overview,
            },
        )

    # --- Comments & Verification Methods ---
    async def save_comment(self, record: dict[str, Any]) -> Optional[str]:
        return await self.post("comments", record)

    async def get_recent_comments(self, limit: int = 20) -> list[tuple[str, dict[str, Any]]]:
        data = await self.get("comments")
        if not isinstance(data, dict):
            return []
        entries = [(k, v) for k, v in data.items() if isinstance(v, dict)]
        entries.sort(key=lambda pair: int(pair[1].get("createdAt") or 0), reverse=True)
        return entries[:limit]

    async def delete_comment(self, comment_id: str) -> bool:
        clean_id = str(comment_id or "").strip()
        if not clean_id:
            return False
        return await self.delete(f"comments/{clean_id}")

    async def clear_comments(self) -> bool:
        return await self.delete("comments")

    async def save_verification(self, token: str, record: dict[str, Any]) -> bool:
        return await self.put(f"verifications/{token}", record)

    async def get_verification(self, token: str) -> Optional[dict[str, Any]]:
        data = await self.get(f"verifications/{token}")
        return data if isinstance(data, dict) else None

    async def update_verification(self, token: str, patch_data: dict[str, Any]) -> bool:
        return await self.patch(f"verifications/{token}", patch_data)

    # --- Premium & User Profile Methods (/premium_users/{id} + /users/{id}) ---
    async def save_premium_request(self, request_id: str, payload: dict[str, Any]) -> bool:
        return await self.put(f"premium_requests/{request_id}", payload)

    async def approve_premium(
        self,
        user_key: str,
        days: int,
        request_id: str = "",
        plan_label: str = "",
    ) -> int:
        now_ms = int(time.time() * 1000)
        existing_prem = await self.get(f"premium_users/{user_key}") or {}
        existing_user = await self.get(f"users/{user_key}") or {}
        current_exp = max(
            int(existing_prem.get("expiresAt") or 0),
            int(existing_user.get("premiumExpiresAt") or 0),
        )
        base_ms = current_exp if current_exp > now_ms else now_ms
        new_exp = base_ms + (days * 86400 * 1000)
        resolved_label = plan_label.strip() or f"{days} Days Premium"

        # Save in /premium_users/{id} as specified
        await self.put(
            f"premium_users/{user_key}",
            {
                "userKey": user_key,
                "active": True,
                "days": days,
                "planLabel": resolved_label,
                "grantedAt": now_ms,
                "expiresAt": new_exp,
            },
        )
        # Keep /users/{id} synchronized for profile lookup
        await self.patch(
            f"users/{user_key}",
            {
                "userKey": user_key,
                "isPremium": True,
                "premiumPlan": resolved_label,
                "premiumExpiresAt": new_exp,
                "updatedAt": now_ms,
            },
        )
        if request_id:
            await self.patch(
                f"premium_requests/{request_id}",
                {"status": "approved", "approvedAt": now_ms},
            )
        return new_exp

    async def save_razorpay_order(self, order_id: str, payload: dict[str, Any]) -> bool:
        return await self.put(f"razorpay_orders/{order_id}", payload)

    async def get_razorpay_order(self, order_id: str) -> Optional[dict[str, Any]]:
        data = await self.get(f"razorpay_orders/{order_id}")
        return data if isinstance(data, dict) else None

    async def update_razorpay_order(self, order_id: str, patch_data: dict[str, Any]) -> bool:
        return await self.patch(f"razorpay_orders/{order_id}", patch_data)

    async def save_cashfree_order(self, order_id: str, payload: dict[str, Any]) -> bool:
        return await self.put(f"cashfree_orders/{order_id}", payload)

    async def get_cashfree_order(self, order_id: str) -> Optional[dict[str, Any]]:
        data = await self.get(f"cashfree_orders/{order_id}")
        return data if isinstance(data, dict) else None

    async def update_cashfree_order(self, order_id: str, patch_data: dict[str, Any]) -> bool:
        return await self.patch(f"cashfree_orders/{order_id}", patch_data)

    @staticmethod
    def extract_user_quota_summary(
        user: dict[str, Any],
        free_limit: int,
        daily_limit: int,
    ) -> dict[str, Any]:
        today = ist_today_str()
        raw_free = user.get("freeVideoIds") if isinstance(user.get("freeVideoIds"), list) else []
        free_ids = [str(x).strip() for x in raw_free if str(x).strip()]
        raw_daily = user.get("dailyVideoIds") if isinstance(user.get("dailyVideoIds"), list) else []
        daily_date = str(user.get("dailyDate") or "").strip()
        daily_ids = [str(x).strip() for x in raw_daily if str(x).strip()] if daily_date == today else []
        return {
            "freeUsed": len(free_ids),
            "freeLimit": free_limit,
            "dailyUsed": len(daily_ids),
            "dailyLimit": daily_limit,
            "dailyDate": today,
            "freeVideoIds": free_ids,
            "dailyVideoIds": daily_ids,
        }

    async def consume_video_quota(self, user_key: str, movie_id: str) -> dict[str, Any]:
        clean_id = str(movie_id or "").strip() or "unknown"
        settings = await self.get_settings()
        free_limit, daily_limit = await self.get_quota_limits(settings)
        prem_status = await self.check_premium(user_key)
        is_premium = bool(prem_status["active"])
        user = await self.get_user(user_key)
        summary = self.extract_user_quota_summary(user, free_limit, daily_limit)
        now_ms = int(time.time() * 1000)

        if is_premium:
            daily_ids = list(summary["dailyVideoIds"])
            if clean_id in daily_ids:
                return {
                    "allowed": True,
                    "alreadyCounted": True,
                    "isPremium": True,
                    "freeUsed": summary["freeUsed"],
                    "freeLimit": free_limit,
                    "dailyUsed": len(daily_ids),
                    "dailyLimit": daily_limit,
                    "dailyDate": summary["dailyDate"],
                }
            if len(daily_ids) >= daily_limit:
                return {
                    "allowed": False,
                    "reason": "premium_daily_limit",
                    "isPremium": True,
                    "freeUsed": summary["freeUsed"],
                    "freeLimit": free_limit,
                    "dailyUsed": len(daily_ids),
                    "dailyLimit": daily_limit,
                    "dailyDate": summary["dailyDate"],
                    "message": f"Aaj ki Premium limit ({daily_limit}/{daily_limit} files) poori ho gayi hai! Kal subah 12:00 AM IST pe dubara {daily_limit} files reset hongi.",
                }
            daily_ids.append(clean_id)
            await self.patch_user(
                user_key,
                {
                    "userKey": user_key,
                    "dailyDate": summary["dailyDate"],
                    "dailyVideoIds": daily_ids[-1000:],
                    "updatedAt": now_ms,
                },
            )
            return {
                "allowed": True,
                "alreadyCounted": False,
                "isPremium": True,
                "freeUsed": summary["freeUsed"],
                "freeLimit": free_limit,
                "dailyUsed": len(daily_ids),
                "dailyLimit": daily_limit,
                "dailyDate": summary["dailyDate"],
            }

        free_ids = list(summary["freeVideoIds"])
        if clean_id in free_ids:
            return {
                "allowed": True,
                "alreadyCounted": True,
                "isPremium": False,
                "freeUsed": len(free_ids),
                "freeLimit": free_limit,
                "dailyUsed": summary["dailyUsed"],
                "dailyLimit": daily_limit,
                "dailyDate": summary["dailyDate"],
            }
        if len(free_ids) >= free_limit:
            return {
                "allowed": False,
                "reason": "free_limit_reached",
                "isPremium": False,
                "freeUsed": len(free_ids),
                "freeLimit": free_limit,
                "dailyUsed": summary["dailyUsed"],
                "dailyLimit": daily_limit,
                "dailyDate": summary["dailyDate"],
                "message": f"Aapke {free_limit} free videos complete ho gaye hain! Aage videos aur roz {daily_limit} files paane ke liye Premium buy karein.",
            }
        free_ids.append(clean_id)
        await self.patch_user(
            user_key,
            {
                "userKey": user_key,
                "freeVideoIds": free_ids[-500:],
                "updatedAt": now_ms,
            },
        )
        return {
            "allowed": True,
            "alreadyCounted": False,
            "isPremium": False,
            "freeUsed": len(free_ids),
            "freeLimit": free_limit,
            "dailyUsed": summary["dailyUsed"],
            "dailyLimit": daily_limit,
            "dailyDate": summary["dailyDate"],
        }

    async def reject_premium(self, request_id: str) -> bool:
        now_ms = int(time.time() * 1000)
        return await self.patch(
            f"premium_requests/{request_id}",
            {"status": "rejected", "rejectedAt": now_ms},
        )

    async def revoke_premium(self, user_key: str) -> bool:
        now_ms = int(time.time() * 1000)
        await self.delete(f"premium_users/{user_key}")
        return await self.patch(
            f"users/{user_key}",
            {"isPremium": False, "premiumExpiresAt": 0, "updatedAt": now_ms},
        )

    async def check_premium(self, user_key: str) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        prem = await self.get(f"premium_users/{user_key}") or {}
        user = await self.get(f"users/{user_key}") or {}
        expires_at = max(int(prem.get("expiresAt") or 0), int(user.get("premiumExpiresAt") or 0))
        active = bool(expires_at > now_ms and (prem.get("active", True) or user.get("isPremium")))
        return {
            "userKey": user_key,
            "active": active,
            "expiresAt": expires_at,
            "remainingMs": max(0, expires_at - now_ms),
            "planLabel": prem.get("planLabel") or user.get("premiumPlan") or "Premium",
        }

    async def get_user(self, user_key: str) -> dict[str, Any]:
        data = await self.get(f"users/{user_key}")
        return data if isinstance(data, dict) else {}

    async def patch_user(self, user_key: str, payload: dict[str, Any]) -> bool:
        return await self.patch(f"users/{user_key}", payload)

    async def get_all_web_users(self) -> dict[str, dict[str, Any]]:
        data = await self.get("users")
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict)}

    async def get_all_premium_users(self) -> dict[str, dict[str, Any]]:
        data = await self.get("premium_users")
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict)}

    async def get_all_premium_requests(self) -> dict[str, dict[str, Any]]:
        data = await self.get("premium_requests")
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict)}

    # --- Bot Subscribers & Login Activity Logs ---
    async def upsert_bot_user(
        self,
        user_id: int,
        first_name: str = "",
        last_name: str = "",
        username: str = "",
    ) -> bool:
        if not user_id:
            return False
        now_ms = int(time.time() * 1000)
        uid_str = str(user_id)
        existing = await self.get(f"bot_users/{uid_str}")
        payload: dict[str, Any] = {
            "userId": user_id,
            "firstName": first_name,
            "lastName": last_name,
            "username": username,
            "blocked": False,
            "lastActiveAt": now_ms,
        }
        if not isinstance(existing, dict) or not existing.get("joinedAt"):
            payload["joinedAt"] = now_ms
        return await self.patch(f"bot_users/{uid_str}", payload)

    async def get_all_bot_users(self) -> dict[str, dict[str, Any]]:
        data = await self.get("bot_users")
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict)}

    async def mark_bot_user_blocked(self, user_id: int | str, blocked: bool = True) -> bool:
        return await self.patch(
            f"bot_users/{user_id}",
            {"blocked": bool(blocked), "updatedAt": int(time.time() * 1000)},
        )

    async def record_login_event(self, payload: dict[str, Any]) -> Optional[str]:
        return await self.post("login_logs", payload)

    async def get_recent_login_logs(self, limit: int = 30) -> list[dict[str, Any]]:
        data = await self.get("login_logs")
        if not isinstance(data, dict):
            return []
        entries = [v for v in data.values() if isinstance(v, dict)]
        entries.sort(key=lambda item: int(item.get("createdAt") or 0), reverse=True)
        return entries[:limit]

    async def get_catalog_page(
        self,
        limit: int = 0,
        before_created_at: int = 0,
        tail: int = 0,
    ) -> dict[str, dict[str, Any]]:
        if self._mongo is not None:
            return await self._mongo.get_catalog_page(
                limit=limit,
                before_created_at=before_created_at,
                tail=tail,
            )
        if tail > 0:
            data = await self.get("movies", params={"orderBy": '"$key"', "limitToLast": tail})
            return data if isinstance(data, dict) else {}
        return await self.get_all_movies()

    async def get_db_stats(self) -> dict[str, Any]:
        if self._mongo is not None:
            counts = await self._mongo.get_counts()
            return {
                "mode": "mongodb",
                "dbName": self._mongo.db_name,
                "uriMasked": mask_mongo_uri(self._mongo.uri),
                "counts": counts,
            }
        return {
            "mode": "firebase",
            "firebaseUrl": self.base_url,
            "counts": {},
        }

    async def migrate_from_firebase(self, source_fb_url: str, source_secret: str = "") -> dict[str, int]:
        if self._mongo is None:
            raise RuntimeError("MongoDB is not connected. Set MONGODB_URI or run /setmongo first.")
        fb_base = source_fb_url.strip().rstrip("/")
        if not fb_base.startswith(("http://", "https://")):
            raise ValueError("Invalid Firebase RTDB URL.")

        session = await self.get_session()

        async def _fb_fetch(path: str, params: Optional[dict[str, Any]] = None) -> Any:
            q: dict[str, Any] = dict(params or {})
            if source_secret:
                q["auth"] = source_secret
            url = f"{fb_base}/{path.strip('/')}.json"
            if q:
                url = f"{url}?{urlencode(q)}"
            async with session.get(url) as resp:
                if resp.status != 200:
                    err_body = (await resp.text())[:180]
                    raise RuntimeError(f"Firebase /{path} HTTP {resp.status}: {err_body}")
                return await resp.json()

        stats: dict[str, int] = {}

        # 1. Chunked migration for /movies (supports 10,000+ entries safely)
        movies_migrated = 0
        start_key: Optional[str] = None
        chunk_size = 1000
        while True:
            p: dict[str, Any] = {
                "orderBy": '"$key"',
                "limitToFirst": chunk_size + (1 if start_key else 0),
            }
            if start_key:
                p["startAt"] = f'"{start_key}"'
            chunk = await _fb_fetch("movies", params=p)
            if not isinstance(chunk, dict) or not chunk:
                break
            keys = sorted(chunk.keys())
            if start_key and keys and keys[0] == start_key:
                keys = keys[1:]
            if not keys:
                break
            sub_dict = {k: chunk[k] for k in keys if isinstance(chunk.get(k), dict)}
            if sub_dict:
                movies_migrated += await self._mongo.upsert_collection_dict("movies", sub_dict)
            if len(keys) < chunk_size:
                break
            start_key = keys[-1]
        stats["movies"] = movies_migrated

        # 2. Migrate smaller collections cleanly
        for col_name in (
            "categories",
            "settings",
            "users",
            "premium_users",
            "premium_requests",
            "bot_users",
            "comments",
            "login_logs",
            "verifications",
        ):
            try:
                raw = await _fb_fetch(col_name)
                if isinstance(raw, dict) and raw:
                    stats[col_name] = await self._mongo.upsert_collection_dict(col_name, raw)
                else:
                    stats[col_name] = 0
            except Exception as exc:
                print(f"[MigrateSkip] /{col_name}: {exc}")
                stats[col_name] = 0

        await self._mongo.ensure_indexes()
        return stats


