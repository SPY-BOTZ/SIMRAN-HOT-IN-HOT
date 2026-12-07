"""
Auto-fetch TMDB metadata utility for Firebase Realtime Database catalog sync.
Automatically fetches and stores IMDB rating, cast, language, quality, runtime,
director, writer, genres, and posters for every file indexed into Firebase /movies.
"""

import asyncio
import time
from typing import Any, Optional

from .config import Config
from .firebase_client import FirebaseClient
from .tmdb_helper import (
    clean_title_text,
    detect_file_format,
    fetch_tmdb_details,
    is_adult_18_hint,
    parse_media_metadata,
)

_SYNC_LOCK = asyncio.Lock()


async def build_enriched_metadata(
    raw_name: str,
    caption: str = "",
    mime_type: str = "",
    existing_year: str = "",
    existing_language: str = "",
    existing_quality: str = "",
) -> dict[str, Any]:
    """Parse file metadata and auto-fetch full TMDB details using Config.TMDB_API_KEY."""
    parsed = parse_media_metadata(raw_name, caption)
    cleaned_title = clean_title_text(raw_name) or parsed["title"]
    year = existing_year or parsed["year"]
    language = existing_language or parsed["language"]
    quality = existing_quality or parsed["quality"]
    file_format = detect_file_format(raw_name, mime_type)

    tmdb = await fetch_tmdb_details(
        cleaned_title,
        year,
        language,
        raw_hint=f"{raw_name} {caption}".strip(),
    )
    now_ms = int(time.time() * 1000)

    return {
        "title": tmdb["title"] if tmdb.get("matched") else (cleaned_title or parsed["title"]),
        "year": tmdb["year"] if tmdb.get("matched") else year,
        "language": language,
        "originalLanguage": tmdb.get("originalLanguage") or language,
        "quality": quality,
        "category": tmdb["category"],
        "genres": tmdb.get("genres") or tmdb["category"],
        "country": tmdb.get("country") or "",
        "cast": tmdb.get("cast") or "",
        "director": tmdb.get("director") or "",
        "writer": tmdb.get("writer") or "",
        "runtime": tmdb.get("runtime") or "",
        "runtimeMinutes": tmdb.get("runtimeMinutes") or 0,
        "format": file_format,
        "tmdbId": tmdb.get("tmdbId") or 0,
        "imdbId": tmdb.get("imdbId") or "",
        "rating": tmdb["rating"],
        "imdbRating": tmdb.get("imdbRating", tmdb["rating"]),
        "poster": tmdb["poster"],
        "backdrop": tmdb["backdrop"],
        "overview": tmdb["overview"],
        "matched": bool(tmdb.get("matched")),
        "tmdbSynced": bool(Config.TMDB_API_KEY and tmdb.get("matched")),
        "tmdbSyncedAt": now_ms,
    }


def needs_tmdb_sync(item: dict[str, Any]) -> bool:
    """Return True if a Firebase /movies record is missing TMDB-enriched fields."""
    if not Config.TMDB_API_KEY:
        return False

    if item.get("tmdbSynced") or item.get("tmdbSyncedAttempted"):
        return False

    has_cast = bool(str(item.get("cast") or "").strip())
    has_runtime = bool(str(item.get("runtime") or "").strip())
    has_imdb = bool(item.get("imdbRating") or item.get("imdbId"))
    has_lang = bool(str(item.get("language") or "").strip())
    has_quality = bool(str(item.get("quality") or "").strip())
    has_poster = bool(str(item.get("poster") or "").strip())

    return not (has_cast and has_runtime and has_imdb and has_lang and has_quality and has_poster)


