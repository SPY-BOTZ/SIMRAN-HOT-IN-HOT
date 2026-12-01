/**
 * Firebase Realtime Database normalization helpers.
 * Merges multi-quality uploads of the same title into unified MovieItem cards,
 * while preserving each quality's exact Firebase key, messageId, and fileId for Telegram Downloads.
 */

import { MovieItem, QualityKey, SongTrack } from '../types/movie';

export const DEFAULT_FIREBASE_DB_URL = 'https://spy-movie-botz-default-rtdb.firebaseio.com';

export const FALLBACK_POSTERS = [
  '/src/assets/images/poster_crimson_shadow_1795715196214.jpg',
  '/src/assets/images/poster_orbital_horizon_1795715197883.jpg',
  '/src/assets/images/poster_midnight_monsoon_1795715197749.jpg',
];

export const FALLBACK_HERO_BACKDROP = '/src/assets/images/cinema_hero_backdrop_1795715197044.jpg';

const QUALITY_ORDER: QualityKey[] = ['480p', '720p', '1080p', '4K', 'HD'];

export function pickFallbackPoster(seed: string): string {
  let hash = 0;
  for (let i = 0; i < seed.length; i++) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return FALLBACK_POSTERS[hash % FALLBACK_POSTERS.length];
}

export function normalizeQuality(raw?: unknown): QualityKey {
  const s = String(raw || '').toLowerCase();
  if (s.includes('2160') || s.includes('4k') || s.includes('uhd')) return '4K';
  if (s.includes('1080')) return '1080p';
  if (s.includes('720') || s.includes('780')) return '720p';
  if (s.includes('480')) return '480p';
  return 'HD';
}

