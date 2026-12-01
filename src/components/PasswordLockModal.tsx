import React, { useState } from 'react';
import { Check, Copy, ExternalLink, Instagram, Lock, ShieldAlert } from 'lucide-react';
import { apiFetch } from '../lib/api';
import { DEFAULT_FIREBASE_DB_URL } from '../lib/firebase';

interface PasswordLockModalProps {
  telegramChannelUrl: string;
  instagramUrl?: string;
  firebaseDbUrl?: string;
  onUnlocked: (token: string, updatedAt: number) => void;
}

function getSafeHttpUrl(raw?: string): string {
  const val = String(raw || '').trim();
  if (!val) return '';
  try {
    const u = new URL(val);
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.toString() : '';
  } catch {
    return '';
  }
}

export const PasswordLockModal: React.FC<PasswordLockModalProps> = ({
  telegramChannelUrl,
  instagramUrl,
  firebaseDbUrl,
  onUnlocked,
}) => {
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [copiedHelper, setCopiedHelper] = useState(false);
  const [showInstaHint, setShowInstaHint] = useState(false);

  const safeInstaUrl = getSafeHttpUrl(instagramUrl);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const candidate = password.trim();
    if (!candidate) {
      setErrorMsg('Please enter the access password.');
      return;
    }

    setSubmitting(true);
    setErrorMsg('');
    setShowInstaHint(false);
    const savedUserKey = localStorage.getItem('spy_member_user_key') || '';
    const siteOrigin = typeof window !== 'undefined' ? window.location.origin : '';

    try {
      const res = await apiFetch('/api/password/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          password: candidate,
          userKey: savedUserKey,
          origin: siteOrigin,
        }),
      });
      const ct = (res.headers.get('content-type') || '').toLowerCase();
      if (ct.includes('application/json') && res.status !== 503) {
        const data = await res.json();
        if (res.ok && data.valid && data.token) {
          onUnlocked(data.token, Number(data.updatedAt || 0));
          return;
        }
        setErrorMsg(
          data.message || 'Incorrect password. Get the latest password from our Telegram Channel or Instagram.'
        );
        return;
      }

      // Direct Firebase RTDB fallback when backend proxy is unavailable
      const dbUrl = (firebaseDbUrl || DEFAULT_FIREBASE_DB_URL).replace(/\/+$/, '');
      const fbRes = await fetch(`${dbUrl}/settings.json`);
      if (!fbRes.ok) {
        setErrorMsg('Connection error while verifying password. Please try again.');
        return;
      }
      const settings = (await fbRes.json()) as Record<string, unknown> | null;
      const activePass = settings && typeof settings.userPassword === 'string' ? settings.userPassword.trim() : '';
      const updatedAt = Number(settings?.passwordUpdatedAt || 0);
      if (!activePass || candidate === activePass) {
        onUnlocked(`fb_unlock_${updatedAt || Date.now()}`, updatedAt);
      } else {
        setErrorMsg('Incorrect password. Get the latest password from our Telegram Channel or Instagram.');
      }
    } catch {
      setErrorMsg('Connection error while verifying password. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCopyHelper = async () => {
    const textToCopy = password.trim() || telegramChannelUrl;
    try {
      await navigator.clipboard.writeText(textToCopy);
      setCopiedHelper(true);
      setTimeout(() => setCopiedHelper(false), 2000);
    } catch {
      // Ignore clipboard permission errors
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#050507]/95 backdrop-blur-2xl p-4">
      <div className="w-full max-w-md rounded-2xl border border-white/10 bg-[#0d0e14] p-6 sm:p-8 shadow-2xl">
        <div className="flex flex-col items-center text-center">
          <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-xl bg-rose-500/15 border border-rose-500/30 text-rose-400">
            <Lock className="h-6 w-6" />
          </div>
          <h1 className="font-display text-2xl font-bold tracking-tight text-white">
            Site Access Protected
          </h1>
          <p className="mt-2 text-sm text-zinc-400 leading-relaxed">
            Enter the active access password to browse and stream from HOT IN HOT VIDEO.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label htmlFor="site-password" className="block text-xs font-medium text-zinc-400 mb-1.5">
              Access Password
            </label>
            <input
              id="site-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter website password"
              autoFocus
              className="w-full rounded-xl border border-white/10 bg-black/50 px-4 py-3 text-sm text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none focus:ring-1 focus:ring-rose-500"
            />
          </div>

          {errorMsg && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-left">
              <div className="flex items-start gap-2.5 text-xs text-rose-200">
                <ShieldAlert className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" />
                <span>{errorMsg}</span>
              </div>
              <div className="mt-3 flex flex-col gap-2">
                <a
                  href={telegramChannelUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-rose-600 px-3 py-2 text-xs font-semibold text-white hover:bg-rose-500 transition-colors whitespace-nowrap"
                >
                  Join Telegram Channel
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>

                {safeInstaUrl ? (
                  <a
                    href={safeInstaUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 transition-colors whitespace-nowrap"
                  >
                    <Instagram className="h-3.5 w-3.5 text-amber-300" />
                    Follow / Get Password on Instagram
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                ) : (
                  <button
                    type="button"
                    onClick={() => setShowInstaHint((prev) => !prev)}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-2 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 transition-colors whitespace-nowrap"
                  >
                    <Instagram className="h-3.5 w-3.5 text-amber-300" />
                    Follow / Get Password on Instagram
                    <ExternalLink className="h-3.5 w-3.5" />
                  </button>
                )}

                {showInstaHint && !safeInstaUrl && (
                  <p className="rounded-lg border border-amber-500/25 bg-black/40 px-2.5 py-2 text-[11px] text-amber-200/90 leading-relaxed">
                    Instagram link abhi set nahi hai. Admin bot par{' '}
                    <code className="font-mono text-amber-300">/setinsta https://instagram.com/yourpage</code>{' '}
                    bhej kar turant link set kar sakte hain.
                  </p>
                )}

                <button
                  type="button"
                  onClick={handleCopyHelper}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/15 bg-white/5 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-white/10 transition-colors whitespace-nowrap"
                >
                  {copiedHelper ? <Check className="h-3.5 w-3.5 text-amber-400" /> : <Copy className="h-3.5 w-3.5" />}
                  {copiedHelper ? 'Copied' : 'Copy Password'}
                </button>
              </div>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-xl bg-rose-600 px-5 py-3 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-60 transition-colors"
          >
            {submitting ? 'Verifying...' : 'Unlock Website'}
          </button>
        </form>

        <div className="mt-6 pt-5 border-t border-white/10 flex flex-wrap items-center justify-between gap-3">
          <span className="text-xs text-zinc-400">Need today&apos;s password?</span>
          <div className="flex items-center gap-3">
            {safeInstaUrl && (
              <a
                href={safeInstaUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-xs font-semibold text-rose-300 hover:text-rose-200 transition-colors whitespace-nowrap"
              >
                <Instagram className="h-3.5 w-3.5" />
                Instagram
              </a>
            )}
            <a
              href={telegramChannelUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-400 hover:text-amber-300 transition-colors whitespace-nowrap"
            >
              Join Telegram Channel
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        </div>
      </div>
    </div>
  );
};
