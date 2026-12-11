/**
 * Main HOT IN HOT application shell.
 * Enforces password lock (/settings/userPassword),
 * live Premium expiry (premiumExpiresAt > Date.now()) and 12-hour shortlink verification,
 * plus quality-specific Watch, Direct Download, and Telegram Bot Deep-Link Downloads.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Clock, Crown, ShieldCheck, User, X } from 'lucide-react';
import { AccessGateModal } from './components/AccessGateModal';
import { CatalogSection } from './components/CatalogSection';
import { FloatingMusicPlayer } from './components/FloatingMusicPlayer';
import { Footer } from './components/Footer';
import { HeroSpotlight } from './components/HeroSpotlight';
import { MovieDetailModal } from './components/MovieDetailModal';
import { Navbar } from './components/Navbar';
import { PasswordLockModal } from './components/PasswordLockModal';
import { ProfileModal } from './components/ProfileModal';
import { VideoPlayerModal } from './components/VideoPlayerModal';
import { useFirebaseCatalog } from './hooks/useFirebaseCatalog';
import { apiFetch, resolveMediaUrl } from './lib/api';
import { DEFAULT_FIREBASE_DB_URL } from './lib/firebase';
import { MovieItem, QualityKey, UserProfile, VerificationPass } from './types/movie';

const STORAGE_UNLOCK_TOKEN = 'spy_site_unlock_token';
const STORAGE_UNLOCK_UPDATED_AT = 'spy_site_unlock_updated_at';
const STORAGE_VERIFY_PASS = 'spy_verify_pass';
const STORAGE_USER_KEY = 'spy_member_user_key';
const STORAGE_LOCAL_LIKES = 'spy_local_likes';

export default function App() {
  const { config, movies, categories, songs, loading, error, reload } = useFirebaseCatalog();

  // Password lock state (starts locked until verified so protected sites never flash open)
  const [siteUnlocked, setSiteUnlocked] = useState(false);
  const [checkingLock, setCheckingLock] = useState(true);

  // Modals & active views
  const [selectedMovie, setSelectedMovie] = useState<MovieItem | null>(null);
  const [playerSession, setPlayerSession] = useState<{ movie: MovieItem; quality: QualityKey } | null>(null);
  const [accessGate, setAccessGate] = useState<{
    open: boolean;
    view: 'gate' | 'premium';
    expiredNotice?: boolean;
    freeLimitReached?: boolean;
    limitMessage?: string;
  }>({
    open: false,
    view: 'gate',
  });
  const [showProfile, setShowProfile] = useState(false);
  const [profilePrompt, setProfilePrompt] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('All');
  const [searchQuery, setSearchQuery] = useState('');

  // Clock tick for real-time auto-expiry detection
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 10000);
    return () => clearInterval(timer);
  }, []);

  // Member profile & 12-hour verification pass
  const [user, setUser] = useState<UserProfile | null>(null);
  const [localLikes, setLocalLikes] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem(STORAGE_LOCAL_LIKES);
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  });
  const [verification, setVerification] = useState<VerificationPass | null>(() => {
    try {
      const raw = localStorage.getItem(STORAGE_VERIFY_PASS);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as VerificationPass;
      return parsed.expiresAt > Date.now() ? parsed : null;
    } catch {
      return null;
    }
  });
  const [toastBanner, setToastBanner] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<{
    type: 'watch' | 'download' | 'telegram';
    movie: MovieItem;
    quality: QualityKey;
    telegramUrl?: string;
  } | null>(null);

  // Validate site password status whenever config/passwordUpdatedAt/baseUrl changes
  const validatePasswordSession = useCallback(async () => {
    const token = localStorage.getItem(STORAGE_UNLOCK_TOKEN) || '';
    const savedUpdatedAt = Number(localStorage.getItem(STORAGE_UNLOCK_UPDATED_AT) || '0');
    try {
      const res = await apiFetch('/api/password/status', {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      const ct = (res.headers.get('content-type') || '').toLowerCase();
      if (res.ok && ct.includes('application/json')) {
        const data = await res.json();
        if (typeof data.valid === 'boolean') {
          setSiteUnlocked(data.valid);
          if (data.valid && data.updatedAt) {
            localStorage.setItem(STORAGE_UNLOCK_UPDATED_AT, String(data.updatedAt));
          } else if (!data.valid) {
            localStorage.removeItem(STORAGE_UNLOCK_TOKEN);
            localStorage.removeItem(STORAGE_UNLOCK_UPDATED_AT);
          }
          setCheckingLock(false);
          return;
        }
      }
    } catch {
      // Fallback to Firebase RTDB /settings check below
    }

    try {
      const dbUrl = (config.firebaseDbUrl || DEFAULT_FIREBASE_DB_URL).replace(/\/+$/, '');
      const fbRes = await fetch(`${dbUrl}/settings.json`);
      if (fbRes.ok) {
        const settings = (await fbRes.json()) as Record<string, unknown> | null;
        const activePass = settings && typeof settings.userPassword === 'string' ? settings.userPassword.trim() : '';
        const updatedAt = Number(settings?.passwordUpdatedAt || 0);
        if (!activePass && !config.passwordRequired) {
          setSiteUnlocked(true);
        } else {
          const isTokenCurrent = Boolean(token) && savedUpdatedAt >= updatedAt && (updatedAt === 0 || savedUpdatedAt > 0);
          setSiteUnlocked(isTokenCurrent);
        }
      } else if (!config.passwordRequired) {
        setSiteUnlocked(true);
      }
    } catch {
      if (!config.passwordRequired) {
        setSiteUnlocked(true);
      }
    } finally {
      setCheckingLock(false);
    }
  }, [config.baseUrl, config.firebaseDbUrl, config.passwordRequired]);

  useEffect(() => {
    validatePasswordSession();
  }, [validatePasswordSession, config.passwordRequired, config.passwordUpdatedAt]);

  // Load saved member profile & re-sync periodically to pick up /giveprem approvals
  const fetchUserProfile = useCallback(async (userKey: string) => {
    try {
      const res = await apiFetch(`/api/user/profile?userKey=${encodeURIComponent(userKey)}`);
      if (res.ok) {
        const data = await res.json();
        if (data.ok && data.profile) {
          setUser(data.profile);
          localStorage.setItem(STORAGE_USER_KEY, data.profile.userKey);
        }
      }
    } catch {
      // Ignore profile fetch error
    }
  }, []);

  // Handle /verify-success?token=... and Cashfree return (?cf_order_id=...) on mount
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get('token');
    const cfOrderId = params.get('cf_order_id');
    if (window.location.pathname === '/verify-success' && token) {
      apiFetch(`/api/verify/callback?token=${encodeURIComponent(token)}`)
        .then((r) => r.json())
        .then((data) => {
          if (data.ok && data.expiresAt) {
            const pass: VerificationPass = {
              token: data.passToken || token,
              verifiedAt: data.verifiedAt || Date.now(),
              expiresAt: data.expiresAt,
            };
            localStorage.setItem(STORAGE_VERIFY_PASS, JSON.stringify(pass));
            setVerification(pass);
            setToastBanner('Verification complete! 12 hours of free Watch & Download access unlocked.');
          } else {
            setToastBanner(data.message || 'Verification not completed. Please complete the shortlink steps first.');
          }
        })
        .catch(() => {
          setToastBanner('Unable to verify token. Please try verifying again.');
        })
        .finally(() => {
          window.history.replaceState({}, '', '/');
        });
    } else if (cfOrderId && /^[A-Za-z0-9_-]{6,64}$/.test(cfOrderId)) {
      apiFetch('/api/cashfree/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ orderId: cfOrderId }),
      })
        .then((r) => r.json())
        .then(async (data) => {
          if (data.ok) {
            if (data.userKey) {
              await fetchUserProfile(String(data.userKey));
            }
            setToastBanner(
              `Cashfree payment verified! ${data.planLabel || 'VIP Premium'} (${config.premiumDailyLimit ?? 50} Files/Day) activate ho gaya hai.`
            );
          } else if (data.message) {
            setToastBanner(data.message);
          }
        })
        .catch(() => {
          setToastBanner('Unable to verify Cashfree payment right now.');
        })
        .finally(() => {
          window.history.replaceState({}, '', '/');
        });
    }
  }, [config.premiumDailyLimit, fetchUserProfile]);

  // Handle direct /watch/:messageId or ?movie=:movieId route once catalog loads
  useEffect(() => {
    if (movies.length === 0) return;
    const match = window.location.pathname.match(/^\/watch\/(\d+)$/);
    const params = new URLSearchParams(window.location.search);
    const movieParam = params.get('movie');
    if (match) {
      const targetMsgId = match[1];
      const found = movies.find((m) =>
        Object.values(m.variants).some((v) => String(v?.messageId || '') === targetMsgId)
      );
      if (found) {
        window.history.replaceState({}, '', '/');
        setSelectedMovie(found);
      }
    } else if (movieParam) {
      const found = movies.find(
        (m) =>
          m.id === movieParam ||
          m.slug === movieParam ||
          Object.values(m.variants).some((v) => v?.firebaseKey === movieParam)
      );
      if (found) {
        window.history.replaceState({}, '', '/');
        setSelectedMovie(found);
      }
    }
  }, [movies]);

  // Mobile hardware / browser Back button support across stacked modals
  const pushedDepthRef = useRef(0);
  const ignoringPopRef = useRef(0);
  const openModalCount =
    (selectedMovie ? 1 : 0) +
    (playerSession ? 1 : 0) +
    (accessGate.open ? 1 : 0) +
    (showProfile ? 1 : 0);

  const modalStateRef = useRef({
    hasPlayer: false,
    hasAccessGate: false,
    hasProfile: false,
    hasMovie: false,
  });
  modalStateRef.current = {
    hasPlayer: Boolean(playerSession),
    hasAccessGate: accessGate.open,
    hasProfile: showProfile,
    hasMovie: Boolean(selectedMovie),
  };

  useEffect(() => {
    if (openModalCount > pushedDepthRef.current) {
      const toPush = openModalCount - pushedDepthRef.current;
      for (let i = 0; i < toPush; i += 1) {
        window.history.pushState({ spyModalLayer: pushedDepthRef.current + i + 1 }, '');
      }
      pushedDepthRef.current = openModalCount;
    } else if (openModalCount < pushedDepthRef.current) {
      const toPop = pushedDepthRef.current - openModalCount;
      pushedDepthRef.current = openModalCount;
      ignoringPopRef.current += toPop;
      window.history.go(-toPop);
    }
  }, [openModalCount]);

  useEffect(() => {
    const onPopState = () => {
      if (ignoringPopRef.current > 0) {
        ignoringPopRef.current -= 1;
        return;
      }
      if (pushedDepthRef.current > 0) {
        pushedDepthRef.current -= 1;
      }
      const snap = modalStateRef.current;
      if (snap.hasPlayer) {
        setPlayerSession(null);
      } else if (snap.hasAccessGate) {
        setAccessGate({ open: false, view: 'gate' });
        setPendingAction(null);
      } else if (snap.hasProfile) {
        setShowProfile(false);
      } else if (snap.hasMovie) {
        setSelectedMovie(null);
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  // Periodic profile polling moved below useEffect setup

  useEffect(() => {
    const savedKey = localStorage.getItem(STORAGE_USER_KEY);
    if (!savedKey) return;
    fetchUserProfile(savedKey);
    const poll = setInterval(() => fetchUserProfile(savedKey), 30000);
    return () => clearInterval(poll);
  }, [fetchUserProfile]);

  // Auto-expiry check: requires active premiumExpiresAt > now OR (when enabled) 12h verification > now
  const premiumEnabled = config.premiumEnabled !== false;
  const isPremiumActive = Boolean(
    premiumEnabled && user?.isPremium && user.premiumExpiresAt && user.premiumExpiresAt > now
  );
  const wasPremiumExpired = Boolean(
    premiumEnabled && user?.premiumExpiresAt && user.premiumExpiresAt <= now
  );
  const isVerifiedActive = Boolean(verification && verification.expiresAt > now);
  const freeVideoLimit = config.freeVideoLimit ?? 5;
  const premiumDailyLimit = config.premiumDailyLimit ?? 50;

  // Clear expired verification pass from localStorage automatically
  useEffect(() => {
    if (verification && verification.expiresAt <= now) {
      localStorage.removeItem(STORAGE_VERIFY_PASS);
      setVerification(null);
    }
  }, [verification, now]);

  const executeMediaAction = useCallback(
    (type: 'watch' | 'download' | 'telegram', movie: MovieItem, quality: QualityKey, telegramUrl?: string) => {
      const variant = movie.variants[quality] || Object.values(movie.variants)[0];
      if (type === 'watch') {
        setSelectedMovie(null);
        setPlayerSession({ movie, quality });
        if (user) {
          const nextHistory = [
            {
              movieId: movie.id,
              title: movie.title,
              poster: movie.poster,
              quality,
              watchedAt: Date.now(),
            },
            ...user.watchHistory.filter((h) => h.movieId !== movie.id),
          ].slice(0, 30);
          setUser({ ...user, watchHistory: nextHistory });
          apiFetch('/api/user/sync', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ userKey: user.userKey, watchHistory: nextHistory }),
          }).catch(() => {});
        }
      } else if (type === 'telegram' && telegramUrl) {
        window.open(telegramUrl, '_blank', 'noopener,noreferrer');
      } else {
        const dlUrl = resolveMediaUrl(variant?.downloadUrl || variant?.streamUrl);
        if (dlUrl) {
          const anchor = document.createElement('a');
          anchor.href = dlUrl;
          anchor.download = variant?.fileName || `${movie.title} (${movie.year}).${quality}.mp4`;
          anchor.target = '_blank';
          anchor.rel = 'noopener noreferrer';
          document.body.appendChild(anchor);
          anchor.click();
          anchor.remove();
        } else {
          setToastBanner('Download link is being indexed for this quality.');
        }
      }
    },
    [user]
  );

  const hasMemberProfile = Boolean(
    user && user.userKey && user.name.trim() && user.email.trim()
  );

  const verifyQuotaAndRun = useCallback(
    async (
      type: 'watch' | 'download' | 'telegram',
      movie: MovieItem,
      quality: QualityKey,
      telegramUrl?: string
    ) => {
      if (!user?.userKey) return;
      try {
        const res = await apiFetch('/api/quota/consume', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ userKey: user.userKey, movieId: movie.id }),
        });
        const ct = (res.headers.get('content-type') || '').toLowerCase();
        if (res.ok && ct.includes('application/json')) {
          const qData = (await res.json()) as {
            ok?: boolean;
            allowed?: boolean;
            reason?: string;
            message?: string;
            freeUsed?: number;
            freeLimit?: number;
            dailyUsed?: number;
            dailyLimit?: number;
          };
          setUser((prev) =>
            prev
              ? {
                  ...prev,
                  freeUsed: qData.freeUsed ?? prev.freeUsed,
                  freeLimit: qData.freeLimit ?? prev.freeLimit,
                  dailyUsed: qData.dailyUsed ?? prev.dailyUsed,
                  dailyLimit: qData.dailyLimit ?? prev.dailyLimit,
                }
              : prev
          );
          if (qData.allowed === false) {
            if (qData.reason === 'free_limit_reached') {
              setSelectedMovie(null);
              setAccessGate({
                open: true,
                view: 'premium',
                expiredNotice: wasPremiumExpired,
                freeLimitReached: true,
                limitMessage: qData.message,
              });
            } else {
              setToastBanner(
                qData.message || `Aaj ki daily limit (${premiumDailyLimit} files/day) poori ho gayi hai.`
              );
            }
            return;
          }
        }
      } catch {
        // Proceed if quota endpoint is temporarily unreachable
      }
      executeMediaAction(type, movie, quality, telegramUrl);
    },
    [user?.userKey, wasPremiumExpired, premiumDailyLimit, executeMediaAction]
  );

  // Automatically execute pending action once Member Profile + required access (Premium or Verification) are satisfied
  useEffect(() => {
    if (!pendingAction || !hasMemberProfile) return;
    const allowed =
      isPremiumActive || !config.verificationEnabled || isVerifiedActive;
    if (allowed) {
      const act = pendingAction;
      setPendingAction(null);
      setAccessGate({ open: false, view: 'gate' });
      void verifyQuotaAndRun(act.type, act.movie, act.quality, act.telegramUrl);
    } else if (!showProfile && !accessGate.open) {
      // User just completed Member Profile; check if free quota already exhausted before verification
      const usedFree = user?.freeUsed ?? 0;
      const freeExhausted = premiumEnabled && usedFree >= freeVideoLimit;
      setAccessGate({
        open: true,
        view: freeExhausted ? 'premium' : 'gate',
        expiredNotice: wasPremiumExpired || Boolean(verification && verification.expiresAt <= now),
        freeLimitReached: freeExhausted,
      });
    }
  }, [
    pendingAction,
    hasMemberProfile,
    isPremiumActive,
    isVerifiedActive,
    config.verificationEnabled,
    now,
    showProfile,
    accessGate.open,
    wasPremiumExpired,
    verification,
    premiumEnabled,
    user?.freeUsed,
    freeVideoLimit,
    verifyQuotaAndRun,
  ]);

  const handleWatchOrDownload = (
    type: 'watch' | 'download' | 'telegram',
    movie: MovieItem,
    quality: QualityKey,
    telegramUrl?: string
  ) => {
    if (!hasMemberProfile) {
      setPendingAction({ type, movie, quality, telegramUrl });
      setProfilePrompt('Video Watch ya Download karne ke liye pehle apna Member Profile (Name aur Email) fill karein.');
      setShowProfile(true);
      return;
    }

    const currentNow = Date.now();
    setNow(currentNow);
    const activePrem = Boolean(
      premiumEnabled && user?.isPremium && user.premiumExpiresAt && user.premiumExpiresAt > currentNow
    );
    const activeVerify = Boolean(verification && verification.expiresAt > currentNow);

    if (activePrem) {
      void verifyQuotaAndRun(type, movie, quality, telegramUrl);
      return;
    }

    // If user already used all 5 free videos (unless re-opening one already counted), open Razorpay Premium upgrade
    const alreadyCountedFree = Array.isArray(user?.freeVideoIds) && user!.freeVideoIds!.includes(movie.id);
    if (premiumEnabled && !alreadyCountedFree && (user?.freeUsed ?? 0) >= freeVideoLimit) {
      setAccessGate({
        open: true,
        view: 'premium',
        expiredNotice: wasPremiumExpired,
        freeLimitReached: true,
        limitMessage: `Aapke ${freeVideoLimit} free videos complete ho gaye hain! Aage videos aur rozana ${premiumDailyLimit} files paane ke liye Premium buy karein.`,
      });
      return;
    }

    if (config.verificationEnabled && !activeVerify) {
      setPendingAction({ type, movie, quality, telegramUrl });
      setAccessGate({
        open: true,
        view: 'gate',
        expiredNotice: wasPremiumExpired || Boolean(verification && verification.expiresAt <= currentNow),
      });
      return;
    }

    void verifyQuotaAndRun(type, movie, quality, telegramUrl);
  };

  const handleToggleLike = (movieId: string) => {
    const currentLikes = user ? user.likedMovies : localLikes;
    const exists = currentLikes.includes(movieId);
    const updated = exists ? currentLikes.filter((id) => id !== movieId) : [movieId, ...currentLikes];

    if (user) {
      setUser({ ...user, likedMovies: updated });
      apiFetch('/api/user/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ userKey: user.userKey, likedMovies: updated }),
      }).catch(() => {});
    } else {
      setLocalLikes(updated);
      localStorage.setItem(STORAGE_LOCAL_LIKES, JSON.stringify(updated));
    }
  };

  const getPublicShareOrigin = (movie: MovieItem, variant?: { streamUrl?: string; downloadUrl?: string }): string => {
    const isPrivateHost = (candidateUrl: string): boolean => {
      try {
        const host = new URL(candidateUrl).hostname.toLowerCase();
        return (
          host.startsWith('ais-dev-') ||
          host === 'localhost' ||
          host === '127.0.0.1' ||
          host.endsWith('.local')
        );
      } catch {
        return true;
      }
    };

    const currentOrigin = typeof window !== 'undefined' ? window.location.origin : '';
    if (currentOrigin && !isPrivateHost(currentOrigin)) {
      return currentOrigin.replace(/\/+$/, '');
    }

    if (config.baseUrl && /^https?:\/\//i.test(config.baseUrl) && !isPrivateHost(config.baseUrl)) {
      try {
        return new URL(config.baseUrl).origin;
      } catch {
        // ignore invalid baseUrl
      }
    }

    const candidateStreams: string[] = [];
    if (variant?.streamUrl) candidateStreams.push(variant.streamUrl);
    if (variant?.downloadUrl) candidateStreams.push(variant.downloadUrl);
    for (const v of Object.values(movie.variants)) {
      if (v?.streamUrl) candidateStreams.push(v.streamUrl);
      if (v?.downloadUrl) candidateStreams.push(v.downloadUrl);
    }
    for (const m of movies) {
      for (const v of Object.values(m.variants)) {
        if (v?.streamUrl) candidateStreams.push(v.streamUrl);
      }
      if (candidateStreams.length >= 10) break;
    }
    for (const rawUrl of candidateStreams) {
      if (/^https?:\/\//i.test(rawUrl) && !isPrivateHost(rawUrl)) {
        try {
          return new URL(rawUrl).origin;
        } catch {
          // ignore
        }
      }
    }

    if (typeof window !== 'undefined' && window.location.hostname.startsWith('ais-dev-')) {
      return currentOrigin.replace('://ais-dev-', '://ais-pre-');
    }

    return currentOrigin.replace(/\/+$/, '');
  };

  const handleShareMovie = async (movie: MovieItem, quality: QualityKey): Promise<boolean> => {
    const variant = movie.variants[quality] || Object.values(movie.variants)[0];
    const shareOrigin = getPublicShareOrigin(movie, variant);
    const shareUrl = variant?.messageId
      ? `${shareOrigin}/watch/${encodeURIComponent(String(variant.messageId))}`
      : `${shareOrigin}/?movie=${encodeURIComponent(movie.id)}`;
    const shareTitle = `${movie.title} (${movie.year})`;
    const shareText = `${shareTitle} [${movie.language}] ${quality} — Watch & Download on HOT IN HOT`;

    if (typeof navigator !== 'undefined' && navigator.share) {
      try {
        await navigator.share({ title: shareTitle, text: shareText, url: shareUrl });
        return true;
      } catch (err) {
        if (err instanceof Error && err.name === 'AbortError') {
          return false;
        }
      }
    }

    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(shareUrl);
      } else {
        const ta = document.createElement('textarea');
        ta.value = shareUrl;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      setToastBanner(`Share link copied for ${shareTitle}!`);
      return true;
    } catch {
      setToastBanner(`Share link: ${shareUrl}`);
      return false;
    }
  };

  const handleLogin = async (name: string, email: string) => {
    const siteOrigin = typeof window !== 'undefined' ? window.location.origin : '';
    try {
      const res = await apiFetch('/api/user/auth', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, email, origin: siteOrigin }),
      });
      const ct = (res.headers.get('content-type') || '').toLowerCase();
      if (ct.includes('application/json') && res.status !== 503) {
        const data = await res.json();
        if (!res.ok || !data.ok) {
          throw new Error(data.message || 'Auth failed');
        }
        setUser(data.profile);
        localStorage.setItem(STORAGE_USER_KEY, data.profile.userKey);
        setShowProfile(false);
        setProfilePrompt('');
        return;
      }
    } catch (err) {
      if (err instanceof Error && err.message && err.message !== 'Failed to fetch') {
        throw err;
      }
    }

    // Fallback to direct Firebase RTDB if backend API is temporarily unavailable
    const dbUrl = (config.firebaseDbUrl || DEFAULT_FIREBASE_DB_URL).replace(/\/+$/, '');
    const userKey = (email || name)
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_-]/g, '_')
      .replace(/_+/g, '_')
      .slice(0, 64) || 'guest_user';
    const [uRes, pRes] = await Promise.all([
      fetch(`${dbUrl}/users/${userKey}.json`),
      fetch(`${dbUrl}/premium_users/${userKey}.json`),
    ]);
    const existing = uRes.ok ? ((await uRes.json()) as Partial<UserProfile> | null) : null;
    const prem = pRes.ok ? ((await pRes.json()) as { expiresAt?: number; planLabel?: string; active?: boolean } | null) : null;
    const nowTs = Date.now();
    const exp = Math.max(Number(prem?.expiresAt || 0), Number(existing?.premiumExpiresAt || 0));
    const isPrem = Boolean(exp > nowTs && (prem?.active !== false || existing?.isPremium));
    const profile: UserProfile = {
      userKey,
      name: name || existing?.name || 'Member',
      email: email || existing?.email || '',
      isPremium: isPrem,
      premiumPlan: prem?.planLabel || existing?.premiumPlan,
      premiumExpiresAt: exp || undefined,
      likedMovies: Array.isArray(existing?.likedMovies) ? existing.likedMovies : [],
      watchHistory: Array.isArray(existing?.watchHistory) ? existing.watchHistory : [],
    };
    await fetch(`${dbUrl}/users/${userKey}.json`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ userKey, name: profile.name, email: profile.email, updatedAt: nowTs }),
    }).catch(() => {});
    setUser(profile);
    localStorage.setItem(STORAGE_USER_KEY, profile.userKey);
    setShowProfile(false);
    setProfilePrompt('');
  };

  const handleLogout = () => {
    localStorage.removeItem(STORAGE_USER_KEY);
    setUser(null);
  };

  const handleNavigate = (section: 'catalog' | 'categories' | 'premium' | 'profile') => {
    if (section === 'premium') {
      if (premiumEnabled) {
        setAccessGate({ open: true, view: 'premium' });
      } else if (config.verificationEnabled) {
        setAccessGate({ open: true, view: 'gate' });
      }
      return;
    }
    if (section === 'profile') {
      setShowProfile(true);
      return;
    }
    const el = document.getElementById(section === 'catalog' ? 'catalog-section' : 'categories-section');
    el?.scrollIntoView({ behavior: 'smooth' });
  };

  const activeLikes = user ? user.likedMovies : localLikes;

  if (checkingLock) {
    return (
      <div className="min-h-screen bg-[#050507] text-zinc-300 flex flex-col items-center justify-center p-4">
        <div className="h-8 w-8 rounded-full border-2 border-rose-500 border-t-transparent animate-spin mb-3" />
        <p className="text-xs font-mono text-zinc-400">Checking access...</p>
      </div>
    );
  }

  if (!siteUnlocked) {
    return (
      <div className="min-h-screen bg-[#050507] text-zinc-100">
        <PasswordLockModal
          telegramChannelUrl={config.telegramChannelUrl}
          instagramUrl={config.instagramUrl}
          firebaseDbUrl={config.firebaseDbUrl}
          onUnlocked={(token, updatedAt) => {
            localStorage.setItem(STORAGE_UNLOCK_TOKEN, token);
            localStorage.setItem(STORAGE_UNLOCK_UPDATED_AT, String(updatedAt || 0));
            setSiteUnlocked(true);
          }}
        />
      </div>
    );
  }

  return (
    <div id="top" className="min-h-screen bg-[#050507] text-zinc-100 flex flex-col">
      <Navbar
        categories={categories}
        movies={movies}
        selectedCategory={selectedCategory}
        searchQuery={searchQuery}
        telegramChannelUrl={config.telegramChannelUrl}
        feedbackChannelUrl={config.feedbackChannelUrl}
        isPremium={isPremiumActive}
        premiumEnabled={premiumEnabled}
        onSelectCategory={setSelectedCategory}
        onSearchChange={setSearchQuery}
        onNavigate={handleNavigate}
        onOpenPremium={() => setAccessGate({ open: true, view: 'premium' })}
      />

      {/* Toast Notification */}
      {toastBanner && (
        <div className="mx-auto mt-4 w-full max-w-3xl px-4">
          <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs sm:text-sm text-amber-200">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-amber-400 shrink-0" />
              <span>{toastBanner}</span>
            </div>
            <button
              type="button"
              onClick={() => setToastBanner(null)}
              aria-label="Dismiss notification"
              className="text-amber-300 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1">
        <HeroSpotlight
          movies={movies}
          onWatch={(movie, q) => handleWatchOrDownload('watch', movie, q)}
          onDownload={(movie, q) => handleWatchOrDownload('download', movie, q)}
          onSelectMovie={(movie) => setSelectedMovie(movie)}
        />

        {/* Quick Status Bar below Hero */}
        <div className="border-b border-white/10 bg-[#08090d]">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8 text-xs">
            <div className="flex items-center gap-3 text-zinc-300">
              {!premiumEnabled ? (
                config.verificationEnabled ? (
                  isVerifiedActive ? (
                    <span className="inline-flex items-center gap-1.5 font-semibold text-rose-400">
                      <Clock className="h-4 w-4" />
                      12-Hour Free Access Active
                    </span>
                  ) : (
                    <span className="text-zinc-400">
                      Verify once for 12h free Watch &amp; Download access
                    </span>
                  )
                ) : (
                  <span className="text-zinc-300 font-medium">
                    Free Direct Watch &amp; Download Enabled for All Members
                  </span>
                )
              ) : isPremiumActive ? (
                <span className="inline-flex items-center gap-1.5 font-semibold text-amber-400">
                  <Crown className="h-4 w-4" />
                  Premium Member · {user?.dailyUsed ?? 0}/{user?.dailyLimit ?? premiumDailyLimit} files today
                </span>
              ) : (
                <span className="text-zinc-400">
                  {wasPremiumExpired
                    ? `Premium expired · Free: ${Math.max(0, (user?.freeLimit ?? freeVideoLimit) - (user?.freeUsed ?? 0))}/${user?.freeLimit ?? freeVideoLimit} videos left · Renew for ${premiumDailyLimit} files/day`
                    : `${Math.max(0, (user?.freeLimit ?? freeVideoLimit) - (user?.freeUsed ?? 0))}/${user?.freeLimit ?? freeVideoLimit} Free Videos Left · Buy Premium (${config.cashfreeEnabled ? 'Cashfree' : config.razorpayEnabled ? 'Razorpay' : 'Instant UPI'}) for ${premiumDailyLimit} files/day`}
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setShowProfile(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-white/10 transition-colors"
              >
                <User className="h-3.5 w-3.5" />
                {user ? user.name : 'Member Profile'}
              </button>
              {((premiumEnabled && !isPremiumActive) || (!premiumEnabled && config.verificationEnabled && !isVerifiedActive)) && (
                <button
                  type="button"
                  onClick={() =>
                    setAccessGate({
                      open: true,
                      view: premiumEnabled ? 'premium' : 'gate',
                      expiredNotice: wasPremiumExpired,
                    })
                  }
                  className="rounded-lg bg-rose-600/20 border border-rose-500/30 px-3 py-1.5 text-xs font-semibold text-rose-300 hover:bg-rose-600/30 transition-colors"
                >
                  {premiumEnabled ? 'Buy Premium' : 'Verify Free'}
                </button>
              )}
            </div>
          </div>
        </div>

        <CatalogSection
          movies={movies}
          categories={categories}
          likedIds={activeLikes}
          selectedCategory={selectedCategory}
          search={searchQuery}
          loading={loading}
          error={error}
          onSelectCategory={setSelectedCategory}
          onSearchChange={setSearchQuery}
          onReload={reload}
          onToggleLike={handleToggleLike}
          onSelectMovie={(movie) => setSelectedMovie(movie)}
        />
      </main>

      <Footer
        telegramChannelUrl={config.telegramChannelUrl}
        feedbackChannelUrl={config.feedbackChannelUrl}
        premiumEnabled={premiumEnabled}
        commentNotice={config.commentNotice}
        onOpenPremium={() => setAccessGate({ open: true, view: 'premium' })}
      />

      {/* Floating Draggable Mini Music Player */}
      <FloatingMusicPlayer songs={songs} />

      {/* Movie Detail Modal */}
      {selectedMovie && (
        <MovieDetailModal
          movie={selectedMovie}
          botUsername={config.botUsername}
          liked={activeLikes.includes(selectedMovie.id)}
          isPremium={isPremiumActive}
          premiumEnabled={premiumEnabled}
          onOpenPremium={() => setAccessGate({ open: true, view: 'premium' })}
          onToggleLike={handleToggleLike}
          onShare={handleShareMovie}
          onWatch={(m, q) => handleWatchOrDownload('watch', m, q)}
          onDownload={(m, q) => handleWatchOrDownload('download', m, q)}
          onTelegramDownload={(m, q, url) => handleWatchOrDownload('telegram', m, q, url)}
          onClose={() => setSelectedMovie(null)}
        />
      )}

      {/* Verification & Premium Plans Modal */}
      {accessGate.open && (
        <AccessGateModal
          config={config}
          user={user}
          initialView={accessGate.view}
          expiredNotice={accessGate.expiredNotice}
          freeLimitReached={accessGate.freeLimitReached}
          limitMessage={accessGate.limitMessage}
          onClose={() => {
            setAccessGate({ open: false, view: 'gate' });
            setPendingAction(null);
          }}
          onUserUpdated={(userKey) => fetchUserProfile(userKey)}
        />
      )}

      {/* Built-in Web Video Player Modal */}
      {playerSession && (
        <VideoPlayerModal
          movie={playerSession.movie}
          quality={playerSession.quality}
          onClose={() => setPlayerSession(null)}
        />
      )}

      {/* Member Profile Modal */}
      {showProfile && (
        <ProfileModal
          user={user}
          verification={verification}
          movies={movies}
          promptMessage={profilePrompt}
          premiumEnabled={premiumEnabled}
          onLogin={handleLogin}
          onLogout={handleLogout}
          onOpenPremium={() => {
            setShowProfile(false);
            setProfilePrompt('');
            setAccessGate({ open: true, view: 'premium' });
          }}
          onSelectMovie={(m) => setSelectedMovie(m)}
          onClose={() => {
            setShowProfile(false);
            setProfilePrompt('');
            if (!hasMemberProfile) {
              setPendingAction(null);
            }
          }}
        />
      )}
    </div>
  );
}