export function cleanMovieTitle(rawTitle: string): string {
  return rawTitle
    .replace(/https?:\/\/\S+/gi, ' ')
    .replace(/@[A-Za-z0-9_]+/g, ' ')
    .replace(/(?:©|\(c\))\s*[A-Za-z0-9_.*™-]+/gi, ' ')
    .replace(/\.[a-zA-Z0-9]{2,4}$/i, '')
    .replace(/\[[^\]]*\]|\([^)]*\)|\{[^}]*\}/g, ' ')
    .replace(/\b(480p|720p|780p|1080p|2160p|4k|uhd|web-dl|webdl|webrip|hdrip|bluray|hevc|x264|x265|10bit|ds4|dd5\.?1|ddp5\.?1|esub|mp4|mkv|avi|dual audio|hindi|english|bangla|tamil|telugu|multi|rk2xbotz|tm)\b/gi, ' ')
    .replace(/[._|~™©®💎🎬🔥✨🎥📽️🍿]+/g, ' ')
    .replace(/[^\p{L}\p{N}\s'-]/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function appendChannelParam(url: string, channelId?: number | string): string {
  const ch = channelId !== undefined && channelId !== null ? String(channelId).trim() : '';
  if (!ch || ch === '0' || !url || /[?&]ch=/.test(url)) return url;
  return `${url}${url.includes('?') ? '&' : '?'}ch=${encodeURIComponent(ch)}`;
}

function buildStreamUrl(
  raw: Record<string, unknown>,
  messageId?: number | string,
  channelId?: number | string
): string {
  const direct = String(raw.stream_url || raw.streamUrl || raw.watch_url || raw.watchUrl || raw.url || '').trim();
  if (direct && (direct.startsWith('http://') || direct.startsWith('https://') || direct.startsWith('/'))) {
    return appendChannelParam(direct, channelId);
  }
  if (messageId !== undefined && messageId !== null && String(messageId).trim() !== '') {
    return appendChannelParam(`/stream/${String(messageId).trim()}`, channelId);
  }
  return '';
}

function buildDownloadUrl(
  raw: Record<string, unknown>,
  messageId?: number | string,
  fileName?: string,
  channelId?: number | string
): string {
  const direct = String(raw.download_url || raw.downloadUrl || raw.dl_url || '').trim();
  if (direct && (direct.startsWith('http://') || direct.startsWith('https://') || direct.startsWith('/'))) {
    return appendChannelParam(direct, channelId);
  }
  if (messageId !== undefined && messageId !== null && String(messageId).trim() !== '') {
    const sig = String(raw.sig || raw.signature || 'direct').trim();
    const safeName = encodeURIComponent(fileName || `hot_video_${messageId}.mp4`);
    return appendChannelParam(`/dl/${sig}/${String(messageId).trim()}/${safeName}`, channelId);
  }
  return buildStreamUrl(raw, messageId, channelId);
}

function normalizeImageUrl(rawUrl: unknown): string {
  const str = String(rawUrl || '').trim();
  if (!str) return '';
  if (str.startsWith('http://') || str.startsWith('https://') || str.startsWith('/')) {
    return str;
  }
  if (str.startsWith('image.tmdb.org')) {
    return `https://${str}`;
  }
  if (/^\/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$/i.test(str)) {
    return `https://image.tmdb.org/t/p/w500${str}`;
  }
  return '';
}

function extractMessageIdFromUrl(val: unknown): string | undefined {
  const str = String(val || '').trim();
  if (!str) return undefined;
  if (/^\d+$/.test(str)) return str;
  const match = str.match(/\/(?:watch|stream|dl\/[^/]+)\/(\d+)/);
  return match ? match[1] : undefined;
}

const ADULT_18_RE =
  /(?:18\+|18\s*plus|adult\+\+|\badult\b|\bullu\b|\batrangii?\b|\balt\s*balaji\b|\bkooku\b|\bprime\s*play\b|\bnuefliks\b|\bvoovi\b|\bhot\s*shots\b|\bbesharams\b|\bmood\s*x\b|\brabbit\b|\bflick\s*zone\b|\buncut\b|\berotic\b|\bsoftcore\b|\br18\b|\bxxx\b|\bxx\b|\bporn\b|\bnsfw\b|\bnude\b|\bsex\b|\bsexy\b|\bbhabhi\b|\baunty\b|\bsteamy\b|\bseduction\b|\bintimate\b|\blingerie\b|\bbikini\b|\bonlyfans\b|\bmms\b|\bchudai\b|\bsuhagraat\b|\bstepmom\b|\bstepsis\b|\bmilf\b|\bhentai\b|\becchi\b|\bhot\s*video\b|\bhot\s*scene\b|\bkissing\b|\bfifty\s+shades\b|\bhunterr\b)/i;

function isAdult18Hint(...parts: Array<unknown>): boolean {
  return ADULT_18_RE.test(parts.map((p) => String(p || '')).join(' '));
}

function inferMovieCategory(
  rawCat: string,
  genres: string,
  language: string,
  originalLanguage: string,
  rawTitle: string,
  caption: string,
  isManualCategory: boolean
): string {
  const catLow = rawCat.toLowerCase();
  const normalizedCat =
    catLow === '18+' || catLow === '18' || catLow === 'adult' || catLow === 'adult++'
      ? '18+'
      : rawCat;
  if (isManualCategory && normalizedCat) {
    return normalizedCat;
  }
  if (isAdult18Hint(rawTitle, genres, caption)) {
    return '18+';
  }
  if (normalizedCat === '18+') {
    return '18+';
  }
  if (catLow && catLow !== 'movies') {
    return rawCat;
  }
  const hay = `${genres} ${rawTitle}`.toLowerCase();
  const langLow = `${language} ${originalLanguage}`.toLowerCase();
  if (/\banimation\b|\banime\b/.test(hay) || langLow.includes('japanese')) return 'Anime';
  if (/\b(?:tv|series|season\s*\d+|s\d{1,2}\s*e\d{1,3})\b/.test(hay)) return 'Web Series';
  if (langLow.includes('bangla') || langLow.includes('bengali')) return 'Bangla';
  if (/\b(tamil|telugu|malayalam|kannada|south)\b/.test(`${langLow} ${hay}`)) return 'South';
  const origLow = originalLanguage.toLowerCase();
  if (origLow === 'english' || origLow === 'en') return 'Hollywood';
  if (langLow.includes('hindi')) return 'Bollywood';
  if (langLow.includes('english')) return 'Hollywood';
  return 'Movies';
}

export function normalizeAndMergeMovies(rawMovies: unknown): MovieItem[] {
  if (!rawMovies || typeof rawMovies !== 'object') return [];

  const entries: Array<[string, Record<string, unknown>]> = Array.isArray(rawMovies)
    ? rawMovies
        .map((val, idx): [string, Record<string, unknown>] | null =>
          val && typeof val === 'object' ? [String(idx), val as Record<string, unknown>] : null
        )
        .filter((x): x is [string, Record<string, unknown>] => x !== null)
    : Object.entries(rawMovies as Record<string, unknown>).filter(
        (entry): entry is [string, Record<string, unknown>] =>
          Boolean(entry[1]) && typeof entry[1] === 'object'
      );

  const grouped = new Map<string, MovieItem>();

  for (const [id, item] of entries) {
    const rawTitle = String(item.title || item.name || item.movie_name || item.file_name || '').trim();
    if (!rawTitle) continue;

    const cleanTitle = cleanMovieTitle(rawTitle) || rawTitle;
    const yearMatch = rawTitle.match(/\b((?:19|20)\d{2})\b/);
    const year = String(item.year || item.release_year || (yearMatch ? yearMatch[1] : '') || '2025').trim();
    const mergeKey = `${cleanTitle.toLowerCase()}::${year}`;

    const language = String(item.language || item.lang || item.audio || 'Hindi').trim();
    const originalLanguage = String(item.originalLanguage || item.original_language || language).trim();
    const rawCat = String(item.category || item.genre || item.section || '').trim();
    const rawGenres = String(item.genres || '').trim();
    const rawCaption = String(item.caption || '').trim();
    const isManualCategory = Boolean(item.manualCategory);
    const category = inferMovieCategory(
      rawCat,
      rawGenres,
      language,
      originalLanguage,
      rawTitle,
      rawCaption,
      isManualCategory
    );
    const genres = rawGenres || category;
    const country = String(item.country || '').trim();
    const director = String(item.director || '').trim();
    const writer = String(item.writer || '').trim();
    const cast = String(item.cast || item.actors || item.starring || '').trim();
    const runtime = String(item.runtime || '').trim();
    const imdbId = String(item.imdbId || item.imdb_id || '').trim();
    const tmdbId = Number(item.tmdbId || item.tmdb_id || 0) || undefined;
    const rawFn = String(item.file_name || item.fileName || '').trim();
    const extMatch = rawFn.match(/\.([a-zA-Z0-9]{2,5})$/);
    const format = String(item.format || (extMatch ? extMatch[1].toUpperCase() : 'MP4')).trim();
    const ratingNum = Number(item.imdbRating || item.imdb_rating || item.rating || item.tmdb_rating || item.vote_average || 0);
    const rating = Number.isFinite(ratingNum) && ratingNum > 0 ? Math.min(10, Math.round(ratingNum * 10) / 10) : 7.8;

    const poster = normalizeImageUrl(item.poster || item.poster_url || item.posterPath || item.image);
    const backdrop = normalizeImageUrl(item.backdrop || item.backdrop_url || item.backdropPath) || poster;
    const overview = String(item.overview || item.description || item.plot || '').trim();
    const caption = String(item.caption || '').trim();
    const rawCreatedAt = Number(item.createdAt || item.created_at || item.timestamp || 0) || 0;
    const createdAt = rawCreatedAt > 0 && rawCreatedAt < 10_000_000_000 ? rawCreatedAt * 1000 : rawCreatedAt;

    let existing = grouped.get(mergeKey);
    if (!existing) {
      existing = {
        id,
        slug: mergeKey,
        title: cleanTitle,
        year,
        language,
        originalLanguage,
        category,
        genres,
        country: country || undefined,
        cast: cast || undefined,
        director: director || undefined,
        writer: writer || undefined,
        runtime: runtime || undefined,
        format,
        rating,
        imdbRating: rating,
        imdbId: imdbId || undefined,
        tmdbId,
        poster: poster || pickFallbackPoster(cleanTitle),
        backdrop: backdrop || poster || FALLBACK_HERO_BACKDROP,
        overview: overview || `Stream or download ${cleanTitle} (${year}) in multiple HD qualities directly via HOT IN HOT VIDEO.`,
        caption: caption || undefined,
        createdAt,
        variants: {},
        availableQualities: [],
      };
      grouped.set(mergeKey, existing);
    } else {
      if (poster && existing.poster.startsWith('/src/assets/images/')) {
        existing.poster = poster;
      }
      if (backdrop && existing.backdrop.startsWith('/src/assets/images/')) {
        existing.backdrop = backdrop;
      }
      if (overview && existing.overview.startsWith('Stream or download ')) {
        existing.overview = overview;
      }
      if (genres && (!existing.genres || existing.genres === existing.category)) {
        existing.genres = genres;
      }
      if (country && !existing.country) existing.country = country;
      if (cast && !existing.cast) existing.cast = cast;
      if (director && !existing.director) existing.director = director;
      if (writer && !existing.writer) existing.writer = writer;
      if (runtime && !existing.runtime) existing.runtime = runtime;
      if (imdbId && !existing.imdbId) existing.imdbId = imdbId;
      if (tmdbId && !existing.tmdbId) existing.tmdbId = tmdbId;
      if (caption && !existing.caption) {
        existing.caption = caption;
      }
      if (createdAt > existing.createdAt) {
        existing.createdAt = createdAt;
      }
      if (rating > existing.rating) {
        existing.rating = rating;
        existing.imdbRating = rating;
      }
    }

    // 1) Parse nested `qualities.{quality}` map
    const rootChannelId = (item.channelId || item.channel_id) as number | string | undefined;
    const nestedQualities = item.qualities || item.links || item.files;
    if (nestedQualities && typeof nestedQualities === 'object' && !Array.isArray(nestedQualities)) {
      for (const [qKey, qVal] of Object.entries(nestedQualities as Record<string, unknown>)) {
        if (!qVal || typeof qVal !== 'object') continue;
        const qRecord = qVal as Record<string, unknown>;
        const quality = normalizeQuality(qKey || qRecord.quality);
        const chId = (qRecord.channelId || qRecord.channel_id || rootChannelId) as number | string | undefined;
        const msgId = (qRecord.messageId || qRecord.message_id || item.messageId || item.message_id) as
          | number
          | string
          | undefined;
        const fileId = qRecord.fileId || qRecord.file_id ? String(qRecord.fileId || qRecord.file_id) : undefined;
        const fileName = String(qRecord.fileName || qRecord.file_name || `${cleanTitle}.${quality}.mp4`);
        const streamUrl = buildStreamUrl(qRecord, msgId, chId);
        const downloadUrl = buildDownloadUrl(qRecord, msgId, fileName, chId);
        if (streamUrl || downloadUrl || msgId !== undefined || fileId) {
          existing.variants[quality] = {
            id: `${id}_${quality}`,
            firebaseKey: id,
            quality,
            messageId: msgId,
            fileId,
            fileName,
            fileSize: String(qRecord.fileSize || qRecord.file_size || qRecord.size || ''),
            streamUrl,
            downloadUrl,
            createdAt: Number(qRecord.createdAt || createdAt),
          };
        }
      }
    }

    // 2) Parse flat legacy fields (watch480 / watch780 / watch720 / watch1080 / watchHd)
    const legacyFieldMap: Array<[QualityKey, unknown]> = [
      ['480p', item.watch480],
      ['720p', item.watch780 || item.watch720],
      ['1080p', item.watch1080],
      ['HD', item.watchHd],
      ['4K', item.watch4k],
    ];
    for (const [qKey, rawVal] of legacyFieldMap) {
      if (!rawVal || existing.variants[qKey]) continue;
      const valStr = String(rawVal).trim();
      if (!valStr) continue;
      const msgId = extractMessageIdFromUrl(valStr);
      const isUrl = valStr.startsWith('http://') || valStr.startsWith('https://') || valStr.startsWith('/');
      existing.variants[qKey] = {
        id: `${id}_${qKey}`,
        firebaseKey: id,
        quality: qKey,
        messageId: msgId,
        fileName: `${cleanTitle}.${qKey}.mp4`,
        streamUrl: appendChannelParam(isUrl ? valStr : msgId ? `/stream/${msgId}` : '', rootChannelId),
        downloadUrl: appendChannelParam(
          msgId ? `/dl/direct/${msgId}/${encodeURIComponent(`${cleanTitle}.${qKey}.mp4`)}` : isUrl ? valStr : '',
          rootChannelId
        ),
        createdAt,
      };
    }

    // 3) Parse top-level quality / message_id / file_id
    const topQuality = normalizeQuality(item.quality || rawTitle);
    const msgId = (item.messageId || item.message_id || item.msg_id) as number | string | undefined;
    const fileId = item.fileId || item.file_id ? String(item.fileId || item.file_id) : undefined;
    const fileName = String(item.fileName || item.file_name || `${cleanTitle}.${topQuality}.mp4`);
    const topStream = buildStreamUrl(item, msgId, rootChannelId);
    const topDownload = buildDownloadUrl(item, msgId, fileName, rootChannelId);

    if ((topStream || topDownload || msgId !== undefined || fileId) && !existing.variants[topQuality]) {
      existing.variants[topQuality] = {
        id,
        firebaseKey: id,
        quality: topQuality,
        messageId: msgId,
        fileId,
        fileName,
        fileSize: String(item.fileSize || item.file_size || item.size || ''),
        streamUrl: topStream,
        downloadUrl: topDownload,
        createdAt,
      };
    }

    existing.availableQualities = QUALITY_ORDER.filter((q) => Boolean(existing!.variants[q]));
  }

  return Array.from(grouped.values()).sort((a, b) => b.createdAt - a.createdAt);
}

export function normalizeCategories(rawCategories: unknown, movies: MovieItem[]): string[] {
  const set = new Set<string>(['All', '18+']);
  const normalizeName = (rawName: string): string => {
    const trimmed = rawName.trim();
    if (!trimmed) return '';
    const low = trimmed.toLowerCase();
    if (low === '18' || low === '18+' || low === 'adult' || low === 'adult++') {
      return '18+';
    }
    return trimmed;
  };
  for (const movie of movies) {
    const normalized = movie.category ? normalizeName(movie.category) : '';
    if (normalized) {
      set.add(normalized);
    }
  }
  if (movies.length === 0 && rawCategories && typeof rawCategories === 'object') {
    const vals = Array.isArray(rawCategories) ? rawCategories : Object.values(rawCategories as Record<string, unknown>);
    for (const val of vals) {
      const name =
        typeof val === 'string'
          ? normalizeName(val)
          : val && typeof val === 'object'
          ? normalizeName(String((val as Record<string, unknown>).name || (val as Record<string, unknown>).title || ''))
          : '';
      if (name) set.add(name);
    }
  }
  return Array.from(set);
}

export function normalizeSongs(rawSongs: unknown): SongTrack[] {
  if (!rawSongs || typeof rawSongs !== 'object') return [];
  const entries = Array.isArray(rawSongs)
    ? rawSongs.map((v, i): [string, unknown] => [String(i), v])
    : Object.entries(rawSongs as Record<string, unknown>);

  const tracks: SongTrack[] = [];
  for (const [id, val] of entries) {
    if (!val || typeof val !== 'object') continue;
    const rec = val as Record<string, unknown>;
    const url = String(rec.url || rec.streamUrl || rec.src || '').trim();
    const title = String(rec.title || rec.name || 'Soundtrack').trim();
    if (!url || (!url.startsWith('http://') && !url.startsWith('https://') && !url.startsWith('/'))) continue;
    tracks.push({
      id,
      title,
      artist: String(rec.artist || 'HOT IN HOT VIDEO').trim(),
      url,
    });
  }
  return tracks;
}
