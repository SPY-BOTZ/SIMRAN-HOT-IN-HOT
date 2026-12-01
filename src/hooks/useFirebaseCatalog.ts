import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch, setApiContext } from '../lib/api';
import {
  DEFAULT_FIREBASE_DB_URL,
  normalizeAndMergeMovies,
  normalizeCategories,
  normalizeSongs,
} from '../lib/firebase';
import { MovieItem, PublicRuntimeConfig, SongTrack } from '../types/movie';

const DEFAULT_CONFIG: PublicRuntimeConfig = {
  passwordRequired: false,
  passwordUpdatedAt: 0,
  premiumEnabled: true,
  verificationEnabled: false,
  freeDelayDays: 2,
  upiId: '',
  paymentQrImageUrl: '',
  howToVerifyVideoUrl: '',
  adminWhatsappNumber: '',
  adminTelegramUsername: 'Prime_Movie_Request_bot',
  telegramChannelUrl: 'https://t.me/Prime_Movie_YT_Group',
  instagramUrl: '',
  feedbackChannelUrl: '',
  botUsername: '',
  baseUrl: '',
  firebaseDbUrl: DEFAULT_FIREBASE_DB_URL,
};

function mergeConfigFromSettings(
  base: PublicRuntimeConfig,
  settingsData: Record<string, unknown> | null | undefined,
  dbUrl: string
): PublicRuntimeConfig {
  if (!settingsData || typeof settingsData !== 'object') return base;
  const str = (v: unknown) => (typeof v === 'string' ? v.trim() : '');
  const rtdbBase = str(settingsData.baseUrl).replace(/\/+$/, '');
  const pass = str(settingsData.userPassword);
  const updatedAt = Number(settingsData.passwordUpdatedAt) || 0;
  const hasExplicitDelayUpdate = Boolean(settingsData.freeDelayUpdatedAt);
  const rawDelayVal =
    settingsData.freeDelayDays !== undefined && settingsData.freeDelayDays !== ''
      ? Math.max(0, Number(settingsData.freeDelayDays) || 0)
      : base.freeDelayDays;
  const freeDelay = !hasExplicitDelayUpdate && rawDelayVal === 4 ? 2 : rawDelayVal;

  return {
    ...base,
    passwordRequired: Boolean(pass) || base.passwordRequired,
    passwordUpdatedAt: updatedAt || base.passwordUpdatedAt,
    premiumEnabled:
      typeof settingsData.premiumEnabled === 'boolean'
        ? settingsData.premiumEnabled
        : base.premiumEnabled,
    verificationEnabled:
      typeof settingsData.verificationEnabled === 'boolean'
        ? settingsData.verificationEnabled
        : base.verificationEnabled,
    freeDelayDays: freeDelay,
    upiId: str(settingsData.upiId) || base.upiId,
    paymentQrImageUrl: str(settingsData.paymentQrUrl || settingsData.paymentQrImageUrl) || base.paymentQrImageUrl,
    howToVerifyVideoUrl: str(settingsData.howToVerifyUrl || settingsData.howToVerifyVideoUrl) || base.howToVerifyVideoUrl,
    adminWhatsappNumber: str(settingsData.adminWhatsappNumber).replace(/[^0-9]/g, '') || base.adminWhatsappNumber,
    adminTelegramUsername: str(settingsData.adminTelegramUsername).replace(/^@/, '') || base.adminTelegramUsername,
    telegramChannelUrl: str(settingsData.telegramChannelUrl) || base.telegramChannelUrl,
    instagramUrl: str(settingsData.instagramUrl) || base.instagramUrl,
    feedbackChannelUrl: str(settingsData.feedbackChannelUrl) || base.feedbackChannelUrl,
    botUsername: str(settingsData.botUsername).replace(/^@/, '') || base.botUsername,
    baseUrl: rtdbBase || base.baseUrl,
    firebaseDbUrl: dbUrl || base.firebaseDbUrl,
  };
}

