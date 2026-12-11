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
  verificationEnabled: true,
  freeDelayDays: 0,
  freeVideoLimit: 5,
  premiumDailyLimit: 50,
  cashfreeEnabled: false,
  cashfreeEnv: 'production',
  razorpayEnabled: false,
  razorpayKeyId: '',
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
  dbMode: 'firebase',
  commentNotice: '',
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
  const rzpKey = str(settingsData.razorpayKeyId);
  const cfAppId = str(settingsData.cashfreeAppId);
  const cfEnvRaw = str(settingsData.cashfreeEnv).toLowerCase();
  const cfEnv: 'production' | 'sandbox' = cfEnvRaw === 'sandbox' ? 'sandbox' : 'production';

  return {
    ...base,
    passwordRequired: Boolean(pass) || Boolean(settingsData.hasPassword) || base.passwordRequired,
    passwordUpdatedAt: updatedAt || base.passwordUpdatedAt,
    premiumEnabled:
      typeof settingsData.premiumEnabled === 'boolean'
        ? settingsData.premiumEnabled
        : base.premiumEnabled,
    verificationEnabled:
      typeof settingsData.verificationEnabled === 'boolean'
        ? settingsData.verificationEnabled
        : base.verificationEnabled,
    freeDelayDays: 0,
    freeVideoLimit:
      settingsData.freeVideoLimit !== undefined && settingsData.freeVideoLimit !== ''
        ? Math.max(0, Number(settingsData.freeVideoLimit) || 5)
        : base.freeVideoLimit ?? 5,
    premiumDailyLimit:
      settingsData.premiumDailyLimit !== undefined && settingsData.premiumDailyLimit !== ''
        ? Math.max(1, Number(settingsData.premiumDailyLimit) || 50)
        : base.premiumDailyLimit ?? 50,
    cashfreeEnabled: Boolean(cfAppId && base.cashfreeEnabled) || base.cashfreeEnabled,
    cashfreeEnv: cfAppId ? cfEnv : base.cashfreeEnv,
    razorpayKeyId: rzpKey || base.razorpayKeyId,
    razorpayEnabled: Boolean(rzpKey && base.razorpayEnabled) || base.razorpayEnabled,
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
    commentNotice:
      typeof settingsData.commentNotice === 'string'
        ? settingsData.commentNotice.trim()
        : base.commentNotice,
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

  const loadGenRef = useRef(0);

  const loadInitialData = useCallback(async () => {
    const gen = ++loadGenRef.current;
    setLoading(true);
    setError(null);
    const viteEnvDb = (
      (import.meta as unknown as { env?: Record<string, string> })?.env?.VITE_FIREBASE_DB_URL || ''
    )
      .trim()
      .replace(/\/+$/, '');
    let dbUrl = viteEnvDb || DEFAULT_FIREBASE_DB_URL;
    let resolvedConfig = { ...DEFAULT_CONFIG, firebaseDbUrl: dbUrl };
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
      // Keep default config and hydrate from Firebase /settings if available
    }

    // MongoDB backend mode: load paginated catalog directly from /api/catalog (no Firebase calls needed)
    if (resolvedConfig.dbMode === 'mongodb') {
      try {
        const firstPageSize = 400;
        const catRes = await apiFetch(`/api/catalog?limit=${firstPageSize}`);
        if (gen !== loadGenRef.current) return;
        if (!catRes.ok) {
          setError(`Unable to load catalog from MongoDB server (HTTP ${catRes.status}). Tap Retry Sync.`);
          setLoading(false);
          return;
        }
        const payload = (await catRes.json()) as {
          ok?: boolean;
          movies?: Record<string, Record<string, unknown>>;
          categories?: unknown;
          settings?: Record<string, unknown>;
          nextBefore?: number;
        };
        if (gen !== loadGenRef.current) return;

        let rawCats: unknown = payload.categories || null;
        if (payload.settings && typeof payload.settings === 'object') {
          setRawSettings(payload.settings);
          setSongs(normalizeSongs(payload.settings.userSongs));
          const mergedCfg = mergeConfigFromSettings(resolvedConfig, payload.settings, dbUrl);
          setConfig(mergedCfg);
        }

        const accumulated: Record<string, Record<string, unknown>> = {};
        if (payload.movies && typeof payload.movies === 'object') {
          for (const [k, v] of Object.entries(payload.movies)) {
            if (v && typeof v === 'object') {
              accumulated[k] = v;
            }
          }
        }

        rawMoviesMapRef.current = { ...accumulated };
        const initialMovies = normalizeAndMergeMovies(accumulated);
        setMovies(initialMovies);
        setCategories(normalizeCategories(rawCats, initialMovies));
        triggerMetadataSyncIfNeeded(accumulated);
        setLoading(false);

        // Progressively backfill older MongoDB chunks
        let beforeCursor = Number(payload.nextBefore || 0);
        for (let page = 0; page < 25 && beforeCursor > 0; page += 1) {
          if (gen !== loadGenRef.current) return;
          try {
            const pageRes = await apiFetch(`/api/catalog?limit=600&before=${beforeCursor}`);
            if (!pageRes.ok) break;
            const pageJson = (await pageRes.json()) as {
              movies?: Record<string, Record<string, unknown>>;
              nextBefore?: number;
            };
            if (!pageJson.movies || typeof pageJson.movies !== 'object') break;
            let added = 0;
            for (const [k, v] of Object.entries(pageJson.movies)) {
              if (v && typeof v === 'object' && !accumulated[k]) {
                accumulated[k] = v;
                added += 1;
              }
            }
            if (added === 0) break;
            if (gen !== loadGenRef.current) return;
            rawMoviesMapRef.current = { ...accumulated };
            const updatedMovies = normalizeAndMergeMovies(accumulated);
            setMovies(updatedMovies);
            setCategories(normalizeCategories(rawCats, updatedMovies));
            const nextCur = Number(pageJson.nextBefore || 0);
            if (!nextCur || nextCur >= beforeCursor) break;
            beforeCursor = nextCur;
          } catch {
            break;
          }
        }
        return;
      } catch {
        if (gen === loadGenRef.current) {
          setError('Unable to reach the MongoDB catalog API right now. Please tap Retry Sync.');
          setLoading(false);
        }
        return;
      }
    }

    // Default Firebase RTDB mode
    try {
      const firstPageSize = 300;
      const [firstMoviesRes, catsRes, settingsRes] = await Promise.all([
        fetch(`${dbUrl}/movies.json?orderBy=%22%24key%22&limitToLast=${firstPageSize}`),
        fetch(`${dbUrl}/categories.json`),
        fetch(`${dbUrl}/settings.json`),
      ]);

      if (gen !== loadGenRef.current) return;

      let rawCats: unknown = null;
      if (catsRes.ok) {
        try {
          rawCats = await catsRes.json();
        } catch {
          rawCats = null;
        }
      }

      if (settingsRes.ok) {
        try {
          const settingsData = (await settingsRes.json()) as Record<string, unknown> | null;
          if (settingsData && typeof settingsData === 'object') {
            setRawSettings(settingsData);
            setSongs(normalizeSongs(settingsData.userSongs));

            const mergedFromRtdb = mergeConfigFromSettings(resolvedConfig, settingsData, dbUrl);
            setApiContext({ baseUrl: mergedFromRtdb.baseUrl, firebaseDbUrl: dbUrl });
            setConfig(mergedFromRtdb);

            if (!gotApiConfig && mergedFromRtdb.baseUrl) {
              try {
                const retryRes = await apiFetch('/api/config');
                const retryCt = (retryRes.headers.get('content-type') || '').toLowerCase();
                if (retryRes.ok && retryCt.includes('application/json')) {
                  const retryCfg = (await retryRes.json()) as PublicRuntimeConfig;
                  if (retryCfg.dbMode === 'mongodb') {
                    void loadInitialData();
                    return;
                  }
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
        } catch {
          // ignore settings JSON parse error
        }
      }

      if (!firstMoviesRes.ok) {
        const status = firstMoviesRes.status;
        if (status === 402) {
          setError('Firebase Realtime Database free download limit (10 GB/month) reached (HTTP 402). Check Firebase Console -> Usage or switch to MongoDB.');
        } else if (status === 401 || status === 403) {
          setError(`Firebase Realtime Database permission denied (HTTP ${status}). Check your Database Rules.`);
        } else if (status === 429 || status === 503) {
          setError(`Firebase Realtime Database is temporarily busy (HTTP ${status}). Tap Retry Sync in a moment.`);
        } else {
          setError(`Unable to load catalog from Firebase (HTTP ${status}). Tap Retry Sync.`);
        }
        setCategories(normalizeCategories(rawCats, []));
        setLoading(false);
        return;
      }

      const firstChunk = await firstMoviesRes.json();
      if (gen !== loadGenRef.current) return;

      const accumulated: Record<string, Record<string, unknown>> = {};
      if (firstChunk && typeof firstChunk === 'object' && !Array.isArray(firstChunk)) {
        for (const [k, v] of Object.entries(firstChunk as Record<string, unknown>)) {
          if (v && typeof v === 'object') {
            accumulated[k] = v as Record<string, unknown>;
          }
        }
      } else if (Array.isArray(firstChunk)) {
        firstChunk.forEach((v, idx) => {
          if (v && typeof v === 'object') {
            accumulated[String(idx)] = v as Record<string, unknown>;
          }
        });
      }

      rawMoviesMapRef.current = { ...accumulated };
      const initialMovies = normalizeAndMergeMovies(accumulated);
      setMovies(initialMovies);
      setCategories(normalizeCategories(rawCats, initialMovies));
      triggerMetadataSyncIfNeeded(accumulated);
      setLoading(false);

      // Progressively backfill older chunks backwards without blocking initial render
      const initialKeys = Object.keys(accumulated).sort();
      if (initialKeys.length >= firstPageSize) {
        let oldestKey = initialKeys[0];
        const pageSize = 600;
        for (let page = 0; page < 25; page += 1) {
          if (gen !== loadGenRef.current) return;
          try {
            const pageUrl = `${dbUrl}/movies.json?orderBy=%22%24key%22&endAt=${encodeURIComponent(`"${oldestKey}"`)}&limitToLast=${pageSize + 1}`;
            const pageRes = await fetch(pageUrl);
            if (!pageRes.ok) {
              if (pageRes.status === 402) {
                setError('Firebase Realtime Database free download limit (10 GB/month) reached (HTTP 402). Check Firebase Console -> Usage or switch to MongoDB.');
              }
              break;
            }
            const pageData = await pageRes.json();
            if (!pageData || typeof pageData !== 'object' || Array.isArray(pageData)) break;
            const keys = Object.keys(pageData as Record<string, unknown>).sort();
            const newKeys = keys.filter((k) => k < oldestKey && !accumulated[k]);
            if (newKeys.length === 0) break;
            for (const k of newKeys) {
              const val = (pageData as Record<string, unknown>)[k];
              if (val && typeof val === 'object') {
                accumulated[k] = val as Record<string, unknown>;
              }
            }
            if (gen !== loadGenRef.current) return;
            rawMoviesMapRef.current = { ...accumulated };
            const updatedMovies = normalizeAndMergeMovies(accumulated);
            setMovies(updatedMovies);
            setCategories(normalizeCategories(rawCats, updatedMovies));
            if (newKeys[0] === oldestKey) break;
            oldestKey = newKeys[0];
            if (keys.length < pageSize) break;
          } catch {
            break;
          }
        }
      }
    } catch {
      if (gen === loadGenRef.current) {
        setError('Unable to reach the live database catalog right now. Please check your connection and tap Retry Sync.');
        setLoading(false);
      }
    }
  }, [triggerMetadataSyncIfNeeded]);

  useEffect(() => {
    loadInitialData();
    return () => {
      loadGenRef.current += 1;
    };
  }, [loadInitialData]);

  // Lightweight incremental check for newest 25 movies
  useEffect(() => {
    const dbUrl = (config.firebaseDbUrl || DEFAULT_FIREBASE_DB_URL).replace(/\/+$/, '');
    const isMongo = config.dbMode === 'mongodb';
    const intervalMs = isMongo ? 45000 : 90000;

    const timer = window.setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return;
      const tailPromise = isMongo
        ? apiFetch('/api/catalog?tail=25').then((r) => (r.ok ? r.json() : null)).then((j) => j?.movies || null)
        : fetch(`${dbUrl}/movies.json?orderBy=%22%24key%22&limitToLast=25`).then((r) => (r.ok ? r.json() : null));

      tailPromise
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

      if (isMongo) {
        apiFetch('/api/config')
          .then(async (r) => {
            const ct = (r.headers.get('content-type') || '').toLowerCase();
            return r.ok && ct.includes('application/json') ? r.json() : null;
          })
          .then((cfg: PublicRuntimeConfig | null) => {
            if (cfg) {
              setConfig((prev) => ({ ...prev, ...cfg }));
            }
          })
          .catch(() => {});
      }
    }, intervalMs);

    return () => window.clearInterval(timer);
  }, [config.firebaseDbUrl, config.dbMode]);

  // Real-time Firebase RTDB EventSource listener for /settings (only in Firebase mode)
  useEffect(() => {
    if (config.dbMode === 'mongodb') return;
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
  }, [config.firebaseDbUrl, config.dbMode]);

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
