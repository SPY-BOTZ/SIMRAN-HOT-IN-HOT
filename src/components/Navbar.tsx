import React, { useEffect, useState } from 'react';
import {
  ChevronRight,
  Crown,
  ExternalLink,
  Film,
  Heart,
  Menu,
  MessageSquare,
  Search,
  User,
  X,
} from 'lucide-react';
import { MovieItem } from '../types/movie';

interface NavbarProps {
  categories: string[];
  movies: MovieItem[];
  selectedCategory: string;
  searchQuery: string;
  telegramChannelUrl: string;
  feedbackChannelUrl?: string;
  isPremium: boolean;
  premiumEnabled?: boolean;
  onSelectCategory: (category: string) => void;
  onSearchChange: (value: string) => void;
  onNavigate: (section: 'catalog' | 'categories' | 'premium' | 'profile') => void;
  onOpenPremium: () => void;
  onOpenDonation: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  categories,
  movies,
  selectedCategory,
  searchQuery,
  telegramChannelUrl,
  feedbackChannelUrl,
  isPremium,
  premiumEnabled = true,
  onSelectCategory,
  onSearchChange,
  onNavigate,
  onOpenPremium,
  onOpenDonation,
}) => {
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setDrawerOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const getCategoryCount = (cat: string) => {
    if (cat.toLowerCase() === 'all') return movies.length;
    return movies.filter((m) => m.category.toLowerCase() === cat.toLowerCase()).length;
  };

  const handleCategoryPick = (cat: string) => {
    onSelectCategory(cat);
    setDrawerOpen(false);
    const el = document.getElementById('catalog-section');
    el?.scrollIntoView({ behavior: 'smooth' });
  };

  return (
    <>
      <header className="sticky top-0 z-40 border-b border-white/10 bg-[#050507]/95 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 sm:gap-5 px-3 py-2.5 sm:px-6 lg:px-8">
          {/* Left: Hamburger Drawer Toggle + Brand Wordmark */}
          <div className="flex items-center gap-2.5 sm:gap-3 shrink-0">
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              aria-label="Open categories menu"
              className="flex h-9 w-9 items-center justify-center rounded-lg border border-white/15 bg-white/[0.06] text-zinc-200 hover:bg-white/10 hover:text-white transition-colors"
            >
              <Menu className="h-5 w-5" />
            </button>

            <a
              href="#top"
              onClick={(e) => {
                e.preventDefault();
                window.scrollTo({ top: 0, behavior: 'smooth' });
              }}
              className="font-display text-base sm:text-lg font-bold tracking-tight text-white whitespace-nowrap shrink-0"
            >
              SPY MOVIE BOTZ
            </a>
          </div>

          {/* Center (Desktop/Tablet): Compact Header Search Bar */}
          <div className="hidden md:block relative flex-1 max-w-md">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-zinc-300" />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => {
                onSearchChange(e.target.value);
                if (e.target.value.trim().length === 1) {
                  document.getElementById('catalog-section')?.scrollIntoView({ behavior: 'smooth' });
                }
              }}
              placeholder="Search movies, series, language..."
              aria-label="Search catalog"
              className="w-full rounded-xl border border-white/20 bg-white/[0.06] pl-10 pr-9 py-2 text-sm text-white placeholder-zinc-400 focus:border-rose-500 focus:bg-white/[0.09] focus:outline-none transition-colors"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => onSearchChange('')}
                aria-label="Clear search"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-zinc-400 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          {/* Right: Desktop Nav + Primary Action */}
          <div className="flex items-center gap-5 shrink-0">
            <nav className="hidden lg:flex items-center gap-6 text-sm font-medium text-zinc-300">
              <button
                type="button"
                onClick={() => onNavigate('catalog')}
                className="hover:text-white transition-colors whitespace-nowrap"
              >
                Catalog
              </button>
              <button
                type="button"
                onClick={() => onNavigate('profile')}
                className="hover:text-white transition-colors whitespace-nowrap"
              >
                Profile
              </button>
            </nav>

            {premiumEnabled && (
              <button
                type="button"
                onClick={onOpenPremium}
                className={`px-3.5 sm:px-4 py-2 text-xs sm:text-sm font-semibold rounded-lg transition-all whitespace-nowrap shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 ${
                  isPremium
                    ? 'bg-amber-500 text-zinc-950 hover:bg-amber-400'
                    : 'bg-rose-600 text-white hover:bg-rose-500'
                }`}
              >
                {isPremium ? 'Premium' : 'Go Premium'}
              </button>
            )}
          </div>
        </div>

        {/* Mobile Full-Width Search Row */}
        <div className="md:hidden px-3 pb-2.5">
          <div className="relative w-full">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-zinc-300" />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => {
                onSearchChange(e.target.value);
                if (e.target.value.trim().length === 1) {
                  document.getElementById('catalog-section')?.scrollIntoView({ behavior: 'smooth' });
                }
              }}
              placeholder="Search movies, web series, language..."
              aria-label="Search movies"
              className="w-full rounded-xl border border-white/20 bg-white/[0.07] pl-10 pr-9 py-2 text-sm text-white placeholder-zinc-400 focus:border-rose-500 focus:bg-white/[0.1] focus:outline-none transition-colors"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => onSearchChange('')}
                aria-label="Clear search"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-zinc-300 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Left Slide-Out Categories & Navigation Drawer */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 flex bg-black/75 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label="Categories Menu"
          onClick={() => setDrawerOpen(false)}
        >
          <aside
            onClick={(e) => e.stopPropagation()}
            className="flex h-full w-72 sm:w-80 flex-col border-r border-white/10 bg-[#0b0c12] shadow-2xl overflow-y-auto"
          >
            {/* Drawer Header */}
            <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
              <div className="flex items-center gap-2">
                <Film className="h-5 w-5 text-rose-500" />
                <span className="font-display text-base font-bold text-white">SPY MOVIE BOTZ</span>
              </div>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close categories menu"
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white transition-colors"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Categories List */}
            <div className="p-4 flex-1">
              <p className="px-2 text-[11px] font-bold uppercase tracking-wider text-zinc-400 mb-2.5">
                Categories
              </p>
              <div className="space-y-1">
                {categories.map((cat) => {
                  const active = selectedCategory.toLowerCase() === cat.toLowerCase();
                  const count = getCategoryCount(cat);
                  const is18 = cat.toLowerCase() === '18+';
                  return (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => handleCategoryPick(cat)}
                      className={`flex w-full items-center justify-between rounded-xl px-3.5 py-2.5 text-sm font-medium transition-colors ${
                        active
                          ? 'bg-rose-600 text-white'
                          : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                      }`}
                    >
                      <span className="flex items-center gap-2 truncate">
                        {is18 && (
                          <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-rose-400/70 bg-rose-500/20 text-[9px] font-extrabold text-rose-300">
                            18
                          </span>
                        )}
                        <span className="truncate">{is18 ? 'Adult++ (18+)' : cat}</span>
                      </span>
                      <span className="flex items-center gap-1.5 text-xs font-mono opacity-80">
                        <span>{count}</span>
                        <ChevronRight className="h-3.5 w-3.5" />
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Quick Actions & Channels */}
              <div className="mt-6 border-t border-white/10 pt-4 space-y-1.5">
                <p className="px-2 text-[11px] font-bold uppercase tracking-wider text-zinc-400 mb-2">
                  Quick Access
                </p>
                {premiumEnabled && (
                  <button
                    type="button"
                    onClick={() => {
                      setDrawerOpen(false);
                      onOpenPremium();
                    }}
                    className="flex w-full items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-sm font-semibold text-amber-300 hover:bg-amber-500/10 transition-colors"
                  >
                    <Crown className="h-4 w-4" />
                    {isPremium ? 'VIP Premium Active' : 'Buy Premium Plans'}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setDrawerOpen(false);
                    onNavigate('profile');
                  }}
                  className="flex w-full items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-sm font-medium text-zinc-300 hover:bg-white/10 hover:text-white transition-colors"
                >
                  <User className="h-4 w-4" />
                  Member Profile &amp; Likes
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setDrawerOpen(false);
                    onOpenDonation();
                  }}
                  className="flex w-full items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-sm font-medium text-rose-300 hover:bg-rose-500/10 transition-colors"
                >
                  <Heart className="h-4 w-4" />
                  Support / Donate
                </button>
                <a
                  href={telegramChannelUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex w-full items-center justify-between rounded-xl px-3.5 py-2.5 text-sm font-medium text-zinc-300 hover:bg-white/10 hover:text-white transition-colors"
                >
                  <span>Join Main Channel</span>
                  <ExternalLink className="h-3.5 w-3.5 opacity-75" />
                </a>
                {feedbackChannelUrl && (
                  <a
                    href={feedbackChannelUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex w-full items-center justify-between rounded-xl px-3.5 py-2.5 text-sm font-medium text-emerald-300 hover:bg-emerald-500/10 transition-colors"
                  >
                    <span className="inline-flex items-center gap-2">
                      <MessageSquare className="h-4 w-4" />
                      Feedback Channel
                    </span>
                    <ExternalLink className="h-3.5 w-3.5 opacity-75" />
                  </a>
                )}
              </div>
            </div>
          </aside>
        </div>
      )}
    </>
  );
};
