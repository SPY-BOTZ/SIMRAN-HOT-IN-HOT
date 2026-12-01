import re
from typing import Any, Optional
import aiohttp

from .config import Config

LANG_PATTERNS = [
    ("Multi", r"\b(multi|dual[\s._-]?audio)\b"),
    ("Hindi", r"\b(hindi|hin)\b"),
    ("English", r"\b(english|eng)\b"),
    ("Bangla", r"\b(bangla|bengali|ben)\b"),
    ("Tamil", r"\b(tamil|tam)\b"),
    ("Telugu", r"\b(telugu|tel)\b"),
    ("Malayalam", r"\b(malayalam|mal)\b"),
    ("Kannada", r"\b(kannada|kan)\b"),
    ("Marathi", r"\b(marathi|mar)\b"),
    ("Punjabi", r"\b(punjabi|pun)\b"),
    ("Korean", r"\b(korean|kor)\b"),
    ("Japanese", r"\b(japanese|jap|jpn)\b"),
]

QUALITY_PATTERNS = [
    ("4K", r"\b(2160p|4k|uhd)\b"),
    ("1080p", r"\b(1080p|fhd)\b"),
    ("720p", r"\b(720p|780p|hd)\b"),
    ("480p", r"\b(480p|sd)\b"),
]

ISO_LANG_NAMES = {
    "hi": "Hindi",
    "en": "English",
    "ta": "Tamil",
    "te": "Telugu",
    "ml": "Malayalam",
    "kn": "Kannada",
    "bn": "Bengali",
    "mr": "Marathi",
    "pa": "Punjabi",
    "ja": "Japanese",
    "ko": "Korean",
    "es": "Spanish",
    "fr": "French",
    "zh": "Chinese",
}

NOISE_WORDS_RE = re.compile(
    r"\b("
    r"480p|720p|780p|1080p|2160p|4k|uhd|fhd|hd|sd|"
    r"mp4|mkv|avi|mov|webm|flv|m4v|"
    r"web[\s._-]?dl|webdl|web[\s._-]?rip|webrip|hd[\s._-]?rip|hdrip|"
    r"blu[\s._-]?ray|bluray|bdrip|brrip|camrip|hdcam|hdtc|hdts|predvd|dvdrip|telesync|"
    r"hevc|h\.?264|h\.?265|x264|x265|avc|10bit|8bit|"
    r"ds4|dd5\.?1|ddp5\.?1|ddp|dts|aac|ac3|eac3|opus|flac|6ch|2ch|"
    r"amzn|netflix|nf|hotstar|dsnp|jiocinema|sonyliv|zee5|mxplayer|paramount|"
    r"esub|esubs|msub|hc|hq|uncut|extended|remastered|repack|proper|line|"
    r"dual|multi|audio|hindi|hin|english|eng|bangla|bengali|ben|tamil|tam|telugu|tel|"
    r"malayalam|kannada|marathi|punjabi|korean|japanese|dubbed|sub|subs|full\s+movie|"
    r"rk2xbotz|spymoviebotz|moviesdrive|botz|tm"
    r")\b",
    re.IGNORECASE,
)

ADULT_18_RE = re.compile(
    r"(?:18\+|18\s*plus|adult\+\+|\badult\b|\bullu\b|\batrangii?\b|\balt\s*balaji\b|\bkooku\b|"
    r"\bprime\s*play\b|\bnuefliks\b|\bvoovi\b|\bhot\s*shots\b|\bbesharams\b|\bmood\s*x\b|"
    r"\brabbit\b|\bflick\s*zone\b|\buncut\b|\berotic\b|\bsoftcore\b|\br18\b|\bxxx\b|\bxx\b|"
    r"\bporn\b|\bnsfw\b|\bnude\b|\bsex\b|\bsexy\b|\bbhabhi\b|\baunty\b|\bsteamy\b|"
    r"\bseduction\b|\bintimate\b|\blingerie\b|\bbikini\b|\bonlyfans\b|\bmms\b|\bchudai\b|"
    r"\bsuhagraat\b|\bstepmom\b|\bstepsis\b|\bmilf\b|\bhentai\b|\becchi\b|\bhot\s*video\b|"
    r"\bhot\s*scene\b|\bkissing\b|\bfifty\s+shades\b|\bhunterr\b)",
    re.IGNORECASE,
)


