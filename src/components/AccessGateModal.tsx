/**
 * AccessGateModal: Enforces 12-hour shortlink verification (with How-To-Verify video)
 * OR direct Premium Plan purchase via UPI/QR + Telegram/WhatsApp payment proof submission.
 */

import React, { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Crown,
  ExternalLink,
  KeyRound,
  Loader2,
  MessageCircle,
  PlayCircle,
  QrCode,
  RefreshCw,
  Send,
  ShieldCheck,
  Smartphone,
  Sparkles,
  X,
} from 'lucide-react';
import { apiFetch } from '../lib/api';
import { buildUpiPayUri, generateQrFromUri, generateUpiQrDataUrl, normalizeQrImageUrl } from '../lib/qr';
import { PREMIUM_PLANS, PremiumPlan, PublicRuntimeConfig, UserProfile } from '../types/movie';

interface AccessGateModalProps {
  config: PublicRuntimeConfig;
  user: UserProfile | null;
  initialView?: 'gate' | 'premium';
  expiredNotice?: boolean;
  earlyAccessTitle?: string;
  earlyAccessRemaining?: string;
  onClose: () => void;
  onUserUpdated: (userKey: string) => Promise<void> | void;
}

const PREMIUM_HIGHLIGHTS = [
  'Instant Watch & Download on all brand-new uploads (no 2-day wait)',
  'Priority high-speed 4K & 1080p Koyeb stream + direct DL',
  'Direct quality-wise Telegram Bot file delivery',
  'Priority movie requests & multi-device watchlist sync',
];

function getYouTubeEmbedUrl(url: string): string | null {
  try {
    const u = new URL(url);
    if (u.hostname.includes('youtu.be')) {
      const id = u.pathname.replace('/', '').trim();
      return id ? `https://www.youtube.com/embed/${id}` : null;
    }
    if (u.hostname.includes('youtube.com')) {
      const v = u.searchParams.get('v');
      if (v) return `https://www.youtube.com/embed/${v}`;
      if (u.pathname.includes('/embed/')) return url;
    }
    return null;
  } catch {
    return null;
  }
}

