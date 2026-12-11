/**
 * ProfileModal: Lets users fill in their Name & Email to unlock Watch/Download,
 * check real-time Premium expiry countdown (/premium_users/{id}), 12-hour verification timer,
 * liked movies, and watch history.
 */

import React, { useEffect, useState } from 'react';
import { Clock, Crown, Heart, History, LogOut, ShieldCheck, User, X } from 'lucide-react';
import { MovieItem, UserProfile, VerificationPass } from '../types/movie';

interface ProfileModalProps {
  user: UserProfile | null;
  verification: VerificationPass | null;
  movies: MovieItem[];
  promptMessage?: string;
  premiumEnabled?: boolean;
  onLogin: (name: string, email: string) => Promise<void>;
  onLogout: () => void;
  onOpenPremium: () => void;
  onSelectMovie: (movie: MovieItem) => void;
  onClose: () => void;
}

function formatCountdown(targetMs: number, nowMs: number): string {
  const diff = Math.max(0, targetMs - nowMs);
  const days = Math.floor(diff / (24 * 3600 * 1000));
  const hours = Math.floor((diff % (24 * 3600 * 1000)) / (3600 * 1000));
  const mins = Math.floor((diff % (3600 * 1000)) / (60 * 1000));
  const secs = Math.floor((diff % (60 * 1000)) / 1000);
  if (days > 0) {
    return `${days}d ${String(hours).padStart(2, '0')}h ${String(mins).padStart(2, '0')}m`;
  }
  return `${String(hours).padStart(2, '0')}h ${String(mins).padStart(2, '0')}m ${String(secs).padStart(2, '0')}s`;
}

