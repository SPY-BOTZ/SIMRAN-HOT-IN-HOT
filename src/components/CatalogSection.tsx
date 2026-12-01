import React, { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, RefreshCw, Search, SlidersHorizontal, X } from 'lucide-react';
import { MovieItem, QualityKey } from '../types/movie';
import { MovieCard } from './MovieCard';

interface CatalogSectionProps {
  movies: MovieItem[];
  categories: string[];
  likedIds: string[];
  selectedCategory: string;
  search: string;
  loading: boolean;
  error: string | null;
  isPremium?: boolean;
  premiumEnabled?: boolean;
  freeDelayDays?: number;
  nowMs?: number;
  onSelectCategory: (cat: string) => void;
  onSearchChange: (val: string) => void;
  onReload: () => void;
  onToggleLike: (movieId: string) => void;
  onSelectMovie: (movie: MovieItem) => void;
}

const QUALITY_FILTERS: Array<'All' | QualityKey> = ['All', '480p', '720p', '1080p', '4K'];
const PAGE_SIZE = 20;

export const CatalogSection: React.FC<CatalogSectionProps> = ({
  movies,
  categories,
  likedIds,
  selectedCategory,
  search,
  loading,
  error,
  isPremium = false,
  premiumEnabled = true,
  freeDelayDays = 2,
  nowMs = 0,
  onSelectCategory,
  onSearchChange,
  onReload,
  onToggleLike,
  onSelectMovie,
}) => {
  const [selectedQuality, setSelectedQuality] = useState<'All' | QualityKey>('All');
  const [selectedLanguage, setSelectedLanguage] = useState('All');
  const [page, setPage] = useState(1);

  const languages = useMemo(() => {
    const set = new Set<string>(['All']);
    for (const m of movies) {
      if (m.language) set.add(m.language);
    }
    return Array.from(set);
  }, [movies]);

  const filteredMovies = useMemo(() => {
    const q = search.trim().toLowerCase();
    return movies.filter((m) => {
      if (selectedCategory !== 'All' && m.category.toLowerCase() !== selectedCategory.toLowerCase()) {
        return false;
      }
      if (selectedQuality !== 'All' && !m.availableQualities.includes(selectedQuality)) {
        return false;
      }
      if (selectedLanguage !== 'All' && !m.language.toLowerCase().includes(selectedLanguage.toLowerCase())) {
        return false;
      }
      if (q) {
        const hay = `${m.title} ${m.year} ${m.language} ${m.category} ${m.genres || ''} ${m.cast || ''} ${m.director || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [movies, search, selectedCategory, selectedQuality, selectedLanguage]);

  const totalPages = Math.max(1, Math.ceil(filteredMovies.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const paginatedMovies = filteredMovies.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const resetAndSet = (fn: () => void) => {
    fn();
    setPage(1);
  };

  return (
    <section id="catalog-section" className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
      {/* Search & Filter Toolbar */}
      <div id="categories-section" className="space-y-5">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <h2 className="font-display text-2xl sm:text-3xl font-bold tracking-tight text-white">
              {selectedCategory.toLowerCase() === '18+'
                ? 'Category: 18+'
                : selectedCategory !== 'All'
                ? `Category: ${selectedCategory}`
                : 'Latest Releases'}
            </h2>
            <p className="mt-1 text-xs sm:text-sm text-zinc-400 font-mono">
              {filteredMovies.length} {filteredMovies.length === 1 ? 'title' : 'titles'} available
            </p>
          </div>

          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 w-full md:w-auto">
            <div className="relative flex-1 sm:w-72">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-zinc-300" />
              <input
                type="search"
                value={search}
                onChange={(e) => resetAndSet(() => onSearchChange(e.target.value))}
                placeholder="Search movies, series, language..."
                aria-label="Search movies"
                className="w-full rounded-xl border border-white/20 bg-white/[0.06] pl-10 pr-9 py-2.5 text-sm text-white placeholder-zinc-400 focus:border-rose-500 focus:bg-white/[0.09] focus:outline-none transition-colors"
              />
              {search && (
                <button
                  type="button"
                  onClick={() => resetAndSet(() => onSearchChange(''))}
                  aria-label="Clear catalog search"
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-zinc-400 hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <div className="relative">
                <SlidersHorizontal className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-zinc-400" />
                <select
                  value={selectedLanguage}
                  onChange={(e) => resetAndSet(() => setSelectedLanguage(e.target.value))}
                  aria-label="Filter by language"
                  className="rounded-xl border border-white/10 bg-[#0d0e14] pl-8 pr-8 py-2.5 text-xs sm:text-sm font-medium text-zinc-200 focus:border-rose-500 focus:outline-none"
                >
                  {languages.map((lang) => (
                    <option key={lang} value={lang}>
                      {lang === 'All' ? 'All Languages' : lang}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        </div>

        {/* Category Filter Strip + Quality Segmented Filter */}
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex items-center gap-2 overflow-x-auto no-scrollbar pb-1">
            {categories.map((cat) => {
              const active = selectedCategory.toLowerCase() === cat.toLowerCase();
              return (
                <button
                  key={cat}
                  type="button"
                  onClick={() => resetAndSet(() => onSelectCategory(cat))}
                  className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 ${
                    active
                      ? 'bg-rose-600 text-white'
                      : 'border border-white/10 bg-[#0d0e14] text-zinc-300 hover:bg-white/10 hover:text-white'
                  }`}
                >
                  {cat.toLowerCase() === '18+' ? '18+ Adult++' : cat}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-1 rounded-xl border border-white/10 bg-[#0d0e14] p-1 self-start lg:self-auto shrink-0">
            {QUALITY_FILTERS.map((q) => {
              const active = selectedQuality === q;
              return (
                <button
                  key={q}
                  type="button"
                  onClick={() => resetAndSet(() => setSelectedQuality(q))}
                  className={`rounded-lg px-3 py-1.5 font-mono text-xs font-semibold transition-colors whitespace-nowrap ${
                    active
                      ? 'bg-amber-500 text-zinc-950'
                      : 'text-zinc-400 hover:text-white'
                  }`}
                >
                  {q}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Movie Grid States */}
      {loading ? (
        <div className="mt-8 grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4 sm:gap-5">
          {Array.from({ length: 10 }).map((_, idx) => (
            <div
              key={idx}
              className="aspect-[2/3] rounded-xl border border-white/10 bg-[#0d0e14] animate-pulse"
            />
          ))}
        </div>
      ) : error ? (
        <div className="mt-8 rounded-2xl border border-white/10 bg-[#0d0e14] p-8 text-center">
          <p className="text-sm text-zinc-300">{error}</p>
          <button
            type="button"
            onClick={onReload}
            className="mt-4 inline-flex items-center gap-2 rounded-xl bg-rose-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-rose-500 transition-colors"
          >
            <RefreshCw className="h-4 w-4" />
            Retry Sync
          </button>
        </div>
      ) : paginatedMovies.length === 0 ? (
        <div className="mt-8 rounded-2xl border border-white/10 bg-[#0d0e14] p-10 text-center">
          <p className="font-display text-lg font-semibold text-white">No movies match your filters</p>
          <p className="mt-1 text-sm text-zinc-400">
            {movies.length === 0
              ? 'Upload a movie or series to your Telegram storage channel to index it live here.'
              : 'Try clearing your search query or switching category and quality filters.'}
          </p>
          {(search || selectedCategory !== 'All' || selectedQuality !== 'All' || selectedLanguage !== 'All') && (
            <button
              type="button"
              onClick={() => {
                onSearchChange('');
                onSelectCategory('All');
                setSelectedQuality('All');
                setSelectedLanguage('All');
                setPage(1);
              }}
              className="mt-4 rounded-xl border border-white/15 bg-white/5 px-5 py-2 text-xs font-semibold text-white hover:bg-white/10 transition-colors"
            >
              Reset Filters
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="mt-7 grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4 sm:gap-5">
            {paginatedMovies.map((movie) => {
              const effectiveNow = nowMs || Date.now();
              const freeDelayMs = Math.max(0, freeDelayDays) * 86400 * 1000;
              const remMs = movie.createdAt > 0 && freeDelayMs > 0 ? movie.createdAt + freeDelayMs - effectiveNow : 0;
              const isEarlyAccess = remMs > 0;
              const freeUnlockLabel = isEarlyAccess
                ? remMs >= 86400000
                  ? `Free in ${Math.ceil(remMs / 86400000)}d`
                  : `Free in ${Math.max(1, Math.ceil(remMs / 3600000))}h`
                : '';
              return (
                <MovieCard
                  key={movie.id}
                  movie={movie}
                  liked={likedIds.includes(movie.id)}
                  isPremium={isPremium}
                  premiumEnabled={premiumEnabled}
                  isEarlyAccess={isEarlyAccess}
                  freeUnlockLabel={freeUnlockLabel}
                  freeDelayDays={freeDelayDays}
                  onToggleLike={onToggleLike}
                  onSelect={onSelectMovie}
                />
              );
            })}
          </div>

          {/* Pagination */}
          {totalPages > 1 && (
            <div className="mt-10 flex items-center justify-center gap-3">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="inline-flex items-center gap-1 rounded-xl border border-white/10 bg-[#0d0e14] px-4 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 disabled:opacity-40 transition-colors"
              >
                <ChevronLeft className="h-4 w-4" />
                Prev
              </button>
              <span className="font-mono text-xs text-zinc-400">
                Page {safePage} of {totalPages}
              </span>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="inline-flex items-center gap-1 rounded-xl border border-white/10 bg-[#0d0e14] px-4 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 disabled:opacity-40 transition-colors"
              >
                Next
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
};
