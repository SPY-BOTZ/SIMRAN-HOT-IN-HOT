/**
 * MovieDetailModal: Displays complete TMDB Movie/Film Info (IMDb rating, Genre, Country,
 * Original Language, Director, Writer, Language, Quality, Format, Storyline)
 * plus stacked Watch, Direct Download, and Telegram Bot Deep-Link cards per quality.
 */

import React, { useEffect, useState } from 'react';
import { Check, Crown, Download, Film, Globe, Heart, Play, Send, Share2, Star } from 'lucide-react';
import { resolveMediaUrl } from '../lib/api';
import { pickFallbackPoster } from '../lib/firebase';
import { MovieItem, QualityKey } from '../types/movie';

interface MovieDetailModalProps {
  movie: MovieItem;
  botUsername: string;
  liked: boolean;
  isPremium?: boolean;
  premiumEnabled?: boolean;
  isEarlyAccess?: boolean;
  freeUnlockLabel?: string;
  freeDelayDays?: number;
  onOpenPremium?: () => void;
  onToggleLike: (movieId: string) => void;
  onShare?: (movie: MovieItem, quality: QualityKey) => Promise<boolean> | boolean | void;
  onWatch: (movie: MovieItem, quality: QualityKey) => void;
  onDownload: (movie: MovieItem, quality: QualityKey) => void;
  onTelegramDownload: (movie: MovieItem, quality: QualityKey, telegramUrl: string) => void;
  onClose: () => void;
}