export function useFirebaseCatalog() {
  const [config, setConfig] = useState<PublicRuntimeConfig>(DEFAULT_CONFIG);
  const [movies, setMovies] = useState<MovieItem[]>([]);
  const [categories, setCategories] = useState<string[]>(['All']);
  const [songs, setSongs] = useState<SongTrack[]>([]);
  const [rawSettings, setRawSettings] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const rawMoviesMapRef = useRef<Record<string, Record<string, unknown>>>({});

  const triggerMetadataSyncIfNeeded = useCallback((rawMovies: unknown) => {
    if (!rawMovies || typeof rawMovies !== 'object') return;
    const records = Array.isArray(rawMovies)
      ? rawMovies
      : Object.values(rawMovies as Record<string, unknown>);
    const needsSync = records.some((entry) => {
      if (!entry || typeof entry !== 'object') return false;
      const item = entry as Record<string, unknown>;
      if (item.tmdbSyncedAttempted) return false;
      return !item.tmdbSynced || !item.cast || !item.runtime || (!item.imdbRating && !item.imdbId);
    });
    if (needsSync) {
      apiFetch('/api/catalog/sync', { method: 'POST' }).catch(() => {});
    }
  }, []);

  const loadInitialData = useCallback(async () => {
    setLoading(true);
    setError(null);
    let dbUrl = DEFAULT_FIREBASE_DB_URL;
    let resolvedConfig = DEFAULT_CONFIG;
    let gotApiConfig = false;

    try {
      const cfgRes = await apiFetch('/api/config');
      const ct = (cfgRes.headers.get('content-type') || '').toLowerCase();
      if (cfgRes.ok && ct.includes('application/json')) {
        const cfg = (await cfgRes.json()) as PublicRuntimeConfig;
        resolvedConfig = { ...DEFAULT_CONFIG, ...cfg };
        gotApiConfig = true;
        if (cfg.firebaseDbUrl) {
          dbUrl = cfg.firebaseDbUrl.replace(/\/+$/, '');
        }
        setApiContext({ baseUrl: cfg.baseUrl, firebaseDbUrl: dbUrl });
        setConfig(resolvedConfig);
      }
    } catch {
      // Keep default config and hydrate from Firebase /settings
    }

    try {
      const [moviesRes, catsRes, settingsRes] = await Promise.all([
        fetch(`${dbUrl}/movies.json`),
        fetch(`${dbUrl}/categories.json`),
        fetch(`${dbUrl}/settings.json`),
      ]);

      let parsedMovies: MovieItem[] = [];
      if (moviesRes.ok) {
        const rawMovies = await moviesRes.json();
        if (rawMovies && typeof rawMovies === 'object' && !Array.isArray(rawMovies)) {
          rawMoviesMapRef.current = rawMovies as Record<string, Record<string, unknown>>;
        }
        parsedMovies = normalizeAndMergeMovies(rawMovies);
        setMovies(parsedMovies);
        triggerMetadataSyncIfNeeded(rawMovies);
      }

      if (catsRes.ok) {
        const rawCats = await catsRes.json();
        setCategories(normalizeCategories(rawCats, parsedMovies));
      } else {
        setCategories(normalizeCategories(null, parsedMovies));
      }

      if (settingsRes.ok) {
        const settingsData = (await settingsRes.json()) as Record<string, unknown> | null;
        if (settingsData && typeof settingsData === 'object') {
          setRawSettings(settingsData);
          setSongs(normalizeSongs(settingsData.userSongs));

          const mergedFromRtdb = mergeConfigFromSettings(resolvedConfig, settingsData, dbUrl);
          setApiContext({ baseUrl: mergedFromRtdb.baseUrl, firebaseDbUrl: dbUrl });
          setConfig(mergedFromRtdb);

          // If initial /api/config failed (e.g. static Vercel origin before discovering Koyeb baseUrl),
          // retry /api/config against the discovered backend baseUrl so ENV fallbacks also populate.
          if (!gotApiConfig && mergedFromRtdb.baseUrl) {
            try {
              const retryRes = await apiFetch('/api/config');
              const retryCt = (retryRes.headers.get('content-type') || '').toLowerCase();
              if (retryRes.ok && retryCt.includes('application/json')) {
                const retryCfg = (await retryRes.json()) as PublicRuntimeConfig;
                const finalCfg = mergeConfigFromSettings(
                  { ...mergedFromRtdb, ...retryCfg },
                  settingsData,
                  dbUrl
                );
                setApiContext({ baseUrl: finalCfg.baseUrl, firebaseDbUrl: dbUrl });
                setConfig(finalCfg);
              }
            } catch {
              // RTDB-hydrated config already applied
            }
          }
        }
      }
    } catch {
      setError('Unable to reach the live Firebase catalog right now.');
    } finally {
      setLoading(false);
    }
  }, [triggerMetadataSyncIfNeeded]);

  useEffect(() => {
    loadInitialData();
  }, [loadInitialData]);

  // Lightweight incremental check for newest 25 movies (avoids re-downloading 30MB+ /movies.json on every add)
  useEffect(() => {
    const dbUrl = (config.firebaseDbUrl || DEFAULT_FIREBASE_DB_URL).replace(/\/+$/, '');
    const timer = window.setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return;
      fetch(`${dbUrl}/movies.json?orderBy=%22%24key%22&limitToLast=25`)
        .then((r) => (r.ok ? r.json() : null))
        .then((tailData: Record<string, Record<string, unknown>> | null) => {
          if (!tailData || typeof tailData !== 'object') return;
          let changed = false;
          for (const [k, v] of Object.entries(tailData)) {
            if (!v || typeof v !== 'object') continue;
            const prev = rawMoviesMapRef.current[k];
            if (!prev || prev.tmdbSyncedAt !== v.tmdbSyncedAt || prev.category !== v.category || prev.title !== v.title) {
              rawMoviesMapRef.current[k] = v;
              changed = true;
            }
          }
          if (changed) {
            const merged = normalizeAndMergeMovies(rawMoviesMapRef.current);
            setMovies(merged);
            setCategories(normalizeCategories(null, merged));
          }
        })
        .catch(() => {});
    }, 90000);
    return () => window.clearInterval(timer);
  }, [config.firebaseDbUrl]);

  // Real-time Firebase RTDB EventSource listener for /settings (~2KB)
  useEffect(() => {
    const dbUrl = (config.firebaseDbUrl || DEFAULT_FIREBASE_DB_URL).replace(/\/+$/, '');
    if (typeof EventSource === 'undefined') return;

    let settingsSource: EventSource | null = null;
    try {
      settingsSource = new EventSource(`${dbUrl}/settings.json`);
      const handleSettingsUpdate = () => {
        fetch(`${dbUrl}/settings.json`)
          .then((r) => (r.ok ? r.json() : null))
          .then((data: Record<string, unknown> | null) => {
            if (data && typeof data === 'object') {
              setRawSettings(data);
              setSongs(normalizeSongs(data.userSongs));
              setConfig((prev) => {
                const updated = mergeConfigFromSettings(prev, data, dbUrl);
                setApiContext({ baseUrl: updated.baseUrl, firebaseDbUrl: dbUrl });
                return updated;
              });
            }
          })
          .catch(() => {});
        apiFetch('/api/config')
          .then(async (r) => {
            const ct = (r.headers.get('content-type') || '').toLowerCase();
            return r.ok && ct.includes('application/json') ? r.json() : null;
          })
          .then((cfg: PublicRuntimeConfig | null) => {
            if (cfg) {
              setApiContext({ baseUrl: cfg.baseUrl, firebaseDbUrl: dbUrl });
              setConfig((prev) => ({ ...prev, ...cfg }));
            }
          })
          .catch(() => {});
      };
      settingsSource.addEventListener('put', handleSettingsUpdate);
      settingsSource.addEventListener('patch', handleSettingsUpdate);
    } catch {
      // EventSource unsupported or blocked
    }

    return () => {
      settingsSource?.close();
    };
  }, [config.firebaseDbUrl]);

  return {
    config,
    movies,
    categories,
    songs,
    rawSettings,
    loading,
    error,
    reload: loadInitialData,
  };
}
