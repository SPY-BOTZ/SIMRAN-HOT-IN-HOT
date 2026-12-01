import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Crown, Download, Play, Star } from 'lucide-react';
import { resolveMediaUrl } from '../lib/api';
import { FALLBACK_HERO_BACKDROP } from '../lib/firebase';
import { MovieItem, QualityKey } from '../types/movie';

interface HeroSpotlightProps {
  movies: MovieItem[];
  isPremium?: boolean;
  premiumEnabled?: boolean;
  freeDelayDays?: number;
  nowMs?: number;
  onWatch: (movie: MovieItem, quality: QualityKey) => void;
  onDownload: (movie: MovieItem, quality: QualityKey) => void;
  onSelectMovie: (movie: MovieItem) => void;
}

export const HeroSpotlight: React.FC<HeroSpotlightProps> = ({
  movies,
  isPremium = false,
  premiumEnabled = true,
  freeDelayDays = 2,
  nowMs = 0,
  onWatch,
  onDownload,
  onSelectMovie,
}) => {
  const featured = movies.slice(0, 5);
  const [activeIndex, setActiveIndex] = useState(0);
  const [bgError, setBgError] = useState(false);

  useEffect(() => {
    setActiveIndex(0);
    setBgError(false);
  }, [movies.length]);

  useEffect(() => {
    if (featured.length <= 1) return;
    const timer = setInterval(() => {
      setActiveIndex((prev) => (prev + 1) % featured.length);
      setBgError(false);
    }, 7000);
    return () => clearInterval(timer);
  }, [featured.length]);

  const current = featured[activeIndex];
  const backdropUrl = !bgError && current?.backdrop ? resolveMediaUrl(current.backdrop) : FALLBACK_HERO_BACKDROP;
  const preferredQuality: QualityKey =
    current?.availableQualities.includes('1080p')
      ? '1080p'
      : current?.availableQualities.includes('720p')
      ? '720p'
      : current?.availableQualities[0] || 'HD';

  return (
    <section className="relative w-full overflow-hidden border-b border-white/10">
      {/* Ambient Backdrop */}
      <div className="relative min-h-[460px] sm:min-h-[540px] lg:min-h-[600px] flex items-end">
        <img
          src={backdropUrl}
          alt={current ? `${current.title} backdrop` : 'SPY MOVIE BOTZ featured cinema backdrop'}
          referrerPolicy="no-referrer"
          onError={() => setBgError(true)}
          className="absolute inset-0 h-full w-full object-cover object-center transition-opacity duration-700"
        />
        {/* Dynamic ambient blur + measured scrims */}
        <div className="absolute inset-0 bg-gradient-to-t from-[#050507] via-[#050507]/70 to-[#050507]/30" />
        <div className="absolute inset-0 bg-gradient-to-r from-[#050507] via-[#050507]/75 to-transparent" />

        <div className="relative z-10 mx-auto w-full max-w-7xl px-4 pb-12 pt-24 sm:px-6 lg:px-8">
          {current ? (
            <div className="max-w-2xl">
              {/* Unboxed typographic metadata */}
              <div className="flex flex-wrap items-center gap-2 text-xs sm:text-sm font-medium text-zinc-300">
                <span className="inline-flex items-center gap-1 text-amber-400 font-mono font-semibold">
                  <Star className="h-3.5 w-3.5 fill-amber-400" />
                  {current.rating.toFixed(1)}
                </span>
                <span aria-hidden="true" className="text-zinc-600">·</span>
                <span className="font-mono">{current.year}</span>
                <span aria-hidden="true" className="text-zinc-600">·</span>
                <span>{current.language}</span>
                {current.runtime && (
                  <>
                    <span aria-hidden="true" className="text-zinc-600">·</span>
                    <span className="font-mono">{current.runtime}</span>
                  </>
                )}
                <span aria-hidden="true" className="text-zinc-600">·</span>
                <span>{current.category}</span>
                {current.availableQualities.length > 0 && (
                  <>
                    <span aria-hidden="true" className="text-zinc-600">·</span>
                    <span className="text-rose-400 font-mono">
                      {current.availableQualities.join(' / ')}
                    </span>
                  </>
                )}
              </div>

              <h1
                onClick={() => onSelectMovie(current)}
                className="mt-3 cursor-pointer font-display text-3xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight text-white [text-wrap:balance] hover:text-rose-100 transition-colors"
              >
                {current.title}
              </h1>

              <p className="mt-4 line-clamp-3 text-sm sm:text-base text-zinc-300 leading-relaxed max-w-xl">
                {current.overview}
              </p>

              {premiumEnabled && !isPremium && (() => {
                const effectiveNow = nowMs || Date.now();
                const freeDelayMs = Math.max(0, freeDelayDays) * 86400 * 1000;
                const remMs =
                  current.createdAt > 0 && freeDelayMs > 0
                    ? current.createdAt + freeDelayMs - effectiveNow
                    : 0;
                if (remMs <= 0) return null;
                const remText =
                  remMs >= 86400000
                    ? `${Math.ceil(remMs / 86400000)} din`
                    : `${Math.max(1, Math.ceil(remMs / 3600000))} ghante`;
                return (
                  <p className="mt-3 inline-flex items-center gap-1.5 text-xs sm:text-sm font-medium text-amber-300">
                    <Crown className="h-4 w-4 text-amber-400 shrink-0" />
                    <span>
                      {freeDelayDays} din baad aapko is file ka free access milega ({remText} baaki), ya abhi Premium buy karlo!
                    </span>
                  </p>
                );
              })()}

              <div className="mt-7 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => onWatch(current, preferredQuality)}
                  className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-6 py-3 text-sm font-semibold text-white hover:bg-rose-500 transition-colors whitespace-nowrap shrink-0"
                >
                  <Play className="h-4 w-4 fill-white" />
                  Watch {preferredQuality}
                </button>
                <button
                  type="button"
                  onClick={() => onDownload(current, preferredQuality)}
                  className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/10 backdrop-blur-md px-5 py-3 text-sm font-semibold text-white hover:bg-white/15 transition-colors whitespace-nowrap shrink-0"
                >
                  <Download className="h-4 w-4" />
                  Download
                </button>
                <button
                  type="button"
                  onClick={() => onSelectMovie(current)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-black/40 px-4 py-3 text-sm font-medium text-zinc-200 hover:bg-white/10 transition-colors whitespace-nowrap shrink-0"
                >
                  All Qualities
                </button>
              </div>
            </div>
          ) : (
            <div className="max-w-2xl">
              <p className="text-sm font-medium text-amber-400">Live Telegram Auto-Indexed Library</p>
              <h1 className="mt-2 font-display text-3xl sm:text-5xl font-extrabold tracking-tight text-white [text-wrap:balance]">
                Stream &amp; Download Ultra-Fast Cinema
              </h1>
              <p className="mt-3 text-sm sm:text-base text-zinc-300 leading-relaxed">
                Every movie uploaded to our Telegram storage channel automatically syncs here in 480p, 720p, 1080p, and 4K.
              </p>
            </div>
          )}

          {/* Carousel Controls */}
          {featured.length > 1 && (
            <div className="mt-8 flex items-center justify-between">
              <div className="flex items-center gap-2">
                {featured.map((item, idx) => (
                  <button
                    key={item.id}
                    type="button"
                    aria-label={`Show featured movie ${item.title}`}
                    onClick={() => {
                      setActiveIndex(idx);
                      setBgError(false);
                    }}
                    className={`h-1.5 rounded-full transition-all ${
                      idx === activeIndex ? 'w-8 bg-rose-500' : 'w-2.5 bg-white/30 hover:bg-white/50'
                    }`}
                  />
                ))}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  aria-label="Previous featured movie"
                  onClick={() => {
                    setActiveIndex((prev) => (prev - 1 + featured.length) % featured.length);
                    setBgError(false);
                  }}
                  className="rounded-lg border border-white/15 bg-black/40 p-2 text-zinc-200 hover:bg-white/15 transition-colors"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  aria-label="Next featured movie"
                  onClick={() => {
                    setActiveIndex((prev) => (prev + 1) % featured.length);
                    setBgError(false);
                  }}
                  className="rounded-lg border border-white/15 bg-black/40 p-2 text-zinc-200 hover:bg-white/15 transition-colors"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
};
