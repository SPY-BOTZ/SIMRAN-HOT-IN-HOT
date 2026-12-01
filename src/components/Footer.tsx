import React, { useState } from 'react';
import { Crown, ExternalLink, Heart, MessageSquare, Send } from 'lucide-react';
import { apiFetch } from '../lib/api';

interface FooterProps {
  telegramChannelUrl: string;
  feedbackChannelUrl?: string;
  premiumEnabled?: boolean;
  onOpenDonation: () => void;
  onOpenPremium: () => void;
}

export const Footer: React.FC<FooterProps> = ({
  telegramChannelUrl,
  feedbackChannelUrl,
  premiumEnabled = true,
  onOpenDonation,
  onOpenPremium,
}) => {
  const [name, setName] = useState('');
  const [comment, setComment] = useState('');
  const [sending, setSending] = useState(false);
  const [feedbackMsg, setFeedbackMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !comment.trim()) {
      setFeedbackMsg({ ok: false, text: 'Please enter both your name and message.' });
      return;
    }

    setSending(true);
    setFeedbackMsg(null);
    try {
      const res = await apiFetch('/api/comment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name.trim(),
          comment: comment.trim(),
          source: 'footer_contact',
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        setFeedbackMsg({ ok: true, text: 'Comment forwarded to our Telegram Feedback Channel & Admin!' });
        setName('');
        setComment('');
      } else {
        setFeedbackMsg({ ok: false, text: data.message || 'Could not submit comment.' });
      }
    } catch {
      setFeedbackMsg({ ok: false, text: 'Network error while sending comment.' });
    } finally {
      setSending(false);
    }
  };

  return (
    <footer className="mt-16 border-t border-white/10 bg-[#07080c]">
      <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10">
          {/* Brand & Channels */}
          <div className="lg:col-span-5 space-y-4">
            <h2 className="font-display text-xl font-bold tracking-tight text-white">
              SPY MOVIE BOTZ
            </h2>
            <p className="text-sm text-zinc-400 leading-relaxed max-w-md">
              Ultra-fast responsive streaming and download portal synced live with our Telegram storage index and Firebase catalog.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-1">
              <a
                href={telegramChannelUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 hover:text-white transition-colors"
              >
                Join Telegram Channel
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
              {feedbackChannelUrl && (
                <a
                  href={feedbackChannelUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20 transition-colors"
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  Feedback Channel
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
              <button
                type="button"
                onClick={onOpenDonation}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2 text-xs font-semibold text-rose-300 hover:bg-rose-500/20 transition-colors"
              >
                <Heart className="h-3.5 w-3.5" />
                Support / Donate
              </button>
              {premiumEnabled && (
                <button
                  type="button"
                  onClick={onOpenPremium}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2 text-xs font-semibold text-amber-300 hover:bg-amber-500/20 transition-colors"
                >
                  <Crown className="h-3.5 w-3.5" />
                  Premium Plans
                </button>
              )}
            </div>
          </div>

          {/* Direct Comment / Movie Request Box */}
          <div className="lg:col-span-7">
            <div className="rounded-2xl border border-white/10 bg-[#0d0e14] p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="font-display text-base font-bold text-white">
                    Contact &amp; Movie Requests
                  </h3>
                  <p className="mt-1 text-xs text-zinc-400">
                    Messages submitted here are forwarded straight to our Feedback Channel &amp; Admin on Telegram.
                  </p>
                </div>
                {feedbackChannelUrl && (
                  <a
                    href={feedbackChannelUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-semibold text-zinc-200 hover:bg-white/10 transition-colors"
                  >
                    Open Feedback Channel
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>

              <form onSubmit={handleSubmit} className="mt-4 space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <input
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Your Name"
                    maxLength={80}
                    className="sm:col-span-1 rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none"
                  />
                  <input
                    type="text"
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    placeholder="Request a movie or send feedback..."
                    maxLength={1200}
                    className="sm:col-span-2 rounded-xl border border-white/10 bg-black/50 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-rose-500 focus:outline-none"
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  {feedbackMsg ? (
                    <span
                      className={`text-xs font-medium ${
                        feedbackMsg.ok ? 'text-amber-300' : 'text-rose-400'
                      }`}
                    >
                      {feedbackMsg.text}
                    </span>
                  ) : (
                    <span />
                  )}

                  <button
                    type="submit"
                    disabled={sending}
                    className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-5 py-2.5 text-xs sm:text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-60 transition-colors"
                  >
                    <Send className="h-3.5 w-3.5" />
                    {sending ? 'Sending...' : 'Send Comment'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>

        <div className="mt-10 border-t border-white/10 pt-6 flex flex-col sm:flex-row items-center justify-between gap-2 text-xs text-zinc-500">
          <span>© {new Date().getFullYear()} SPY MOVIE BOTZ. All rights reserved.</span>
          <span>Powered by Telegram Auto-Index &amp; Firebase Realtime Database</span>
        </div>
      </div>
    </footer>
  );
};