export const AccessGateModal: React.FC<AccessGateModalProps> = ({
  config,
  user,
  initialView = 'gate',
  expiredNotice = false,
  earlyAccessTitle,
  earlyAccessRemaining,
  onClose,
  onUserUpdated,
}) => {
  const showVerifyOption = Boolean(config.verificationEnabled) && !earlyAccessTitle;
  const showPremiumOption = config.premiumEnabled !== false;
  const [tab, setTab] = useState<'gate' | 'premium'>(
    !showPremiumOption ? 'gate' : showVerifyOption ? initialView : 'premium'
  );
  const [selectedPlan, setSelectedPlan] = useState<PremiumPlan | null>(null);
  const [showHowToVideo, setShowHowToVideo] = useState(false);

  useEffect(() => {
    if (!showPremiumOption) {
      setTab('gate');
    } else if (!showVerifyOption) {
      setTab('premium');
    } else {
      setTab(initialView);
    }
  }, [showPremiumOption, showVerifyOption, initialView]);

  // Shortlink Verification State
  const [creatingShortlink, setCreatingShortlink] = useState(false);
  const [verifyError, setVerifyError] = useState('');

  // UPI Checkout State
  const [qrDataUrl, setQrDataUrl] = useState('');
  const [customQrDataUrl, setCustomQrDataUrl] = useState('');
  const [customQrStatus, setCustomQrStatus] = useState<'idle' | 'loading' | 'loaded' | 'error'>('idle');
  const [copiedUpi, setCopiedUpi] = useState(false);
  const [payerName, setPayerName] = useState(user?.name || '');
  const [payerEmail, setPayerEmail] = useState(user?.email || '');
  const [utr, setUtr] = useState('');

  useEffect(() => {
    if (user?.name) setPayerName((prev) => prev || user.name);
    if (user?.email) setPayerEmail((prev) => prev || user.email);
  }, [user?.name, user?.email]);
  const [submittingProof, setSubmittingProof] = useState(false);
  const [checkingStatus, setCheckingStatus] = useState(false);
  const [submittedUserKey, setSubmittedUserKey] = useState('');
  const [proofResult, setProofResult] = useState<{ ok: boolean; text: string } | null>(null);

  const rawPaymentQr = String(config.paymentQrImageUrl || '').trim();
  const normalizedCustomQr = normalizeQrImageUrl(rawPaymentQr);

  useEffect(() => {
    let cancelled = false;
    if (!rawPaymentQr) {
      setCustomQrDataUrl('');
      setCustomQrStatus('idle');
      return;
    }
    if (/^upi:\/\//i.test(rawPaymentQr)) {
      setCustomQrStatus('loading');
      generateQrFromUri(rawPaymentQr)
        .then((dataUrl) => {
          if (cancelled) return;
          if (dataUrl) {
            setCustomQrDataUrl(dataUrl);
            setCustomQrStatus('loaded');
          } else {
            setCustomQrStatus('error');
          }
        })
        .catch(() => {
          if (!cancelled) setCustomQrStatus('error');
        });
      return () => {
        cancelled = true;
      };
    }
    if (!normalizedCustomQr) {
      setCustomQrDataUrl('');
      setCustomQrStatus('error');
      return;
    }
    setCustomQrDataUrl('');
    setCustomQrStatus('loading');
    const img = new Image();
    img.referrerPolicy = 'no-referrer';
    img.onload = () => {
      if (!cancelled) setCustomQrStatus('loaded');
    };
    img.onerror = () => {
      if (!cancelled) setCustomQrStatus('error');
    };
    img.src = normalizedCustomQr;
    return () => {
      cancelled = true;
      img.onload = null;
      img.onerror = null;
    };
  }, [rawPaymentQr, normalizedCustomQr, selectedPlan?.id]);

  // Always generate a local UPI QR data URL for selected plan as guaranteed fallback
  useEffect(() => {
    let cancelled = false;
    if (!selectedPlan || !config.upiId) {
      setQrDataUrl('');
      return;
    }
    generateUpiQrDataUrl(config.upiId, selectedPlan.price, `HOT IN HOT VIDEO ${selectedPlan.label}`)
      .then((url) => {
        if (!cancelled) setQrDataUrl(url);
      })
      .catch(() => {
        if (!cancelled) setQrDataUrl('');
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPlan, config.upiId]);

  const handleStartVerification = async () => {
    setCreatingShortlink(true);
    setVerifyError('');

    const requestShortlink = async () => {
      const res = await apiFetch('/api/verify/create', { method: 'POST' });
      const rawText = await res.text();
      let data: { ok?: boolean; shortUrl?: string; message?: string } = {};
      try {
        data = JSON.parse(rawText) as { ok?: boolean; shortUrl?: string; message?: string };
      } catch {
        data = {};
      }
      return { res, data };
    };

    try {
      let attempt = await requestShortlink();
      if (!attempt.res.ok && attempt.res.status >= 502 && !attempt.data.message) {
        await new Promise((r) => setTimeout(r, 1200));
        attempt = await requestShortlink();
      }

      const { res, data } = attempt;
      if (
        res.ok &&
        data.ok &&
        typeof data.shortUrl === 'string' &&
        data.shortUrl.startsWith('http') &&
        !data.shortUrl.includes('/verify-success')
      ) {
        window.location.assign(data.shortUrl);
      } else {
        setVerifyError(
          data.message ||
            `Unable to generate shortlink (HTTP ${res.status}). Please try again or unlock via Premium.`
        );
      }
    } catch {
      try {
        await new Promise((r) => setTimeout(r, 1200));
        const retry = await requestShortlink();
        if (
          retry.res.ok &&
          retry.data.ok &&
          typeof retry.data.shortUrl === 'string' &&
          retry.data.shortUrl.startsWith('http') &&
          !retry.data.shortUrl.includes('/verify-success')
        ) {
          window.location.assign(retry.data.shortUrl);
          return;
        }
        setVerifyError(
          retry.data.message || 'Verification server is temporarily busy. Please retry or use Premium.'
        );
      } catch {
        setVerifyError('Unable to reach the verification server. Please retry in a few seconds.');
      }
    } finally {
      setCreatingShortlink(false);
    }
  };

  const handleCopyUpi = async () => {
    if (!config.upiId) return;
    try {
      await navigator.clipboard.writeText(config.upiId);
      setCopiedUpi(true);
      setTimeout(() => setCopiedUpi(false), 2000);
    } catch {
      // Ignore clipboard errors
    }
  };

  const handleConfirmPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPlan) return;
    if (!payerName.trim() || !payerEmail.trim()) {
      setProofResult({ ok: false, text: 'Please enter both your Name and Email.' });
      return;
    }

    setSubmittingProof(true);
    setProofResult(null);
    try {
      const resolvedKey = user?.userKey || payerEmail.trim() || payerName.trim();
      const res = await apiFetch('/api/premium/request', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: payerName.trim(),
          email: payerEmail.trim(),
          userKey: resolvedKey,
          planLabel: selectedPlan.label,
          days: selectedPlan.days,
          amount: selectedPlan.price,
          utr: utr.trim(),
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        if (data.userKey) {
          setSubmittedUserKey(data.userKey);
          await onUserUpdated(data.userKey);
        }
        setProofResult({
          ok: true,
          text: `Payment request sent to Admin! Once approved, Premium activates automatically in your Member Profile (${payerEmail.trim()}).`,
        });
      } else {
        setProofResult({ ok: false, text: data.message || 'Failed to submit payment confirmation.' });
      }
    } catch {
      setProofResult({ ok: false, text: 'Network error while notifying admin.' });
    } finally {
      setSubmittingProof(false);
    }
  };

  const handleRefreshActivation = async () => {
    const key = submittedUserKey || user?.userKey || payerEmail.trim() || payerName.trim();
    if (!key) return;
    setCheckingStatus(true);
    try {
      await onUserUpdated(key);
    } finally {
      setCheckingStatus(false);
    }
  };

  const buildProofMessage = () => {
    if (!selectedPlan) return '';
    return [
      `Hello Admin, I have paid ₹${selectedPlan.price} for HOT IN HOT VIDEO (${selectedPlan.label} - ${selectedPlan.days} Days).`,
      payerName ? `Name: ${payerName}` : '',
      payerEmail ? `Email: ${payerEmail}` : '',
      utr ? `UTR/Ref: ${utr}` : '',
      'Please activate my Premium access!',
    ]
      .filter(Boolean)
      .join('\n');
  };

  const whatsappHref =
    config.adminWhatsappNumber && selectedPlan
      ? `https://wa.me/${config.adminWhatsappNumber}?text=${encodeURIComponent(buildProofMessage())}`
      : '';
  const telegramHref =
    config.adminTelegramUsername && selectedPlan
      ? `https://t.me/${config.adminTelegramUsername}?text=${encodeURIComponent(buildProofMessage())}`
      : '';

  const ytEmbed = config.howToVerifyVideoUrl ? getYouTubeEmbedUrl(config.howToVerifyVideoUrl) : null;
  const resolvedCustomSrc =
    customQrStatus === 'loaded' ? customQrDataUrl || normalizedCustomQr : '';
  const qrSource = resolvedCustomSrc || qrDataUrl;
  const isAsyncQrLoading = customQrStatus === 'loading' && !qrSource;
  const upiPayUri = selectedPlan
    ? buildUpiPayUri(config.upiId, selectedPlan.price, `HOT IN HOT VIDEO ${selectedPlan.label}`)
    : '';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 backdrop-blur-md p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-label="Verification and Premium Plans"
    >
      <div className="relative my-auto w-full max-w-3xl rounded-2xl border border-white/10 bg-[#0d0e14] p-6 sm:p-8 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          aria-label="Close modal"
          className="absolute right-4 top-4 rounded-lg p-2 text-zinc-400 hover:bg-white/10 hover:text-white transition-colors"
        >
          <X className="h-5 w-5" />
        </button>

        {/* Sub-view: How to Verify Tutorial Modal */}
        {showHowToVideo ? (
          <div>
            <button
              type="button"
              onClick={() => setShowHowToVideo(false)}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-zinc-300 hover:text-white mb-4"
            >
              <ArrowLeft className="h-4 w-4" />
              Back to Verification
            </button>
            <h2 className="font-display text-xl font-bold text-white mb-3">
              How to Verify (Step-by-Step Video)
            </h2>
            {config.howToVerifyVideoUrl ? (
              ytEmbed ? (
                <div className="aspect-video w-full overflow-hidden rounded-xl border border-white/10 bg-black">
                  <iframe
                    src={ytEmbed}
                    title="How to Verify Tutorial"
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                    allowFullScreen
                    className="h-full w-full"
                  />
                </div>
              ) : /\.(mp4|webm|ogg)(\?|$)/i.test(config.howToVerifyVideoUrl) ? (
                <video
                  src={config.howToVerifyVideoUrl}
                  controls
                  autoPlay
                  className="aspect-video w-full rounded-xl border border-white/10 bg-black"
                />
              ) : (
                <div className="rounded-xl border border-white/10 bg-black/40 p-6 text-center">
                  <p className="text-sm text-zinc-300 mb-4">
                    Watch the step-by-step verification guide using the button below.
                  </p>
                  <a
                    href={config.howToVerifyVideoUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-rose-500 transition-colors"
                  >
                    Open Verification Guide
                    <ExternalLink className="h-4 w-4" />
                  </a>
                </div>
              )
            ) : (
              <div className="rounded-xl border border-white/10 bg-black/40 p-6 text-sm text-zinc-300 leading-relaxed">
                Click <strong>Verify Now (12 Hours Free)</strong>, complete the shortlink steps, and you will automatically return to HOT IN HOT VIDEO with 12 hours of unlimited streaming and downloads unlocked.
              </div>
            )}
          </div>
        ) : selectedPlan ? (
          /* Sub-view: QR Payment & Instant Activation Confirmation */
          <div>
            <button
              type="button"
              onClick={() => {
                setSelectedPlan(null);
                setProofResult(null);
              }}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-zinc-300 hover:text-white mb-4"
            >
              <ArrowLeft className="h-4 w-4" />
              Choose Another Plan
            </button>

            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-4">
              <div>
                <h2 className="font-display text-xl sm:text-2xl font-bold text-white">
                  {selectedPlan.label} — ₹{selectedPlan.price}
                </h2>
                <p className="text-xs sm:text-sm text-zinc-400">
                  {selectedPlan.durationLabel} · Direct Ad-Free 4K Watch &amp; Fast Download
                </p>
              </div>
            </div>

            <div className="mt-5 grid grid-cols-1 md:grid-cols-12 gap-6 items-start">
              {/* Left: QR Code */}
              <div className="md:col-span-5 flex flex-col items-center rounded-xl border border-white/10 bg-black/40 p-5 text-center">
                <div className="relative flex h-44 w-44 items-center justify-center overflow-hidden rounded-xl bg-white p-2">
                  {isAsyncQrLoading ? (
                    <div className="flex flex-col items-center text-zinc-600">
                      <Loader2 className="h-8 w-8 animate-spin mb-1.5 text-rose-600" />
                      <span className="text-xs font-medium">Loading QR...</span>
                    </div>
                  ) : qrSource ? (
                    <>
                      <img
                        key={qrSource}
                        src={qrSource}
                        alt="UPI Payment QR Code"
                        referrerPolicy="no-referrer"
                        onError={() => {
                          if (resolvedCustomSrc) {
                            setCustomQrStatus('error');
                          }
                        }}
                        className="h-full w-full object-contain transition-opacity duration-200"
                      />
                      {customQrStatus === 'loading' && (
                        <span
                          aria-label="Refreshing QR image"
                          className="absolute right-1.5 top-1.5 rounded-full bg-white/90 p-1 shadow"
                        >
                          <Loader2 className="h-3.5 w-3.5 animate-spin text-rose-600" />
                        </span>
                      )}
                    </>
                  ) : (
                    <div className="flex flex-col items-center text-zinc-700">
                      <QrCode className="h-12 w-12 mb-1" />
                      <span className="text-xs font-medium">Set UPI_ID in Env</span>
                    </div>
                  )}
                </div>

                <p className="mt-3 text-xs text-zinc-400">
                  Scan &amp; Pay <strong className="text-white font-mono">₹{selectedPlan.price}</strong> via any UPI App
                </p>

                {config.upiId && (
                  <div className="mt-3 flex items-center gap-2 w-full justify-center">
                    <code className="rounded-lg border border-white/10 bg-white/5 px-2.5 py-1.5 font-mono text-xs text-amber-300 truncate max-w-[160px]">
                      {config.upiId}
                    </code>
                    <button
                      type="button"
                      onClick={handleCopyUpi}
                      className="inline-flex items-center gap-1 rounded-lg bg-white/10 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-white/15 transition-colors whitespace-nowrap"
                    >
                      {copiedUpi ? <Check className="h-3.5 w-3.5 text-amber-400" /> : <Copy className="h-3.5 w-3.5" />}
                      {copiedUpi ? 'Copied' : 'Copy'}
                    </button>
                  </div>
                )}

                {upiPayUri && (
                  <a
                    href={upiPayUri}
                    className="mt-3 w-full inline-flex items-center justify-center gap-1.5 rounded-xl border border-amber-500/35 bg-amber-500/15 px-3.5 py-2 text-xs font-semibold text-amber-300 hover:bg-amber-500/25 transition-colors"
                  >
                    <Smartphone className="h-3.5 w-3.5" />
                    Pay ₹{selectedPlan.price} via UPI App
                  </a>
                )}
              </div>

              {/* Right: Confirmation Form & WhatsApp/Telegram Proof */}
              <form onSubmit={handleConfirmPayment} className="md:col-span-7 space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-zinc-300 mb-1">
                      Your Name
                    </label>
                    <input
                      type="text"
                      value={payerName}
                      onChange={(e) => setPayerName(e.target.value)}
                      placeholder="Rahul Sharma"
                      required
                      className="w-full rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-amber-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-zinc-300 mb-1">
                      Email Address
                    </label>
                    <input
                      type="email"
                      value={payerEmail}
                      onChange={(e) => setPayerEmail(e.target.value)}
                      placeholder="you@example.com"
                      required
                      className="w-full rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-amber-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-zinc-300 mb-1">
                    UTR / Transaction ID
                  </label>
                  <input
                    type="text"
                    value={utr}
                    onChange={(e) => setUtr(e.target.value)}
                    placeholder="12-digit UPI Ref / UTR"
                    className="w-full rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 font-mono text-sm text-white placeholder-zinc-500 focus:border-amber-500 focus:outline-none"
                  />
                </div>

                {proofResult && (
                  <div className="space-y-2">
                    <p
                      className={`text-xs font-medium leading-relaxed ${
                        proofResult.ok ? 'text-amber-300' : 'text-rose-400'
                      }`}
                    >
                      {proofResult.text}
                    </p>
                    {proofResult.ok && (
                      <button
                        type="button"
                        onClick={handleRefreshActivation}
                        disabled={checkingStatus}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-xs font-semibold text-amber-300 hover:bg-amber-500/20 disabled:opacity-60"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 ${checkingStatus ? 'animate-spin' : ''}`} />
                        {checkingStatus ? 'Checking...' : 'Check Activation Status'}
                      </button>
                    )}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={submittingProof}
                  className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-amber-500 px-5 py-3 text-sm font-bold text-zinc-950 hover:bg-amber-400 disabled:opacity-60 transition-colors"
                >
                  <Send className="h-4 w-4" />
                  {submittingProof ? 'Notifying Admin...' : 'Confirm Payment & Notify Admin'}
                </button>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                  {whatsappHref && (
                    <a
                      href={whatsappHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-white/10 transition-colors whitespace-nowrap"
                    >
                      <MessageCircle className="h-3.5 w-3.5 text-amber-400" />
                      Send Proof on WhatsApp
                    </a>
                  )}
                  {telegramHref && (
                    <a
                      href={telegramHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-white/10 transition-colors whitespace-nowrap"
                    >
                      <Send className="h-3.5 w-3.5 text-rose-400" />
                      Send Proof on Telegram
                    </a>
                  )}
                </div>
              </form>
            </div>
          </div>
        ) : (
          /* Main View: Option A (12-Hour Free Verification if enabled) + Option B (Premium Plans & Features) */
          <div>
            <div className="pr-8">
              {expiredNotice && (
                <p className="mb-2 text-xs font-semibold text-amber-400">
                  Your previous Premium or 12-hour pass has expired. Please renew below.
                </p>
              )}
              <h2 className="font-display text-xl sm:text-2xl font-bold text-white">
                {earlyAccessTitle
                  ? 'VIP Early Access — Unlock All New Uploads'
                  : showVerifyOption
                  ? 'Unlock High-Speed Streaming & Downloads'
                  : 'Upgrade to VIP Premium'}
              </h2>
              <p className="mt-1 text-xs sm:text-sm text-zinc-400">
                {earlyAccessTitle ? (
                  <>
                    <strong className="text-zinc-200">{earlyAccessTitle}</strong> abhi nayi upload hai!{' '}
                    <strong className="text-amber-300">{config.freeDelayDays ?? 2} din baad</strong> aapko is file ka free access milega
                    {earlyAccessRemaining ? ` (${earlyAccessRemaining} baaki)` : ''}, ya abhi <strong className="text-zinc-200">Premium buy karlo</strong> turant Watch &amp; Download karne ke liye!
                  </>
                ) : showVerifyOption && showPremiumOption ? (
                  'Choose free 12-hour shortlink verification or upgrade to instant ad-free Premium.'
                ) : !showPremiumOption ? (
                  'Complete quick 12-hour free verification to Watch & Download all movies.'
                ) : (
                  `${config.freeDelayDays ?? 2} din baad aapko har nayi file ka free access milega — ya abhi Premium buy karlo sabhi new files turant Watch & Download karne ke liye!`
                )}
              </p>
            </div>

            {showVerifyOption && showPremiumOption && (
              <div className="mt-5 inline-flex rounded-xl border border-white/10 bg-black/50 p-1">
                <button
                  type="button"
                  onClick={() => setTab('gate')}
                  className={`rounded-lg px-4 py-2 text-xs font-semibold transition-colors whitespace-nowrap ${
                    tab === 'gate' ? 'bg-rose-600 text-white' : 'text-zinc-400 hover:text-white'
                  }`}
                >
                  Free 12-Hour Verify
                </button>
                <button
                  type="button"
                  onClick={() => setTab('premium')}
                  className={`rounded-lg px-4 py-2 text-xs font-semibold transition-colors whitespace-nowrap ${
                    tab === 'premium' ? 'bg-amber-500 text-zinc-950' : 'text-zinc-400 hover:text-white'
                  }`}
                >
                  Buy Premium Plans
                </button>
              </div>
            )}

            <div className="mt-5 grid grid-cols-1 lg:grid-cols-12 gap-5">
              {/* Option A: Free 12-Hour Access (only when /verifyon is active and movie is >=2 days old) */}
              {showVerifyOption && (
                <div
                  className={`${showPremiumOption ? 'lg:col-span-5' : 'lg:col-span-12'} rounded-xl border p-5 flex flex-col justify-between ${
                    tab === 'gate'
                      ? 'border-rose-500/40 bg-rose-500/5'
                      : 'border-white/10 bg-black/30'
                  }`}
                >
                  <div>
                    <div className="flex items-center gap-2 text-rose-400">
                      <ShieldCheck className="h-5 w-5" />
                      <span className="text-xs font-bold tracking-wide">Option A · Free Access</span>
                    </div>
                    <h3 className="mt-2.5 font-display text-lg font-bold text-white">
                      Free 12-Hour Access
                    </h3>
                    <p className="mt-2 text-xs sm:text-sm text-zinc-300 leading-relaxed">
                      Pehle 12 hours ke liye ek baar verify karo, uske baad 12 ghante tak sabhi movies free Watch &amp; Download karo!
                    </p>
                  </div>

                  <div className="mt-5 space-y-2.5">
                    {verifyError && <p className="text-xs text-rose-400 leading-relaxed">{verifyError}</p>}
                    <button
                      type="button"
                      onClick={handleStartVerification}
                      disabled={creatingShortlink}
                      className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-3 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-60 transition-colors"
                    >
                      <KeyRound className="h-4 w-4" />
                      {creatingShortlink ? 'Preparing Link...' : 'Verify Now (12 Hours Free)'}
                    </button>

                    <button
                      type="button"
                      onClick={() => setShowHowToVideo(true)}
                      className="w-full inline-flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/5 px-4 py-2.5 text-xs font-semibold text-zinc-200 hover:bg-white/10 transition-colors"
                    >
                      <PlayCircle className="h-4 w-4 text-amber-400" />
                      How to Verify (Watch Video)
                    </button>
                  </div>
                </div>
              )}

              {/* Option B: Buy Premium Plan + Feature Perks */}
              {showPremiumOption && (
                <div
                  className={`${showVerifyOption ? 'lg:col-span-7' : 'lg:col-span-12'} rounded-xl border p-5 ${
                    tab === 'premium' || !showVerifyOption
                      ? 'border-amber-500/40 bg-amber-500/5'
                      : 'border-white/10 bg-black/30'
                  }`}
                >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-amber-400">
                    <Crown className="h-5 w-5" />
                    <span className="text-xs font-bold tracking-wide">
                      {showVerifyOption ? 'Option B · VIP Premium Features' : 'VIP Premium Membership'}
                    </span>
                  </div>
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-300">
                    <Sparkles className="h-3.5 w-3.5" />
                    Instant Activation
                  </span>
                </div>
                <h3 className="mt-2 font-display text-lg font-bold text-white">
                  Unlock All New Uploads Immediately
                </h3>

                <ul className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs text-zinc-300">
                  {PREMIUM_HIGHLIGHTS.map((perk) => (
                    <li key={perk} className="flex items-start gap-1.5">
                      <CheckCircle2 className="h-3.5 w-3.5 text-amber-400 shrink-0 mt-0.5" />
                      <span>{perk}</span>
                    </li>
                  ))}
                </ul>

                <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {PREMIUM_PLANS.map((plan) => (
                    <button
                      key={plan.id}
                      type="button"
                      onClick={() => setSelectedPlan(plan)}
                      className="group flex flex-col items-start justify-between rounded-xl border border-white/10 bg-[#12141c] p-4 text-left hover:border-amber-500/60 hover:bg-[#171924] transition-all"
                    >
                      <div className="flex w-full items-center justify-between gap-2">
                        <span className="font-display text-sm font-bold text-white group-hover:text-amber-300">
                          {plan.label}
                        </span>
                        <span className="font-mono text-base font-bold text-amber-400">
                          ₹{plan.price}
                        </span>
                      </div>
                      <div className="mt-1 flex w-full items-center justify-between text-xs text-zinc-400">
                        <span>{plan.durationLabel}</span>
                        {plan.badge && (
                          <span className="text-rose-400 font-semibold">{plan.badge}</span>
                        )}
                      </div>
                      {plan.perks && plan.perks.length > 0 && (
                        <p className="mt-2 text-[11px] text-zinc-400">
                          {plan.perks.join(' · ')}
                        </p>
                      )}
                    </button>
                  ))}
                </div>
              </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
