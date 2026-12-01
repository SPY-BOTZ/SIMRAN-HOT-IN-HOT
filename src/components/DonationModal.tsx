import React, { useEffect, useState } from 'react';
import { Check, Copy, ExternalLink, Heart, Loader2, QrCode, Send, Smartphone, X } from 'lucide-react';
import { apiFetch } from '../lib/api';
import { buildUpiPayUri, generateQrFromUri, generateUpiQrDataUrl, normalizeQrImageUrl } from '../lib/qr';

interface DonationModalProps {
  upiId: string;
  paymentQrImageUrl: string;
  feedbackChannelUrl?: string;
  onClose: () => void;
}

type AsyncQrStatus = 'idle' | 'loading' | 'loaded' | 'error';

export const DonationModal: React.FC<DonationModalProps> = ({
  upiId,
  paymentQrImageUrl,
  feedbackChannelUrl,
  onClose,
}) => {
  const [qrDataUrl, setQrDataUrl] = useState<string>('');
  const [customQrDataUrl, setCustomQrDataUrl] = useState<string>('');
  const [customQrStatus, setCustomQrStatus] = useState<AsyncQrStatus>('idle');
  const [copiedUpi, setCopiedUpi] = useState(false);
  const [name, setName] = useState('');
  const [comment, setComment] = useState('');
  const [sending, setSending] = useState(false);
  const [statusMessage, setStatusMessage] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const rawPaymentQr = String(paymentQrImageUrl || '').trim();
  const normalizedCustomQr = normalizeQrImageUrl(rawPaymentQr);

  // Asynchronously preload paymentQrImageUrl (or encode if it is a upi:// URI)
  // so async config updates and slow external images render cleanly without broken icons.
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
      if (!cancelled) {
        setCustomQrStatus('loaded');
      }
    };
    img.onerror = () => {
      if (!cancelled) {
        setCustomQrStatus('error');
      }
    };
    img.src = normalizedCustomQr;

    return () => {
      cancelled = true;
      img.onload = null;
      img.onerror = null;
    };
  }, [rawPaymentQr, normalizedCustomQr]);

  // Always generate a reliable local UPI QR data URL whenever upiId is available
  useEffect(() => {
    let cancelled = false;
    if (!upiId) {
      setQrDataUrl('');
      return;
    }
    generateUpiQrDataUrl(upiId, undefined, 'Support SPY MOVIE BOTZ')
      .then((url) => {
        if (!cancelled) setQrDataUrl(url);
      })
      .catch(() => {
        if (!cancelled) setQrDataUrl('');
      });
    return () => {
      cancelled = true;
    };
  }, [upiId]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const handleCopyUpi = async () => {
    if (!upiId) return;
    try {
      await navigator.clipboard.writeText(upiId);
      setCopiedUpi(true);
      setTimeout(() => setCopiedUpi(false), 2000);
    } catch {
      // Ignore clipboard errors
    }
  };

  const handleCommentSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !comment.trim()) {
      setStatusMessage({ type: 'err', text: 'Please enter your name and comment.' });
      return;
    }

    setSending(true);
    setStatusMessage(null);
    try {
      const res = await apiFetch('/api/comment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name.trim(),
          comment: comment.trim(),
          source: 'donation_popup',
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        setStatusMessage({ type: 'ok', text: 'Comment sent directly to our Telegram Feedback Channel & Admin!' });
        setName('');
        setComment('');
      } else {
        setStatusMessage({ type: 'err', text: data.message || 'Could not send comment.' });
      }
    } catch {
      setStatusMessage({ type: 'err', text: 'Network error while sending comment.' });
    } finally {
      setSending(false);
    }
  };

  const resolvedCustomSrc =
    customQrStatus === 'loaded' ? customQrDataUrl || normalizedCustomQr : '';
  const qrSource = resolvedCustomSrc || qrDataUrl;
  const isAsyncLoading = customQrStatus === 'loading' && !qrSource;
  const upiPayUri = buildUpiPayUri(upiId, undefined, 'Support SPY MOVIE BOTZ') || (/^upi:\/\//i.test(rawPaymentQr) ? rawPaymentQr : '');

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-3 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-labelledby="donation-popup-title"
    >
      <div className="relative my-auto w-full max-w-sm rounded-2xl border border-white/10 bg-[#0d0e14] p-4 shadow-2xl">
        <button
          type="button"
          onClick={onClose}
          aria-label="Skip and continue to site"
          className="absolute right-3 top-3 rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white transition-colors"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-2.5 pr-7">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-rose-500/15 border border-rose-500/30 text-rose-400">
            <Heart className="h-4 w-4 fill-rose-500/40" />
          </div>
          <div>
            <h2 id="donation-popup-title" className="font-display text-sm sm:text-base font-bold text-white leading-snug">
              Donations kardo garib ka bhala ho jayega ❤️
            </h2>
            <p className="text-[11px] text-zinc-400 leading-tight mt-0.5">
              Keeps high-speed streaming servers alive 24/7.
            </p>
          </div>
        </div>

        {/* Compact QR Code + UPI ID section */}
        <div className="mt-3 flex items-center gap-3 rounded-xl border border-white/10 bg-black/40 p-2.5">
          <div className="relative flex h-24 w-24 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-white p-1.5">
            {isAsyncLoading ? (
              <div className="flex flex-col items-center justify-center text-zinc-600 text-center px-1">
                <Loader2 className="h-5 w-5 animate-spin mb-1 text-rose-600" />
                <span className="text-[10px] font-medium">Loading...</span>
              </div>
            ) : qrSource ? (
              <>
                <img
                  key={qrSource}
                  src={qrSource}
                  alt="UPI Donation QR Code"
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
                    className="absolute right-1 top-1 rounded-full bg-white/90 p-0.5 shadow"
                  >
                    <Loader2 className="h-2.5 w-2.5 animate-spin text-rose-600" />
                  </span>
                )}
              </>
            ) : (
              <div className="flex flex-col items-center justify-center text-zinc-700 text-center px-1">
                <QrCode className="h-7 w-7 mb-0.5" />
                <span className="text-[10px] font-medium">Set UPI_ID</span>
              </div>
            )}
          </div>

          <div className="flex-1 min-w-0">
            <p className="text-[11px] font-medium text-zinc-400 truncate">
              PhonePe · GPay · Paytm
            </p>
            <div className="mt-1.5 flex items-center gap-1.5">
              <code className="flex-1 min-w-0 rounded-md border border-white/10 bg-white/5 px-2 py-1 font-mono text-[11px] text-amber-300 truncate">
                {upiId || 'Set UPI_ID'}
              </code>
              {upiId && (
                <button
                  type="button"
                  onClick={handleCopyUpi}
                  className="inline-flex shrink-0 items-center gap-1 rounded-md bg-white/10 px-2 py-1 text-[11px] font-semibold text-white hover:bg-white/15 transition-colors whitespace-nowrap"
                >
                  {copiedUpi ? <Check className="h-3 w-3 text-amber-400" /> : <Copy className="h-3 w-3" />}
                  {copiedUpi ? 'Copied' : 'Copy'}
                </button>
              )}
            </div>
            {upiPayUri && (
              <a
                href={upiPayUri}
                className="mt-2 inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-500/15 border border-amber-500/30 px-2.5 py-1.5 text-[11px] font-semibold text-amber-300 hover:bg-amber-500/25 transition-colors whitespace-nowrap"
              >
                <Smartphone className="h-3.5 w-3.5" />
                Open UPI App to Pay
              </a>
            )}
          </div>
        </div>

        {/* Compact Comment Box forwarded to Telegram Channel */}
        <form onSubmit={handleCommentSubmit} className="mt-3 space-y-2 border-t border-white/10 pt-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-semibold text-zinc-200">
              Send Comment / Request
            </span>
            {feedbackChannelUrl ? (
              <a
                href={feedbackChannelUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-[11px] font-medium text-amber-300 hover:text-amber-200 whitespace-nowrap"
              >
                Feedback Channel
                <ExternalLink className="h-3 w-3" />
              </a>
            ) : (
              <span className="text-[10px] text-zinc-500">Sent to Telegram</span>
            )}
          </div>

          <div className="grid grid-cols-1 gap-1.5">
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Your Name"
              maxLength={80}
              className="w-full rounded-lg border border-white/10 bg-black/50 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none"
            />
            <textarea
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Write feedback or request a movie..."
              rows={2}
              maxLength={1200}
              className="w-full rounded-lg border border-white/10 bg-black/50 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none resize-none"
            />
          </div>

          {statusMessage && (
            <p
              className={`text-[11px] font-medium ${
                statusMessage.type === 'ok' ? 'text-amber-300' : 'text-rose-400'
              }`}
            >
              {statusMessage.text}
            </p>
          )}

          <div className="grid grid-cols-2 gap-2 pt-0.5">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-white/10 bg-white/5 px-3 py-2 text-xs font-medium text-zinc-300 hover:bg-white/10 hover:text-white transition-colors whitespace-nowrap"
            >
              Skip
            </button>
            <button
              type="submit"
              disabled={sending}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-rose-600 px-3 py-2 text-xs font-semibold text-white hover:bg-rose-500 disabled:opacity-60 transition-colors whitespace-nowrap"
            >
              <Send className="h-3.5 w-3.5" />
              {sending ? 'Sending...' : 'Send Comment'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
