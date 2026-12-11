/**
 * Core domain types for HOT IN HOT web streaming & download platform.
 * Designed for 100% compatibility with Firebase Realtime Database (/movies, /categories, /settings, /premium_users).
 */

export type QualityKey = '480p' | '720p' | '1080p' | '4K' | 'HD';

export interface MovieVariant {
  id: string;
  /** Exact Firebase /movies/{firebaseKey} key for Telegram deep-linking (?start=dl_{key}_{quality}) */
  firebaseKey: string;
  quality: QualityKey;
  messageId?: number | string;
  fileId?: string;
  fileName?: string;
  fileSize?: string;
  streamUrl: string;
  downloadUrl: string;
  createdAt: number;
}

export interface MovieItem {
  id: string;
  slug: string;
  title: string;
  year: string;
  language: string;
  originalLanguage?: string;
  category: string;
  genres?: string;
  country?: string;
  director?: string;
  writer?: string;
  runtime?: string;
  format?: string;
  rating: number;
  imdbRating?: number;
  imdbId?: string;
  cast?: string;
  tmdbId?: number;
  poster: string;
  backdrop: string;
  overview: string;
  caption?: string;
  createdAt: number;
  variants: Partial<Record<QualityKey, MovieVariant>>;
  availableQualities: QualityKey[];
}

export interface SongTrack {
  id: string;
  title: string;
  artist?: string;
  url: string;
}

export interface PublicRuntimeConfig {
  passwordRequired: boolean;
  passwordUpdatedAt: number;
  premiumEnabled: boolean;
  verificationEnabled: boolean;
  freeDelayDays: number;
  freeVideoLimit?: number;
  premiumDailyLimit?: number;
  cashfreeEnabled?: boolean;
  cashfreeEnv?: 'production' | 'sandbox';
  razorpayEnabled?: boolean;
  razorpayKeyId?: string;
  upiId: string;
  paymentQrImageUrl: string;
  howToVerifyVideoUrl: string;
  adminWhatsappNumber: string;
  adminTelegramUsername: string;
  telegramChannelUrl: string;
  instagramUrl?: string;
  feedbackChannelUrl: string;
  botUsername: string;
  baseUrl?: string;
  firebaseDbUrl: string;
  dbMode?: 'mongodb' | 'firebase';
  commentNotice?: string;
}

export interface WatchHistoryEntry {
  movieId: string;
  title: string;
  poster: string;
  quality: QualityKey;
  watchedAt: number;
}

export interface UserProfile {
  userKey: string;
  name: string;
  email: string;
  isPremium: boolean;
  premiumPlan?: string;
  premiumExpiresAt?: number;
  freeUsed?: number;
  freeLimit?: number;
  dailyUsed?: number;
  dailyLimit?: number;
  freeVideoIds?: string[];
  dailyVideoIds?: string[];
  dailyDate?: string;
  likedMovies: string[];
  watchHistory: WatchHistoryEntry[];
}

export interface VerificationPass {
  token: string;
  verifiedAt: number;
  /** Expiry timestamp in ms (12 hours after shortlink completion) */
  expiresAt: number;
}

export interface PremiumPlan {
  id: string;
  label: string;
  durationLabel: string;
  days: number;
  price: number;
  badge?: string;
  perks?: string[];
}

export const PREMIUM_PLANS: PremiumPlan[] = [
  {
    id: '1w',
    label: '1 Week Plan',
    durationLabel: '7 Days Access',
    days: 7,
    price: 20,
    perks: ['All New Releases Instantly', 'Direct 1080p & 4K Stream'],
  },
  {
    id: '1m',
    label: '1 Month Plan',
    durationLabel: '30 Days Access',
    days: 30,
    price: 50,
    badge: 'Popular',
    perks: ['Zero Shortlink Ads', 'Fast Telegram Bot Delivery'],
  },
  {
    id: '2m',
    label: '2 Months Plan',
    durationLabel: '60 Days Access',
    days: 60,
    price: 90,
    perks: ['Priority Movie Requests', 'Multi-Device Sync'],
  },
  {
    id: '3m',
    label: '3 Months Plan',
    durationLabel: '90 Days Access',
    days: 90,
    price: 150,
    badge: 'Best Value',
    perks: ['All VIP Perks Included', 'Lowest Monthly Cost'],
  },
];