def detect_file_format(file_name: str, mime_type: str = "") -> str:
    ext_match = re.search(r"\.([a-zA-Z0-9]{2,5})$", str(file_name or "").strip())
    if ext_match:
        return ext_match.group(1).upper()
    if "matroska" in mime_type.lower():
        return "MKV"
    if "webm" in mime_type.lower():
        return "WEBM"
    return "MP4"


def format_runtime(minutes_val: Any) -> str:
    try:
        mins = int(minutes_val)
    except (TypeError, ValueError):
        return ""
    if mins <= 0:
        return ""
    hours, rem = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {rem}m" if rem else f"{hours}h"
    return f"{rem} min"


def clean_title_text(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"@[A-Za-z0-9_]+", " ", text)
    text = re.sub(r"#[A-Za-z0-9_]+", " ", text)
    text = re.sub(r"(?:©|\(c\)|by)\s*[A-Za-z0-9_.*™-]+", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\.[a-zA-Z0-9]{2,4}$", "", text)
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", " ", text)
    text = re.sub(r"\b\d+(?:\.\d+)?\s*(?:gb|mb|kb)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bS\d{1,2}\s*E\d{1,3}\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bSeason\s*\d+(?:\s*[-–]\s*\d+)?\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
    text = re.sub(r"[._|/\\~*+™©®💎🎬🔥✨🎥📽️🍿]+", " ", text)
    text = re.sub(r"[^\w\s'-]", " ", text, flags=re.UNICODE)
    text = NOISE_WORDS_RE.sub(" ", text)
    text = re.sub(r"\s*-\s*", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_media_metadata(raw_name: str, caption: str = "") -> dict[str, str]:
    combined = f"{raw_name} {caption}".strip()

    year_match = re.search(r"\b((?:19|20)\d{2})\b", combined)
    year = year_match.group(1) if year_match else ""

    found_langs: list[str] = []
    for lang_label, pattern in LANG_PATTERNS:
        if re.search(pattern, combined, re.IGNORECASE):
            if lang_label == "Multi":
                found_langs = ["Multi"]
                break
            if lang_label not in found_langs:
                found_langs.append(lang_label)

    if len(found_langs) >= 2:
        language = " + ".join(found_langs[:2])
    elif len(found_langs) == 1:
        language = found_langs[0]
    else:
        language = "Hindi"

    quality = "720p"
    for q_label, pattern in QUALITY_PATTERNS:
        if re.search(pattern, combined, re.IGNORECASE):
            quality = q_label
            break

    clean = clean_title_text(raw_name)

    if caption:
        for line in caption.splitlines():
            candidate_line = line.strip()
            if not candidate_line or candidate_line.startswith(("http", "#", "/")):
                continue
            cleaned_caption = clean_title_text(candidate_line)
            if 2 <= len(cleaned_caption) <= 80:
                if not clean or len(cleaned_caption) <= len(clean) + 18:
                    clean = cleaned_caption
                break

    return {
        "title": clean or "Untitled Release",
        "year": year or "2025",
        "language": language,
        "quality": quality,
    }


def is_adult_18_hint(raw_text: str) -> bool:
    return bool(ADULT_18_RE.search(str(raw_text or "")))


def _infer_category(tmdb_item: Optional[dict[str, Any]], language: str, raw_hint: str = "") -> str:
    if is_adult_18_hint(raw_hint) or (tmdb_item and bool(tmdb_item.get("adult"))):
        return "18+"
    if tmdb_item:
        media_type = tmdb_item.get("media_type", "")
        orig_lang = str(tmdb_item.get("original_language", "")).lower()
        genre_ids = set(tmdb_item.get("genre_ids") or [])
        if not genre_ids and isinstance(tmdb_item.get("genres"), list):
            genre_ids = {int(g.get("id")) for g in tmdb_item["genres"] if isinstance(g, dict) and g.get("id")}
        if 16 in genre_ids:
            return "Anime"
        if media_type == "tv" or tmdb_item.get("first_air_date"):
            return "Web Series"
        if orig_lang == "hi":
            return "Bollywood"
        if orig_lang in ("ta", "te", "ml", "kn"):
            return "South"
        if orig_lang == "bn":
            return "Bangla"
        if orig_lang == "en":
            return "Hollywood"

    lang_low = language.lower()
    if "bangla" in lang_low:
        return "Bangla"
    if "tamil" in lang_low or "telugu" in lang_low or "malayalam" in lang_low or "kannada" in lang_low:
        return "South"
    if "english" in lang_low:
        return "Hollywood"
    return "Bollywood"


async def _search_tmdb_query(
    session: aiohttp.ClientSession,
    query: str,
    include_adult: bool = False,
) -> list[dict[str, Any]]:
    if not query or len(query) < 2:
        return []
    params = {
        "api_key": Config.TMDB_API_KEY,
        "query": query,
        "include_adult": "true" if include_adult else "false",
    }
    try:
        async with session.get("https://api.themoviedb.org/3/search/multi", params=params) as resp:
            if resp.status != 200:
                print(f"[TMDB] Search HTTP {resp.status} for query='{query}'")
                return []
            data = await resp.json()
            results = [
                r for r in (data.get("results") or [])
                if r.get("media_type") in ("movie", "tv") and (r.get("poster_path") or r.get("backdrop_path"))
            ]
            if results:
                return results
            return [
                r for r in (data.get("results") or [])
                if r.get("media_type") in ("movie", "tv")
            ]
    except Exception as exc:
        print(f"[TMDB] Search exception for '{query}': {exc}")
        return []


async def _fetch_tmdb_full_details(
    session: aiohttp.ClientSession,
    media_type: str,
    tmdb_id: int,
) -> dict[str, Any]:
    endpoint = "tv" if media_type == "tv" else "movie"
    url = f"https://api.themoviedb.org/3/{endpoint}/{tmdb_id}"
    params = {
        "api_key": Config.TMDB_API_KEY,
        "append_to_response": "credits,external_ids",
    }
    try:
        async with session.get(url, params=params) as resp:
            if resp.status != 200:
                return {}
            return await resp.json()
    except Exception:
        return {}


def _build_candidate_queries(title: str) -> list[str]:
    cleaned = clean_title_text(title) or title.strip()
    words = [w for w in cleaned.split() if len(w) >= 2]
    candidates: list[str] = []
    if cleaned:
        candidates.append(cleaned)
    if len(words) >= 3:
        for size in (min(4, len(words) - 1), 3, 2):
            if size >= 2:
                tail = " ".join(words[-size:])
                head = " ".join(words[:size])
                if tail not in candidates:
                    candidates.append(tail)
                if head not in candidates:
                    candidates.append(head)
    return candidates[:6]


async def fetch_tmdb_details(
    title: str,
    year: str = "",
    language: str = "Hindi",
    raw_hint: str = "",
) -> dict[str, Any]:
    cleaned_title = clean_title_text(title) or title
    hint_combined = f"{raw_hint} {title}".strip()
    inferred_cat = _infer_category(None, language, hint_combined)
    fallback = {
        "title": cleaned_title,
        "year": year or "2025",
        "rating": 7.8,
        "imdbRating": 7.8,
        "imdbId": "",
        "poster": "",
        "backdrop": "",
        "overview": f"Watch and download {cleaned_title} in HD quality on HOT IN HOT VIDEO.",
        "category": inferred_cat,
        "genres": inferred_cat,
        "country": "India" if any(k in language for k in ("Hindi", "Tamil", "Telugu", "Bangla", "Malayalam", "Kannada")) else "International",
        "originalLanguage": language,
        "cast": "",
        "director": "",
        "writer": "",
        "runtime": "",
        "runtimeMinutes": 0,
        "tmdbId": 0,
        "matched": False,
    }

    if not Config.TMDB_API_KEY:
        print("[TMDB] TMDB_API_KEY is not set; using fallback metadata.")
        return fallback

    is_adult_hint = is_adult_18_hint(hint_combined)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
            results: list[dict[str, Any]] = []
            for candidate_q in _build_candidate_queries(cleaned_title):
                results = await _search_tmdb_query(session, candidate_q, include_adult=is_adult_hint)
                if results:
                    break

            if not results:
                return fallback

            best = results[0]
            if year:
                for item in results:
                    date_str = str(item.get("release_date") or item.get("first_air_date") or "")
                    if date_str.startswith(year):
                        best = item
                        break

            media_type = str(best.get("media_type") or "movie")
            tmdb_id = int(best.get("id") or 0)
            full_info = await _fetch_tmdb_full_details(session, media_type, tmdb_id) if tmdb_id else {}

            merged = {**best, **full_info}
            poster_path = merged.get("poster_path")
            backdrop_path = merged.get("backdrop_path")
            release_date = str(merged.get("release_date") or merged.get("first_air_date") or "")
            resolved_year = release_date[:4] if len(release_date) >= 4 else (year or "2025")
            poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else ""
            backdrop_url = (
                f"https://image.tmdb.org/t/p/w1280{backdrop_path}"
                if backdrop_path
                else (f"https://image.tmdb.org/t/p/w1280{poster_path}" if poster_path else "")
            )

            genres_list = [g.get("name") for g in (merged.get("genres") or []) if isinstance(g, dict) and g.get("name")]
            countries_list = [
                c.get("name")
                for c in (merged.get("production_countries") or [])
                if isinstance(c, dict) and c.get("name")
            ]
            if not countries_list and isinstance(merged.get("origin_country"), list):
                countries_list = [str(x) for x in merged["origin_country"] if x]

            credits = merged.get("credits") if isinstance(merged.get("credits"), dict) else {}
            crew = credits.get("crew") if isinstance(credits.get("crew"), list) else []
            cast_raw = credits.get("cast") if isinstance(credits.get("cast"), list) else []

            cast_names: list[str] = []
            for actor in cast_raw:
                if not isinstance(actor, dict) or not actor.get("name"):
                    continue
                name_str = str(actor["name"]).strip()
                if name_str and name_str not in cast_names:
                    cast_names.append(name_str)
                if len(cast_names) >= 6:
                    break

            directors = [
                str(c.get("name"))
                for c in crew
                if isinstance(c, dict) and c.get("job") == "Director" and c.get("name")
            ]
            if not directors and isinstance(merged.get("created_by"), list):
                directors = [str(c.get("name")) for c in merged["created_by"] if isinstance(c, dict) and c.get("name")]

            writers: list[str] = []
            for c in crew:
                if not isinstance(c, dict) or not c.get("name"):
                    continue
                if c.get("job") in ("Writer", "Screenplay", "Story") or c.get("department") == "Writing":
                    if c["name"] not in writers:
                        writers.append(str(c["name"]))

            orig_code = str(merged.get("original_language") or "").lower()
            orig_lang = ISO_LANG_NAMES.get(orig_code, language or orig_code.upper())

            runtime_val = merged.get("runtime")
            if not runtime_val and isinstance(merged.get("episode_run_time"), list) and merged["episode_run_time"]:
                runtime_val = merged["episode_run_time"][0]
            try:
                runtime_minutes = int(runtime_val) if runtime_val else 0
            except (TypeError, ValueError):
                runtime_minutes = 0
            runtime_str = format_runtime(runtime_minutes)

            ext_ids = merged.get("external_ids") if isinstance(merged.get("external_ids"), dict) else {}
            imdb_id = str(merged.get("imdb_id") or ext_ids.get("imdb_id") or "").strip()

            raw_vote = float(merged.get("vote_average") or 0)
            resolved_rating = round(raw_vote, 1) if raw_vote > 0 else 7.8

            resolved_category = _infer_category(merged, language, hint_combined)
            return {
                "title": merged.get("title") or merged.get("name") or cleaned_title,
                "year": resolved_year,
                "rating": resolved_rating,
                "imdbRating": resolved_rating,
                "imdbId": imdb_id,
                "poster": poster_url,
                "backdrop": backdrop_url,
                "overview": merged.get("overview") or fallback["overview"],
                "category": resolved_category,
                "genres": ", ".join(genres_list[:4]) or resolved_category,
                "country": ", ".join(countries_list[:2]) or fallback["country"],
                "originalLanguage": orig_lang,
                "cast": ", ".join(cast_names),
                "director": ", ".join(directors[:2]),
                "writer": ", ".join(writers[:3]),
                "runtime": runtime_str,
                "runtimeMinutes": runtime_minutes,
                "tmdbId": tmdb_id,
                "matched": bool(poster_url or tmdb_id),
            }
    except Exception as exc:
        print(f"[TMDB] Fetch details failed: {exc}")
        return fallback
