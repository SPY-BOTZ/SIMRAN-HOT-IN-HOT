import React, { useEffect, useState } from 'react';
import { Crown, Heart, Play, Star } from 'lucide-react';
import { resolveMediaUrl } from '../lib/api';
import { pickFallbackPoster } from '../lib/firebase';
import { MovieItem } from '../types/movie';

interface MovieCardProps {
  movie: MovieItem;
  liked: boolean;
  isPremium?: boolean;
  premiumEnabled?: boolean;
  isEarlyAccess?: boolean;
  freeUnlockLabel?: string;
  freeDelayDays?: number;
  onToggleLike: (movieId: string) => void;
  onSelect: (movie: MovieItem) => void;
}

export const MovieCard: React.FC<MovieCardProps> = ({
  movie,
  liked,
  isPremium = false,
  premiumEnabled = true,
  isEarlyAccess = false,
  freeUnlockLabel = '',
  freeDelayDays = 2,
  onToggleLike,
  onSelect,
}) => {
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setImgFailed(false);
  }, [movie.poster]);

  const posterSrc = imgFailed ? pickFallbackPoster(movie.title) : resolveMediaUrl(movie.poster);
  const qualitySummary = movie.availableQualities.join(' | ') || 'HD';
  const topBadge = movie.availableQualities.includes('4K')
    ? '4K'
    : movie.availableQualities.includes('1080p')
    ? 'FHD'
    : movie.availableQualities[0] || 'HD';
  const cardHeadline = `${movie.title} (${movie.year}) [${movie.language}] ${qualitySummary}`;

  return (
    <article className="group relative flex flex-col rounded-xl border border-white/10 bg-[#0d0e14] overflow-hidden transition-transform duration-200 hover:-translate-y-1 hover:border-white/20">
      <div
        role="button"
        tabIndex={0}
        onClick={() => onSelect(movie)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            onSelect(movie);
          }
        }}
        className="relative aspect-[2/3] w-full overflow-hidden bg-zinc-950 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500"
      >
        <img
          src={posterSrc}
          alt={movie.title}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImgFailed(true)}
          className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
        />
        <div className="absolute inset-0 bg-gradient-to-t from-black/90 via-black/15 to-transparent opacity-85 group-hover:opacity-95 transition-opacity" />

        {/* VIP Early Access badge on <2 day uploads for free visitors */}
        {premiumEnabled && !isPremium && isEarlyAccess && (
          <div className="absolute left-2.5 top-2.5 z-10 inline-flex items-center gap-1 rounded-md border border-amber-400/40 bg-black/80 px-2 py-0.5 text-[10px] font-semibold text-amber-300 backdrop-blur-md">
            <Crown className="h-3 w-3 text-amber-400" />
            <span>{freeUnlockLabel ? `VIP · ${freeUnlockLabel}` : 'VIP Early'}</span>
          </div>
        )}

        {/* Hover center play indicator */}
        <div className="absolute inset-0 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity duration-200">
          <div className="flex h-12 w-12 items-center justify-center rounded-full bg-rose-600 text-white shadow-xl">
            <Play className="h-5 w-5 fill-white ml-0.5" />
          </div>
        </div>

        {/* Bottom overlay: IMDb rating + Top quality indicator */}
        <div className="absolute bottom-2.5 left-2.5 right-2.5 flex items-center justify-between gap-2 text-[11px] font-mono text-zinc-200">
          <span className="inline-flex items-center gap-1 text-amber-400 font-semibold">
            <Star className="h-3 w-3 fill-amber-400" />
            {movie.rating.toFixed(1)}
          </span>
          <span className="rounded bg-black/75 border border-white/15 px-1.5 py-0.5 text-[10px] font-bold text-white">
            {topBadge}
          </span>
        </div>
      </div>

      {/* Like button */}
      <button
        type="button"
        aria-label={liked ? `Remove ${movie.title} from likes` : `Like ${movie.title}`}
        onClick={(e) => {
          e.stopPropagation();
          onToggleLike(movie.id);
        }}
        className="absolute right-2.5 top-2.5 z-10 flex h-8 w-8 items-center justify-center rounded-lg bg-black/65 backdrop-blur-md text-zinc-200 hover:bg-black/85 transition-colors"
      >
        <Heart className={`h-4 w-4 ${liked ? 'fill-rose-500 text-rose-500' : 'text-white'}`} />
      </button>

      {/* Card Body with Full Rich Release Title + Category/Format */}
      <div className="flex flex-col gap-1.5 p-3">
        <button
          type="button"
          onClick={() => onSelect(movie)}
          className="text-left font-display text-xs sm:text-sm font-semibold leading-snug text-white line-clamp-2 hover:text-rose-400 transition-colors"
          title={cardHeadline}
        >
          {cardHeadline}
        </button>
        <div className="flex items-center gap-1.5 text-[11px] text-zinc-400 truncate">
          <span className="truncate">{movie.category}</span>
          {movie.format && (
            <>
              <span aria-hidden="true">·</span>
              <span className="font-mono text-zinc-300">{movie.format}</span>
            </>
          )}
        </div>
        {premiumEnabled && !isPremium && isEarlyAccess && (
          <p className="text-[10px] leading-snug font-medium text-amber-300/95 line-clamp-2">
            {freeDelayDays} din baad free access milega · ya Premium buy karlo
          </p>
        )}
      </div>
    </article>
  );
};