export const ProfileModal: React.FC<ProfileModalProps> = ({
  user,
  verification,
  movies,
  promptMessage,
  premiumEnabled = true,
  onLogin,
  onLogout,
  onOpenPremium,
  onSelectMovie,
  onClose,
}) => {
  const [name, setName] = useState(user?.name || '');
  const [email, setEmail] = useState(user?.email || '');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const needsCompletion = Boolean(user && (!user.name.trim() || !user.email.trim()));

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = name.trim();
    const cleanEmail = email.trim();
    if (!cleanName) {
      setError('Please enter your Name.');
      return;
    }
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setError('Please enter a valid Email address.');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await onLogin(cleanName, cleanEmail);
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : 'Failed to save member profile. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const isPremiumActive = Boolean(
    user?.isPremium && user.premiumExpiresAt && user.premiumExpiresAt > now
  );
  const wasExpired = Boolean(user?.premiumExpiresAt && user.premiumExpiresAt <= now);
  const isVerifiedActive = Boolean(verification && verification.expiresAt > now);

  const likedMovieObjs = user
    ? movies.filter((m) => user.likedMovies.includes(m.id))
    : [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 backdrop-blur-md p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-label="Member Profile"
    >
      <div className="relative my-auto w-full max-w-2xl rounded-2xl border border-white/10 bg-[#0d0e14] p-6 sm:p-8 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          aria-label="Close profile"
          className="absolute right-4 top-4 rounded-lg p-2 text-zinc-400 hover:bg-white/10 hover:text-white transition-colors"
        >
          <X className="h-5 w-5" />
        </button>

        {/* Access Status Strip */}
        <div className={`grid grid-cols-1 ${premiumEnabled ? 'sm:grid-cols-2' : ''} gap-3 pr-8`}>
          {premiumEnabled && (
            <div className="rounded-xl border border-white/10 bg-black/40 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-amber-400">
                <Crown className="h-4 w-4" />
                <span>Premium Membership</span>
              </div>
              {isPremiumActive ? (
                <div className="mt-1.5">
                  <p className="text-sm font-bold text-white">
                    {user?.premiumPlan || 'Active Premium'}
                  </p>
                  {user?.premiumExpiresAt && (
                    <p className="mt-0.5 font-mono text-xs text-amber-300">
                      Expires in {formatCountdown(user.premiumExpiresAt, now)}
                    </p>
                  )}
                  <p className="mt-1 font-mono text-[11px] text-zinc-300">
                    Today: {user?.dailyUsed ?? 0} / {user?.dailyLimit ?? 50} files used
                  </p>
                </div>
              ) : (
                <div className="mt-1.5 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-zinc-400">
                      {wasExpired ? 'Expired — Renew Plan' : 'Free Member'}
                    </span>
                    <button
                      type="button"
                      onClick={onOpenPremium}
                      className="text-xs font-semibold text-amber-400 hover:text-amber-300"
                    >
                      {wasExpired ? 'Renew' : 'Buy Premium'}
                    </button>
                  </div>
                  <p className="font-mono text-[11px] text-zinc-300">
                    Free Videos: {user?.freeUsed ?? 0} / {user?.freeLimit ?? 5} used
                  </p>
                </div>
              )}
            </div>
          )}

          <div className="rounded-xl border border-white/10 bg-black/40 p-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-rose-400">
              <Clock className="h-4 w-4" />
              <span>Daily / Free Quota &amp; Verification</span>
            </div>
            {isPremiumActive ? (
              <div className="mt-1.5">
                <p className="text-sm font-bold text-white inline-flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-amber-400" />
                  50 Files / Day Unlocked
                </p>
                <p className="mt-0.5 font-mono text-xs text-zinc-300">
                  {Math.max(0, (user?.dailyLimit ?? 50) - (user?.dailyUsed ?? 0))} files remaining today
                </p>
              </div>
            ) : isVerifiedActive && verification ? (
              <div className="mt-1.5">
                <p className="text-sm font-bold text-white inline-flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-rose-400" />
                  12h Shortlink Verified
                </p>
                <p className="mt-0.5 font-mono text-xs text-zinc-300">
                  {formatCountdown(verification.expiresAt, now)} left · {Math.max(0, (user?.freeLimit ?? 5) - (user?.freeUsed ?? 0))}/{user?.freeLimit ?? 5} free videos left
                </p>
              </div>
            ) : (
              <p className="mt-1.5 text-xs text-zinc-400">
                {Math.max(0, (user?.freeLimit ?? 5) - (user?.freeUsed ?? 0))} of {user?.freeLimit ?? 5} free videos left · Buy Premium for 50 files/day
              </p>
            )}
          </div>
        </div>

        {/* Account Section */}
        {!user || needsCompletion ? (
          <form onSubmit={handleSubmit} className="mt-6 border-t border-white/10 pt-6 space-y-4">
            {promptMessage && (
              <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs sm:text-sm text-amber-200 leading-relaxed">
                {promptMessage}
              </div>
            )}

            <div className="flex items-center gap-2.5">
              <User className="h-5 w-5 text-rose-400" />
              <h2 className="font-display text-lg font-bold text-white">
                Member Sign In / Check Premium
              </h2>
            </div>
            <p className="text-xs text-zinc-400">
              Fill in your Name &amp; Email to unlock video Watch/Download access and sync your Premium countdown, liked movies, and watch history.
            </p>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1">
                  Your Name
                </label>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Enter your name"
                  required
                  className="w-full rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300 mb-1">
                  Email Address
                </label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  required
                  className="w-full rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none"
                />
              </div>
            </div>

            {error && <p className="text-xs text-rose-400">{error}</p>}

            <button
              type="submit"
              disabled={submitting}
              className="rounded-xl bg-rose-600 px-6 py-2.5 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-60 transition-colors"
            >
              {submitting ? 'Saving Profile...' : 'Continue to Member Profile'}
            </button>
          </form>
        ) : (
          <div className="mt-6 border-t border-white/10 pt-5 space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-display text-lg font-bold text-white">{user.name}</h2>
                <p className="font-mono text-xs text-zinc-400">
                  {user.email ? (
                    <span className="text-amber-300">{user.email}</span>
                  ) : (
                    <span className="text-amber-300">{user.userKey}</span>
                  )}
                </p>
              </div>
              <button
                type="button"
                onClick={onLogout}
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-zinc-300 hover:bg-white/10 hover:text-white"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </button>
            </div>

            {/* Liked Movies */}
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold text-zinc-300 mb-2.5">
                <Heart className="h-4 w-4 text-rose-400" />
                <span>Liked Movies ({likedMovieObjs.length})</span>
              </div>
              {likedMovieObjs.length > 0 ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-h-40 overflow-y-auto pr-1">
                  {likedMovieObjs.map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => {
                        onClose();
                        onSelectMovie(m);
                      }}
                      className="flex items-center gap-3 rounded-xl border border-white/10 bg-black/40 p-2 text-left hover:border-rose-500/40 transition-colors"
                    >
                      <img
                        src={m.poster}
                        alt={m.title}
                        referrerPolicy="no-referrer"
                        className="h-12 w-9 rounded object-cover shrink-0"
                      />
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-white truncate">{m.title}</p>
                        <p className="text-[11px] text-zinc-400">{m.year} · {m.language}</p>
                      </div>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-zinc-500">Tap the heart icon on any movie to save it here.</p>
              )}
            </div>

            {/* Watch History */}
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold text-zinc-300 mb-2.5">
                <History className="h-4 w-4 text-amber-400" />
                <span>Recent Watch History ({user.watchHistory.length})</span>
              </div>
              {user.watchHistory.length > 0 ? (
                <div className="space-y-2 max-h-40 overflow-y-auto pr-1">
                  {user.watchHistory.slice(0, 6).map((h, idx) => (
                    <div
                      key={`${h.movieId}_${idx}`}
                      className="flex items-center justify-between gap-3 rounded-xl border border-white/10 bg-black/40 px-3 py-2 text-xs"
                    >
                      <span className="font-medium text-white truncate">{h.title}</span>
                      <span className="font-mono text-zinc-400 shrink-0">{h.quality}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-zinc-500">Movies you stream will appear here automatically.</p>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