export const MovieDetailModal: React.FC<MovieDetailModalProps> = ({
  movie,
  botUsername,
  liked,
  isPremium = false,
  premiumEnabled = true,
  isEarlyAccess = false,
  freeUnlockLabel = '',
  freeDelayDays = 2,
  onOpenPremium,
  onToggleLike,
  onShare,
  onWatch,
  onDownload,
  onTelegramDownload,
  onClose,
}) => {
  const qualities: QualityKey[] =
    movie.availableQualities.length > 0 ? movie.availableQualities : ['HD'];
  const defaultQuality: QualityKey = qualities.includes('1080p')
    ? '1080p'
    : qualities.includes('720p')
    ? '720p'
    : qualities[0];

  const [selectedQuality, setSelectedQuality] = useState<QualityKey>(defaultQuality);
  const [posterErr, setPosterErr] = useState(false);
  const [sharedCopied, setSharedCopied] = useState(false);

  useEffect(() => {
    setPosterErr(false);
    setSharedCopied(false);
  }, [movie.poster, movie.id]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const handleShareClick = async () => {
    if (onShare) {
      const copied = await onShare(movie, selectedQuality);
      if (copied !== false) {
        setSharedCopied(true);
        window.setTimeout(() => setSharedCopied(false), 2200);
      }
      return;
    }
    const variant = movie.variants[selectedQuality] || Object.values(movie.variants)[0];
    const shareUrl = variant?.messageId
      ? `${window.location.origin}/watch/${encodeURIComponent(String(variant.messageId))}`
      : `${window.location.origin}/?movie=${encodeURIComponent(movie.id)}`;
    try {
      if (navigator.share) {
        await navigator.share({
          title: `${movie.title} (${movie.year})`,
          text: `${movie.title} (${movie.year}) [${movie.language}] — Watch & Download`,
          url: shareUrl,
        });
        return;
      }
      await navigator.clipboard?.writeText(shareUrl);
      setSharedCopied(true);
      window.setTimeout(() => setSharedCopied(false), 2200);
    } catch {
      // User cancelled native share sheet or clipboard denied
    }
  };

  const cleanBot = botUsername.replace(/^@/, '').trim();
  const buildTelegramDeepLink = (q: QualityKey) => {
    if (!cleanBot) return '';
    const v = movie.variants[q];
    const firebaseMovieKey = v?.firebaseKey || movie.id;
    return `https://t.me/${cleanBot}?start=dl_${encodeURIComponent(firebaseMovieKey)}_${encodeURIComponent(q)}`;
  };

  const qualityText = qualities.join(' | ');

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 backdrop-blur-md p-3 sm:p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-labelledby="movie-detail-title"
    >
      <div className="relative my-auto w-full max-w-3xl overflow-hidden rounded-2xl border border-white/10 bg-[#0d0e14] shadow-2xl max-h-[92vh] overflow-y-auto">

        {/* Backdrop header */}
        <div className="relative h-44 sm:h-52 w-full overflow-hidden bg-zinc-950">
          <img
            src={resolveMediaUrl(movie.backdrop)}
            alt={movie.title}
            referrerPolicy="no-referrer"
            className="h-full w-full object-cover opacity-60"
          />
          <div className="absolute inset-0 bg-gradient-to-t from-[#0d0e14] via-[#0d0e14]/50 to-transparent" />
        </div>

        <div className="relative -mt-20 px-5 pb-6 sm:px-8 sm:pb-8">
          {/* Header Poster + Headline */}
          <div className="flex flex-col sm:flex-row gap-5 items-start">
            <img
              src={posterErr ? pickFallbackPoster(movie.title) : resolveMediaUrl(movie.poster)}
              alt={movie.title}
              referrerPolicy="no-referrer"
              onError={() => setPosterErr(true)}
              className="h-44 w-32 shrink-0 rounded-xl border border-white/15 object-cover shadow-2xl bg-zinc-900"
            />
            <div className="flex-1 pt-1 sm:pt-12">
              <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-400">
                <span className="inline-flex items-center gap-1 font-mono font-semibold text-amber-400">
                  <Star className="h-3.5 w-3.5 fill-amber-400" />
                  {movie.rating.toFixed(1)}/10
                </span>
                <span aria-hidden="true">·</span>
                <span className="font-mono">{movie.year}</span>
                <span aria-hidden="true">·</span>
                <span>{movie.language}</span>
                <span aria-hidden="true">·</span>
                <span>{movie.category}</span>
              </div>
              <h2
                id="movie-detail-title"
                className="mt-1.5 font-display text-xl sm:text-3xl font-bold text-white [text-wrap:balance]"
              >
                {movie.title} ({movie.year}) [{movie.language}] {qualityText}
              </h2>

              <div className="mt-4 flex flex-wrap items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => onWatch(movie, selectedQuality)}
                  className="inline-flex min-h-[42px] items-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-xs sm:text-sm font-semibold text-white hover:bg-rose-500 transition-colors whitespace-nowrap"
                >
                  <Play className="h-4 w-4 fill-white" />
                  Watch {selectedQuality}
                </button>
                <button
                  type="button"
                  onClick={() => onToggleLike(movie.id)}
                  className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5 text-xs sm:text-sm font-medium text-zinc-200 hover:bg-white/10 transition-colors whitespace-nowrap"
                >
                  <Heart className={`h-4 w-4 ${liked ? 'fill-rose-500 text-rose-500' : ''}`} />
                  {liked ? 'Liked' : 'Like'}
                </button>
                <button
                  type="button"
                  onClick={handleShareClick}
                  aria-label={`Share ${movie.title}`}
                  className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-white/10 bg-white/5 px-3.5 py-2.5 text-xs sm:text-sm font-medium text-zinc-200 hover:bg-white/10 transition-colors whitespace-nowrap"
                >
                  {sharedCopied ? (
                    <Check className="h-4 w-4 text-emerald-400" />
                  ) : (
                    <Share2 className="h-4 w-4" />
                  )}
                  {sharedCopied ? 'Copied!' : 'Share'}
                </button>
              </div>
            </div>
          </div>

          {/* Structured Movie / Film Info Block (from video reference) */}
          <div className="mt-6 rounded-xl border border-white/10 bg-black/40 p-4 sm:p-5">
            <h3 className="font-display text-base font-bold text-white border-b border-white/10 pb-2.5 mb-3 flex items-center gap-2">
              <Film className="h-4 w-4 text-rose-500" />
              Movie / Film Info :-
            </h3>
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2 text-xs sm:text-sm">
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">★ IMDb Rating:</dt>
                <dd className="font-mono font-semibold text-amber-400">
                  {(movie.imdbRating || movie.rating).toFixed(1)}/10
                  {movie.imdbId ? (
                    <span className="ml-1.5 text-[11px] font-normal text-zinc-400">
                      ({movie.imdbId})
                    </span>
                  ) : null}
                </dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">🎬 Movie Name:</dt>
                <dd className="font-semibold text-white truncate">
                  {movie.title} ({movie.year})
                </dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">🎭 Genre:</dt>
                <dd className="text-zinc-200">{movie.genres || movie.category}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">⏱️ Runtime:</dt>
                <dd className="font-mono text-zinc-200">{movie.runtime || 'N/A'}</dd>
              </div>
              <div className="flex items-baseline gap-2 sm:col-span-2">
                <dt className="text-zinc-400 shrink-0">🌟 Cast:</dt>
                <dd className="text-zinc-200">{movie.cast || 'N/A'}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">🌍 Country:</dt>
                <dd className="text-zinc-200 inline-flex items-center gap-1">
                  <Globe className="h-3 w-3 text-zinc-400 hidden sm:inline" />
                  {movie.country || 'India'}
                </dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">🗣️ Original Language:</dt>
                <dd className="text-zinc-200">{movie.originalLanguage || movie.language}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">🎥 Director:</dt>
                <dd className="text-zinc-200 truncate">{movie.director || 'N/A'}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">✍️ Writer:</dt>
                <dd className="text-zinc-200 truncate">{movie.writer || 'N/A'}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">🔊 Language:</dt>
                <dd className="font-semibold text-rose-300">{movie.language}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">📀 Quality:</dt>
                <dd className="font-mono font-semibold text-zinc-100">{qualityText}</dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-zinc-400 shrink-0">📁 Format:</dt>
                <dd className="font-mono text-zinc-200">{movie.format || 'MP4'}</dd>
              </div>
            </dl>
          </div>

          {/* Storyline */}
          <div className="mt-5">
            <h3 className="font-display text-sm font-bold text-rose-400 mb-1.5">
              Storyline :-
            </h3>
            <p className="text-xs sm:text-sm text-zinc-300 leading-relaxed">
              {movie.overview}
            </p>
          </div>

          {/* Stacked Quality-Specific Watch / Download / Telegram Bot Links */}
          <div className="mt-6 border-t border-white/10 pt-5">
            {premiumEnabled && !isPremium && isEarlyAccess && (
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs sm:text-sm text-amber-200">
                <div className="flex items-start gap-2.5 flex-1">
                  <Crown className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                  <span>
                    <strong>VIP Early Access:</strong> {freeDelayDays} din baad aapko is file ka free access milega (<strong>{freeUnlockLabel} baaki</strong>) — ya abhi <strong>Premium buy karlo</strong> turant Watch &amp; Download karne ke liye!
                  </span>
                </div>
                {onOpenPremium && (
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onOpenPremium();
                    }}
                    className="rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-bold text-zinc-950 hover:bg-amber-400 transition-colors whitespace-nowrap shrink-0"
                  >
                    Premium Buy Karlo
                  </button>
                )}
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
              <h3 className="font-display text-sm sm:text-base font-bold text-white">
                WATCH &amp; DOWNLOAD LINKS ({qualities.length}) :-
              </h3>
              <div className="flex flex-wrap gap-1.5">
                {qualities.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setSelectedQuality(q)}
                    className={`rounded-md px-2.5 py-1 font-mono text-[11px] font-semibold transition-colors ${
                      selectedQuality === q
                        ? 'bg-rose-600 text-white'
                        : 'border border-white/10 bg-white/5 text-zinc-300 hover:bg-white/10'
                    }`}
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-3">
              {qualities.map((q) => {
                const variant = movie.variants[q];
                const tgUrl = buildTelegramDeepLink(q);
                const sizeTag = variant?.fileSize ? ` [${variant.fileSize}]` : '';
                const labelLine = `${movie.title} (${movie.year}) [${movie.language}] ${q}${sizeTag}`;
                return (
                  <div
                    key={q}
                    className="rounded-xl border border-white/10 bg-black/50 p-3.5 sm:p-4 space-y-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs sm:text-sm font-semibold text-zinc-100">
                        {labelLine}
                      </p>
                      <span className="font-mono text-[11px] font-bold text-amber-400 shrink-0">
                        {q}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => onWatch(movie, q)}
                        className="flex-1 min-w-[120px] inline-flex items-center justify-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-500 transition-colors whitespace-nowrap"
                      >
                        <Play className="h-3.5 w-3.5 fill-white" />
                        Watch {q}
                      </button>
                      <button
                        type="button"
                        onClick={() => onDownload(movie, q)}
                        className="flex-1 min-w-[130px] inline-flex items-center justify-center gap-1.5 rounded-lg border border-white/15 bg-white/10 px-3.5 py-2 text-xs font-semibold text-white hover:bg-white/15 transition-colors whitespace-nowrap"
                      >
                        <Download className="h-3.5 w-3.5" />
                        Download{sizeTag}
                      </button>
                      {tgUrl && (
                        <a
                          href={tgUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => {
                            e.preventDefault();
                            onTelegramDownload(movie, q, tgUrl);
                          }}
                          className="flex-1 min-w-[155px] inline-flex items-center justify-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3.5 py-2 text-xs font-semibold text-amber-300 hover:bg-amber-500/25 transition-colors whitespace-nowrap"
                        >
                          <Send className="h-3.5 w-3.5" />
                          Telegram Download
                        </a>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Premium Access Status Strip */}
          {premiumEnabled && (
            <div className="mt-5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-black/40 px-4 py-2.5 text-xs">
              {isPremium ? (
                <span className="inline-flex items-center gap-1.5 font-semibold text-amber-400">
                  <Crown className="h-4 w-4" />
                  VIP Premium Active — Zero Ads &amp; Priority High-Speed Servers
                </span>
              ) : (
                <>
                  <span className="text-zinc-400">
                    Want instant ad-free 4K streaming &amp; direct downloads without shortlinks?
                  </span>
                  {onOpenPremium && (
                    <button
                      type="button"
                      onClick={() => {
                        onClose();
                        onOpenPremium();
                      }}
                      className="inline-flex items-center gap-1.5 font-semibold text-amber-400 hover:text-amber-300"
                    >
                      <Crown className="h-3.5 w-3.5" />
                      Unlock Premium
                    </button>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
