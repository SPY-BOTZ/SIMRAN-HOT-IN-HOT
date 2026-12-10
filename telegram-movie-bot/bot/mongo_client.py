"""
Async MongoDB storage backend for HOT IN HOT Telegram Bot & aiohttp server.
Provides 100% compatible RTDB-style operations (/movies, /categories, /settings,
/users, /premium_users, /premium_requests, /bot_users, /comments, /verifications, /login_logs)
using Motor (asyncio MongoDB driver).
"""

import re
import secrets
import time
from typing import Any, Optional
from urllib.parse import urlparse

try:
    from motor.motor_asyncio import AsyncIOMotorClient
    from pymongo import UpdateOne
    MOTOR_AVAILABLE = True
except ImportError:  # pragma: no cover
    AsyncIOMotorClient = None  # type: ignore
    UpdateOne = None  # type: ignore
    MOTOR_AVAILABLE = False


def mask_mongo_uri(uri: str) -> str:
    raw = str(uri or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        if parsed.password:
            user = parsed.username or "user"
            host = parsed.hostname or "cluster"
            return f"{parsed.scheme}://{user}:***@{host}"
        return f"{parsed.scheme}://{parsed.hostname or 'mongodb'}"
    except Exception:
        return re.sub(r"://([^:@]+):([^@]+)@", r"://\1:***@", raw)[:64]


def _clean_doc(doc: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(doc, dict):
        return {}
    return {k: v for k, v in doc.items() if k != "_id"}


def _sanitize_mongo_payload(value: Any) -> Any:
    """Block untrusted MongoDB $-operator keys in dict payloads."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.startswith("$") or key_str == "_id":
                continue
            cleaned[key_str] = _sanitize_mongo_payload(v)
        return cleaned
    if isinstance(value, list):
        return [_sanitize_mongo_payload(item) for item in value]
    return value


def _generate_sort_id() -> str:
    return f"m_{int(time.time() * 1000):013d}_{secrets.token_hex(4)}"


class MongoStore:
    def __init__(self, uri: str, db_name: str = "hotinhot") -> None:
        if not MOTOR_AVAILABLE:
            raise RuntimeError("motor/pymongo is not installed. Run pip install motor dnspython")
        self.uri = uri.strip()
        self.db_name = (db_name or "hotinhot").strip() or "hotinhot"
        self.client = AsyncIOMotorClient(
            self.uri,
            serverSelectionTimeoutMS=8000,
            connectTimeoutMS=8000,
            socketTimeoutMS=30000,
        )
        self.db = self.client[self.db_name]
        self.last_error: str = ""
        self._indexes_ensured = False

    async def _resolve_case_matched_db(self) -> None:
        try:
            existing = await self.client.list_database_names()
            target_lower = self.db_name.lower()
            for name in existing:
                if name.lower() == target_lower and name != self.db_name:
                    print(
                        f"[DB] Auto-matched existing MongoDB database case: '{self.db_name}' -> '{name}'"
                    )
                    self.db_name = name
                    self.db = self.client[name]
                    break
        except Exception:
            pass

    async def _maybe_fix_case_conflict(self, exc: Exception) -> bool:
        msg = str(exc)
        if "13297" not in msg and "different case" not in msg.lower():
            return False
        m = re.search(r"already have:\s*\[([^\]]+)\]", msg)
        if m:
            matched_name = m.group(1).strip()
            if matched_name and matched_name != self.db_name:
                print(
                    f"[DB] Switching MongoDB database case on conflict: '{self.db_name}' -> '{matched_name}'"
                )
                self.db_name = matched_name
                self.db = self.client[matched_name]
                self._indexes_ensured = False
                return True
        prev_name = self.db_name
        await self._resolve_case_matched_db()
        if self.db_name != prev_name:
            self._indexes_ensured = False
            return True
        return False

    async def ping(self) -> bool:
        await self.client.admin.command("ping")
        await self._resolve_case_matched_db()
        await self.ensure_indexes()
        return True

    async def ensure_indexes(self) -> None:
        if self._indexes_ensured:
            return
        try:
            await self.db["movies"].create_index([("createdAt", -1)])
            await self.db["movies"].create_index([("category", 1)])
            await self.db["movies"].create_index([("messageId", 1)])
            await self.db["comments"].create_index([("createdAt", -1)])
            await self.db["login_logs"].create_index([("createdAt", -1)])
            self._indexes_ensured = True
        except Exception as exc:
            if await self._maybe_fix_case_conflict(exc):
                try:
                    await self.db["movies"].create_index([("createdAt", -1)])
                    await self.db["movies"].create_index([("category", 1)])
                    await self.db["movies"].create_index([("messageId", 1)])
                    await self.db["comments"].create_index([("createdAt", -1)])
                    await self.db["login_logs"].create_index([("createdAt", -1)])
                    self._indexes_ensured = True
                    return
                except Exception as retry_exc:
                    print(f"[MongoIndexWarning] {retry_exc}")
                    return
            print(f"[MongoIndexWarning] {exc}")

    async def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass

    @staticmethod
    def _split_path(path: str) -> list[str]:
        clean = str(path or "").strip("/").removesuffix(".json")
        return [p for p in clean.split("/") if p]

    async def get(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        parts = self._split_path(path)
        if not parts:
            return None

        col_name = parts[0]
        try:
            if col_name == "settings":
                doc = await self.db["settings"].find_one({"_id": "global"})
                data = _clean_doc(doc)
                cur: Any = data
                for seg in parts[1:]:
                    if isinstance(cur, dict) and seg in cur:
                        cur = cur[seg]
                    else:
                        return None
                return cur

            col = self.db[col_name]
            if len(parts) == 1:
                query: dict[str, Any] = {}
                sort_dir = 1
                limit_n = 0
                if params:
                    start_raw = params.get("startAt")
                    end_raw = params.get("endAt")
                    if isinstance(start_raw, str):
                        start_val = start_raw.strip('"')
                        if start_val:
                            query.setdefault("_id", {})["$gte"] = start_val
                    if isinstance(end_raw, str):
                        end_val = end_raw.strip('"')
                        if end_val:
                            query.setdefault("_id", {})["$lte"] = end_val
                    if params.get("limitToLast"):
                        sort_dir = -1
                        limit_n = max(1, int(params["limitToLast"]))
                    elif params.get("limitToFirst"):
                        sort_dir = 1
                        limit_n = max(1, int(params["limitToFirst"]))

                cursor = col.find(query).sort("_id", sort_dir)
                if limit_n > 0:
                    cursor = cursor.limit(limit_n)
                docs = await cursor.to_list(length=limit_n if limit_n > 0 else None)
                if sort_dir == -1:
                    docs.reverse()
                self.last_error = ""
                return {str(d["_id"]): _clean_doc(d) for d in docs if isinstance(d, dict) and "_id" in d}

            doc_id = parts[1]
            doc = await col.find_one({"_id": doc_id})
            if not doc:
                return None
            cur_val: Any = _clean_doc(doc)
            for seg in parts[2:]:
                if isinstance(cur_val, dict) and seg in cur_val:
                    cur_val = cur_val[seg]
                else:
                    return None
            self.last_error = ""
            return cur_val
        except Exception as exc:
            self.last_error = str(exc)
            print(f"[MongoError] GET /{path} -> {exc}")
            return None

    async def put(self, path: str, data: Any, _retried: bool = False) -> bool:
        parts = self._split_path(path)
        if not parts:
            return False
        col_name = parts[0]
        try:
            if col_name == "settings":
                if len(parts) == 1:
                    payload = _sanitize_mongo_payload(data if isinstance(data, dict) else {})
                    await self.db["settings"].replace_one({"_id": "global"}, {"_id": "global", **payload}, upsert=True)
                    return True
                nested_key = ".".join(parts[1:])
                await self.db["settings"].update_one(
                    {"_id": "global"},
                    {"$set": {nested_key: _sanitize_mongo_payload(data)}},
                    upsert=True,
                )
                return True

            if len(parts) == 1:
                if isinstance(data, dict):
                    ops = []
                    for doc_id, doc_val in data.items():
                        if isinstance(doc_val, dict):
                            clean_val = _sanitize_mongo_payload(doc_val)
                            ops.append(
                                UpdateOne(
                                    {"_id": str(doc_id)},
                                    {"$set": clean_val},
                                    upsert=True,
                                )
                            )
                    if ops:
                        await self.db[col_name].bulk_write(ops, ordered=False)
                return True

            doc_id = parts[1]
            if len(parts) == 2:
                payload = _sanitize_mongo_payload(data if isinstance(data, dict) else {"value": data})
                await self.db[col_name].replace_one({"_id": doc_id}, {"_id": doc_id, **payload}, upsert=True)
                return True

            nested_field = ".".join(parts[2:])
            await self.db[col_name].update_one(
                {"_id": doc_id},
                {"$set": {nested_field: _sanitize_mongo_payload(data)}},
                upsert=True,
            )
            return True
        except Exception as exc:
            if not _retried and await self._maybe_fix_case_conflict(exc):
                return await self.put(path, data, _retried=True)
            self.last_error = str(exc)
            print(f"[MongoError] PUT /{path} -> {exc}")
            return False

    async def patch(self, path: str, data: dict[str, Any], _retried: bool = False) -> bool:
        parts = self._split_path(path)
        if not parts or not isinstance(data, dict):
            return False
        col_name = parts[0]
        try:
            if col_name == "settings":
                prefix = ".".join(parts[1:])
                set_doc: dict[str, Any] = {}
                for k, v in data.items():
                    key_path = f"{prefix}.{k}".strip(".")
                    key_path = key_path.replace("/", ".")
                    if key_path.startswith("$"):
                        continue
                    set_doc[key_path] = _sanitize_mongo_payload(v)
                if not set_doc:
                    return True
                await self.db["settings"].update_one({"_id": "global"}, {"$set": set_doc}, upsert=True)
                return True

            if len(parts) == 1:
                # Batch multi-path update like {"-Key/category": "18+", "-Key/manualCategory": True}
                grouped: dict[str, dict[str, Any]] = {}
                for raw_key, val in data.items():
                    if "/" in str(raw_key):
                        doc_id, sub_field = str(raw_key).split("/", 1)
                        field_dot = sub_field.replace("/", ".")
                        if field_dot and not field_dot.startswith("$"):
                            grouped.setdefault(doc_id, {})[field_dot] = _sanitize_mongo_payload(val)
                    elif isinstance(val, dict):
                        grouped.setdefault(str(raw_key), {}).update(_sanitize_mongo_payload(val))

                if grouped:
                    ops = [
                        UpdateOne({"_id": doc_id}, {"$set": fields}, upsert=True)
                        for doc_id, fields in grouped.items()
                        if fields
                    ]
                    if ops:
                        await self.db[col_name].bulk_write(ops, ordered=False)
                return True

            doc_id = parts[1]
            prefix = ".".join(parts[2:])
            set_fields: dict[str, Any] = {}
            for k, v in data.items():
                fp = f"{prefix}.{k}".strip(".").replace("/", ".")
                if fp and not fp.startswith("$"):
                    set_fields[fp] = _sanitize_mongo_payload(v)
            if not set_fields:
                return True
            await self.db[col_name].update_one({"_id": doc_id}, {"$set": set_fields}, upsert=True)
            return True
        except Exception as exc:
            if not _retried and await self._maybe_fix_case_conflict(exc):
                return await self.patch(path, data, _retried=True)
            self.last_error = str(exc)
            print(f"[MongoError] PATCH /{path} -> {exc}")
            return False

    async def post(self, path: str, data: Any, _retried: bool = False) -> Optional[str]:
        parts = self._split_path(path)
        if not parts:
            return None
        new_id = _generate_sort_id()
        col_name = parts[0]
        try:
            if col_name == "settings":
                sub_path = ".".join(parts[1:] + [new_id])
                await self.db["settings"].update_one(
                    {"_id": "global"},
                    {"$set": {sub_path: _sanitize_mongo_payload(data)}},
                    upsert=True,
                )
                return new_id

            if len(parts) == 1:
                payload = _sanitize_mongo_payload(data if isinstance(data, dict) else {"value": data})
                await self.db[col_name].insert_one({"_id": new_id, **payload})
                return new_id

            doc_id = parts[1]
            sub_path = ".".join(parts[2:] + [new_id])
            await self.db[col_name].update_one(
                {"_id": doc_id},
                {"$set": {sub_path: _sanitize_mongo_payload(data)}},
                upsert=True,
            )
            return new_id
        except Exception as exc:
            if not _retried and await self._maybe_fix_case_conflict(exc):
                return await self.post(path, data, _retried=True)
            self.last_error = str(exc)
            print(f"[MongoError] POST /{path} -> {exc}")
            return None

    async def delete(self, path: str) -> bool:
        parts = self._split_path(path)
        if not parts:
            return False
        col_name = parts[0]
        try:
            if col_name == "settings":
                if len(parts) == 1:
                    await self.db["settings"].delete_one({"_id": "global"})
                    return True
                unset_key = ".".join(parts[1:])
                await self.db["settings"].update_one({"_id": "global"}, {"$unset": {unset_key: ""}})
                return True

            if len(parts) == 1:
                await self.db[col_name].delete_many({})
                return True
            if len(parts) == 2:
                await self.db[col_name].delete_one({"_id": parts[1]})
                return True
            unset_key = ".".join(parts[2:])
            await self.db[col_name].update_one({"_id": parts[1]}, {"$unset": {unset_key: ""}})
            return True
        except Exception as exc:
            self.last_error = str(exc)
            print(f"[MongoError] DELETE /{path} -> {exc}")
            return False

    async def get_catalog_page(
        self,
        limit: int = 0,
        before_created_at: int = 0,
        tail: int = 0,
    ) -> dict[str, dict[str, Any]]:
        try:
            col = self.db["movies"]
            if tail > 0:
                docs = await col.find({}).sort("createdAt", -1).limit(tail).to_list(length=tail)
                return {str(d["_id"]): _clean_doc(d) for d in docs if isinstance(d, dict)}

            query: dict[str, Any] = {}
            if before_created_at > 0:
                query["createdAt"] = {"$lt": before_created_at}
            cursor = col.find(query).sort("createdAt", -1)
            if limit > 0:
                cursor = cursor.limit(limit)
            docs = await cursor.to_list(length=limit if limit > 0 else None)
            return {str(d["_id"]): _clean_doc(d) for d in docs if isinstance(d, dict)}
        except Exception as exc:
            self.last_error = str(exc)
            print(f"[MongoError] get_catalog_page -> {exc}")
            return {}

    async def get_counts(self) -> dict[str, int]:
        collections = ("movies", "categories", "users", "premium_users", "premium_requests", "bot_users", "comments")
        counts: dict[str, int] = {}
        for name in collections:
            try:
                counts[name] = int(await self.db[name].count_documents({}))
            except Exception:
                counts[name] = 0
        return counts

    async def upsert_collection_dict(self, col_name: str, data: dict[str, Any], _retried: bool = False) -> int:
        try:
            if col_name == "settings":
                clean = _sanitize_mongo_payload(data)
                await self.db["settings"].update_one({"_id": "global"}, {"$set": clean}, upsert=True)
                return 1
            if not isinstance(data, dict) or not data:
                return 0
            ops = []
            for doc_id, doc_val in data.items():
                if isinstance(doc_val, dict):
                    clean_val = _sanitize_mongo_payload(doc_val)
                    ops.append(
                        UpdateOne(
                            {"_id": str(doc_id)},
                            {"$set": clean_val},
                            upsert=True,
                        )
                    )
            if not ops:
                return 0
            written = 0
            for i in range(0, len(ops), 500):
                batch = ops[i : i + 500]
                await self.db[col_name].bulk_write(batch, ordered=False)
                written += len(batch)
            return written
        except Exception as exc:
            if not _retried and await self._maybe_fix_case_conflict(exc):
                return await self.upsert_collection_dict(col_name, data, _retried=True)
            raise