async def sync_movie_entry(
    fb: FirebaseClient,
    movie_key: str,
    item: dict[str, Any],
    force: bool = False,
    semaphore: Optional[asyncio.Semaphore] = None,
    forced_category: str = "",
) -> bool:
    """Enrich a single Firebase /movies/{key} entry with TMDB metadata and patch RTDB."""
    raw_name = str(item.get("file_name") or item.get("fileName") or item.get("title") or item.get("name") or "").strip()
    if not raw_name:
        return False

    if not force and not needs_tmdb_sync(item):
        return False

    async def _run() -> bool:
        caption = str(item.get("caption") or "").strip()
        meta = await build_enriched_metadata(
            raw_name=raw_name,
            caption=caption,
            existing_year=str(item.get("year") or "").strip(),
            existing_language=str(item.get("language") or "").strip(),
            existing_quality=str(item.get("quality") or "").strip(),
        )

        msg_id = item.get("messageId") or item.get("message_id")
        ch_id = item.get("channelId") or item.get("channel_id")
        base = Config.BASE_URL.rstrip("/") if Config.BASE_URL else ""
        poster_url = meta["poster"] or str(item.get("poster") or "").strip()
        backdrop_url = meta["backdrop"] or str(item.get("backdrop") or "").strip()
        if not poster_url and msg_id:
            ch_suffix = f"?ch={ch_id}" if ch_id else ""
            thumb_path = f"{base}/thumb/{msg_id}{ch_suffix}" if base else f"/thumb/{msg_id}{ch_suffix}"
            poster_url = thumb_path
            backdrop_url = thumb_path

        existing_cat = str(item.get("category") or "").strip()
        is_18_hint = is_adult_18_hint(f"{raw_name} {caption} {item.get('genres') or ''}")
        preserve_cat = bool(item.get("manualCategory") and existing_cat)
        if forced_category:
            resolved_cat = forced_category
        elif preserve_cat:
            resolved_cat = "18+" if existing_cat.lower() in ("18", "18+", "adult", "adult++") else existing_cat
        elif is_18_hint or existing_cat.lower() in ("18", "18+", "adult", "adult++"):
            resolved_cat = "18+"
        else:
            resolved_cat = meta["category"] or "Bollywood"

        patch_payload: dict[str, Any] = {
            "title": meta["title"] if meta["matched"] else (clean_title_text(raw_name) or meta["title"]),
            "year": meta["year"] if meta["matched"] else (item.get("year") or meta["year"]),
            "language": item.get("language") or meta["language"],
            "originalLanguage": meta["originalLanguage"] or item.get("originalLanguage") or meta["language"],
            "quality": item.get("quality") or meta["quality"],
            "category": resolved_cat,
            "manualCategory": bool(preserve_cat or forced_category or resolved_cat == "18+"),
            "genres": meta["genres"] or item.get("genres") or resolved_cat,
            "country": meta["country"] or item.get("country") or "",
            "cast": meta["cast"] or item.get("cast") or "",
            "director": meta["director"] or item.get("director") or "",
            "writer": meta["writer"] or item.get("writer") or "",
            "runtime": meta["runtime"] or item.get("runtime") or "",
            "runtimeMinutes": meta["runtimeMinutes"] or item.get("runtimeMinutes") or 0,
            "format": item.get("format") or meta["format"],
            "tmdbId": meta["tmdbId"] or item.get("tmdbId") or 0,
            "imdbId": meta["imdbId"] or item.get("imdbId") or "",
            "rating": meta["rating"] if meta["matched"] else item.get("rating", 7.8),
            "imdbRating": meta["imdbRating"] if meta["matched"] else item.get("imdbRating", item.get("rating", 7.8)),
            "tmdbSynced": bool(meta["matched"]),
            "tmdbSyncedAttempted": True,
            "tmdbSyncedAt": meta["tmdbSyncedAt"],
        }
        if poster_url:
            patch_payload["poster"] = poster_url
            patch_payload["backdrop"] = backdrop_url or poster_url
        if meta["matched"] and meta["overview"]:
            patch_payload["overview"] = meta["overview"]

        if patch_payload.get("category"):
            await fb.ensure_category(str(patch_payload["category"]))

        return await fb.patch(f"movies/{movie_key}", patch_payload)

    if semaphore is not None:
        async with semaphore:
            return await _run()
    return await _run()


async def sync_firebase_catalog(
    fb: FirebaseClient,
    force: bool = False,
    max_items: int = 80,
    tail_only: bool = False,
) -> dict[str, int]:
    """Scan Firebase /movies and auto-fetch missing TMDB metadata for indexed records."""
    if _SYNC_LOCK.locked():
        return {"scanned": 0, "enriched": 0, "skipped": 0}

    async with _SYNC_LOCK:
        try:
            await fb.delete("categories/18")
            await fb.delete("categories/18_")
        except Exception:
            pass
        if tail_only and not force:
            movies_data = await fb.get_catalog_page(tail=max(25, max_items))
        else:
            movies_data = await fb.get_all_movies()
        if not isinstance(movies_data, dict):
            return {"scanned": 0, "enriched": 0, "skipped": 0}

        items = [(k, v) for k, v in movies_data.items() if isinstance(v, dict)]
        # Sort newest first so newly indexed files are enriched immediately
        items.sort(key=lambda pair: int(pair[1].get("createdAt") or 0), reverse=True)

        targets = [
            (k, v)
            for k, v in items
            if force or needs_tmdb_sync(v)
        ][:max_items]

        if not targets:
            return {"scanned": len(items), "enriched": 0, "skipped": len(items)}

        forced_cat = ""
        try:
            settings = await fb.get_settings()
            if isinstance(settings, dict):
                if settings.get("adultMode") is True:
                    forced_cat = "18+"
                elif str(settings.get("defaultCategory") or "").strip():
                    raw_def = str(settings.get("defaultCategory") or "").strip()
                    forced_cat = "18+" if raw_def.lower() in ("18", "18+", "adult", "adult++") else raw_def
        except Exception:
            pass

        sem = asyncio.Semaphore(4)
        results = await asyncio.gather(
            *(
                sync_movie_entry(fb, key, rec, force=force, semaphore=sem, forced_category=forced_cat)
                for key, rec in targets
            ),
            return_exceptions=True,
        )
        enriched = sum(1 for res in results if res is True)
        print(f"[CatalogSync] Scanned={len(items)}, Targets={len(targets)}, Enriched={enriched}")
        return {"scanned": len(items), "enriched": enriched, "skipped": len(items) - len(targets)}


async def catalog_sync_loop(fb: FirebaseClient, stop_event: asyncio.Event, interval_sec: int = 600) -> None:
    """Background Firebase catalog sync worker that checks only recent entries without burning bandwidth."""
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=20)
        return
    except asyncio.TimeoutError:
        pass

    while not stop_event.is_set():
        if Config.TMDB_API_KEY:
            try:
                await sync_firebase_catalog(fb, force=False, max_items=25, tail_only=True)
            except Exception as exc:
                print(f"[CatalogSyncLoopError] {exc}")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_sec)
            break
        except asyncio.TimeoutError:
            pass
