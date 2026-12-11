import 'dotenv/config';
import crypto from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import express, { Request, Response } from 'express';
import { MongoClient, Db } from 'mongodb';

const PORT = Number(process.env.PORT) || 3000;
const MONGODB_URI = (
  process.env.MONGODB_URI ||
  process.env.MONGO_URL ||
  process.env.MONGO_URI ||
  ''
).trim();
const MONGODB_DB_NAME = (process.env.MONGODB_DB_NAME || 'hotinhot').trim() || 'hotinhot';
const FIREBASE_DB_URL = (process.env.FIREBASE_DB_URL || 'https://spy-movie-botz-default-rtdb.firebaseio.com').replace(/\/+$/, '');
const FIREBASE_SECRET = process.env.FIREBASE_DATABASE_SECRET || '';
const BOT_TOKEN = process.env.BOT_TOKEN || '';
const BOT_USERNAME = (process.env.BOT_USERNAME || '').replace(/^@/, '');
const OWNER_ID = process.env.OWNER_ID || '';
const SHORTLINK_API_URL = process.env.SHORTLINK_API_URL || '';
const SHORTLINK_API_KEY = process.env.SHORTLINK_API_KEY || '';
const SHORTLINK_BASE_URL = process.env.SHORTLINK_BASE_URL || '';
const HOW_TO_VERIFY_VIDEO_URL = process.env.HOW_TO_VERIFY_VIDEO_URL || '';
const UPI_ID = process.env.UPI_ID || '';
const PAYMENT_QR_IMAGE_URL = process.env.PAYMENT_QR_IMAGE_URL || '';
const ADMIN_WHATSAPP_NUMBER = (process.env.ADMIN_WHATSAPP_NUMBER || '').replace(/[^0-9]/g, '');
const ADMIN_TELEGRAM_USERNAME = (process.env.ADMIN_TELEGRAM_USERNAME || '@Prime_Movie_Request_bot').replace(/^@/, '');
const SITE_ACCESS_PASSWORD = process.env.SITE_ACCESS_PASSWORD || '';
const TELEGRAM_CHANNEL_URL = process.env.TELEGRAM_CHANNEL_URL || 'https://t.me/Prime_Movie_YT_Group';
const INSTAGRAM_URL = (process.env.INSTAGRAM_URL || '').trim();
const FEEDBACK_CHANNEL_ID = (process.env.FEEDBACK_CHANNEL_ID || '').trim();
const FEEDBACK_CHANNEL_URL = (process.env.FEEDBACK_CHANNEL_URL || '').trim();
const NOTIFICATION_CHANNEL_ID = (process.env.NOTIFICATION_CHANNEL_ID || process.env.APPROVAL_CHANNEL_ID || '').trim();
const MIN_VERIFY_SECONDS = Math.max(5, Number(process.env.MIN_VERIFY_SECONDS) || 8);
const PREMIUM_ENABLED = !['0', 'false', 'no', 'off', 'disable', 'disabled'].includes(
  String(process.env.PREMIUM_ENABLED || 'true').trim().toLowerCase()
);
const VERIFICATION_ENABLED = !['0', 'false', 'no', 'off', 'disable', 'disabled'].includes(
  String(process.env.VERIFICATION_ENABLED || 'true').trim().toLowerCase()
);
const FREE_DELAY_DAYS = 0;
const FREE_VIDEO_LIMIT = Math.max(0, Number(process.env.FREE_VIDEO_LIMIT ?? 5));
const PREMIUM_DAILY_LIMIT = Math.max(1, Number(process.env.PREMIUM_DAILY_LIMIT ?? 50));
const CASHFREE_APP_ID = (process.env.CASHFREE_APP_ID || '').trim();
const CASHFREE_SECRET_KEY = (process.env.CASHFREE_SECRET_KEY || '').trim();
const CASHFREE_ENV = (process.env.CASHFREE_ENV || '').trim().toLowerCase();
const RAZORPAY_KEY_ID = (process.env.RAZORPAY_KEY_ID || '').trim();
const RAZORPAY_KEY_SECRET = (process.env.RAZORPAY_KEY_SECRET || '').trim();
const RAZORPAY_WEBHOOK_SECRET = (process.env.RAZORPAY_WEBHOOK_SECRET || '').trim();

const SERVER_PREMIUM_PLANS: Record<string, { id: string; label: string; days: number; price: number }> = {
  '1w': { id: '1w', label: '1 Week Plan', days: 7, price: 20 },
  '1m': { id: '1m', label: '1 Month Plan', days: 30, price: 50 },
  '2m': { id: '2m', label: '2 Months Plan', days: 60, price: 90 },
  '3m': { id: '3m', label: '3 Months Plan', days: 90, price: 150 },
};

const BASE_URL = (process.env.BASE_URL || process.env.APP_URL || '').replace(/\/+$/, '');
const STREAM_UPSTREAM_URL = (process.env.STREAM_UPSTREAM_URL || '').replace(/\/+$/, '');
const TMDB_API_KEY = (process.env.TMDB_API_KEY || '').trim();

const SIGNING_SECRET = process.env.LINK_SECRET || crypto.randomBytes(32).toString('hex');

interface VerificationRecord {
  token: string;
  createdAt: number;
  verified: boolean;
  shortlinkIssued?: boolean;
  verifiedAt?: number;
  expiresAt?: number;
}

interface LocalUserRecord {
  userKey: string;
  name: string;
  email: string;
  isPremium: boolean;
  premiumPlan?: string;
  premiumExpiresAt?: number;
  freeVideoIds?: string[];
  dailyVideoIds?: string[];
  dailyDate?: string;
  likedMovies: string[];
  watchHistory: Array<{
    movieId: string;
    title: string;
    poster: string;
    quality: string;
    watchedAt: number;
  }>;
}

// In-memory store backing preview sessions alongside Firebase RTDB / MongoDB persistence
const localVerifications = new Map<string, VerificationRecord>();
const localUsers = new Map<string, LocalUserRecord>();
const localRazorpayOrders = new Map<string, Record<string, unknown>>();
const localCashfreeOrders = new Map<string, Record<string, unknown>>();

function getIstTodayStr(): string {
  const istNow = new Date(Date.now() + 5.5 * 3600 * 1000);
  return istNow.toISOString().slice(0, 10);
}

function getQuotaLimitsFromSettings(settings: Record<string, unknown> | null): { freeLimit: number; dailyLimit: number } {
  const rawFree = settings?.freeVideoLimit;
  const rawDaily = settings?.premiumDailyLimit;
  const freeLimit =
    rawFree !== undefined && rawFree !== '' && Number.isFinite(Number(rawFree))
      ? Math.max(0, Number(rawFree))
      : FREE_VIDEO_LIMIT;
  const dailyLimit =
    rawDaily !== undefined && rawDaily !== '' && Number.isFinite(Number(rawDaily))
      ? Math.max(1, Number(rawDaily))
      : PREMIUM_DAILY_LIMIT;
  return { freeLimit, dailyLimit };
}

function extractQuotaSummary(
  user: Partial<LocalUserRecord> | null | undefined,
  freeLimit: number,
  dailyLimit: number
) {
  const today = getIstTodayStr();
  const freeVideoIds = Array.isArray(user?.freeVideoIds)
    ? user!.freeVideoIds.map((x) => String(x || '').trim()).filter(Boolean)
    : [];
  const dailyDate = String(user?.dailyDate || '').trim();
  const dailyVideoIds =
    dailyDate === today && Array.isArray(user?.dailyVideoIds)
      ? user!.dailyVideoIds.map((x) => String(x || '').trim()).filter(Boolean)
      : [];
  return {
    freeUsed: freeVideoIds.length,
    freeLimit,
    dailyUsed: dailyVideoIds.length,
    dailyLimit,
    dailyDate: today,
    freeVideoIds,
    dailyVideoIds,
  };
}

async function getRazorpayCredentials(settings?: Record<string, unknown> | null): Promise<{
  keyId: string;
  keySecret: string;
  webhookSecret: string;
}> {
  const resolvedSettings = settings ?? (await rtdbGet<Record<string, unknown>>('settings'));
  const priv = await rtdbGet<Record<string, unknown>>('private_settings/razorpay');
  const keyId = String(resolvedSettings?.razorpayKeyId || RAZORPAY_KEY_ID || '').trim();
  const keySecret = String(priv?.keySecret || RAZORPAY_KEY_SECRET || '').trim();
  const webhookSecret = String(priv?.webhookSecret || RAZORPAY_WEBHOOK_SECRET || '').trim();
  return { keyId, keySecret, webhookSecret };
}

async function getCashfreeCredentials(settings?: Record<string, unknown> | null): Promise<{
  appId: string;
  secretKey: string;
  env: 'production' | 'sandbox';
}> {
  const resolvedSettings = settings ?? (await rtdbGet<Record<string, unknown>>('settings'));
  const priv = await rtdbGet<Record<string, unknown>>('private_settings/cashfree');
  const appId = String(resolvedSettings?.cashfreeAppId || CASHFREE_APP_ID || '').trim();
  const secretKey = String(priv?.secretKey || CASHFREE_SECRET_KEY || '').trim();
  const rawEnv = String(resolvedSettings?.cashfreeEnv || CASHFREE_ENV || '').trim().toLowerCase();
  const env: 'production' | 'sandbox' =
    rawEnv === 'sandbox' || (rawEnv !== 'production' && (secretKey.startsWith('cfsk_ma_test_') || appId.toUpperCase().startsWith('TEST')))
      ? 'sandbox'
      : 'production';
  return { appId, secretKey, env };
}

function signValue(payload: string): string {
  return crypto.createHmac('sha256', SIGNING_SECRET).update(payload).digest('hex');
}

function createSignedToken(data: Record<string, unknown>): string {
  const encoded = Buffer.from(JSON.stringify(data), 'utf8').toString('base64url');
  const sig = signValue(encoded);
  return `${encoded}.${sig}`;
}

function verifySignedToken<T = Record<string, unknown>>(token: string): T | null {
  const parts = token.split('.');
  if (parts.length !== 2) return null;
  const [encoded, sig] = parts;
  const expected = signValue(encoded);
  const sigBuf = Buffer.from(sig, 'utf8');
  const expBuf = Buffer.from(expected, 'utf8');
  if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
    return null;
  }
  try {
    return JSON.parse(Buffer.from(encoded, 'base64url').toString('utf8')) as T;
  } catch {
    return null;
  }
}

function timingSafeMatch(input: string, expected: string): boolean {
  const a = crypto.createHash('sha256').update(input).digest();
  const b = crypto.createHash('sha256').update(expected).digest();
  return crypto.timingSafeEqual(a, b);
}

function isSafeExternalUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return false;
    const host = parsed.hostname.toLowerCase();
    if (
      host === 'localhost' ||
      host === '127.0.0.1' ||
      host === '::1' ||
      host === '169.254.169.254' ||
      host.endsWith('.local')
    ) {
      return false;
    }
    if (net.isIPv4(host)) {
      const parts = host.split('.').map(Number);
      if (
        parts[0] === 10 ||
        parts[0] === 127 ||
        (parts[0] === 172 && parts[1] >= 16 && parts[1] <= 31) ||
        (parts[0] === 192 && parts[1] === 168) ||
        (parts[0] === 169 && parts[1] === 254)
      ) {
        return false;
      }
    }
    return true;
  } catch {
    return false;
  }
}

let mongoClientPromise: Promise<Db | null> | null = null;

async function getMongoDb(): Promise<Db | null> {
  if (!MONGODB_URI) return null;
  if (!mongoClientPromise) {
    const client = new MongoClient(MONGODB_URI, {
      serverSelectionTimeoutMS: 8000,
      connectTimeoutMS: 8000,
    });
    mongoClientPromise = client
      .connect()
      .then(async (connected) => {
        let targetName = MONGODB_DB_NAME;
        try {
          const listRes = await connected.db('admin').admin().listDatabases({ nameOnly: true });
          const targetLower = targetName.toLowerCase();
          const matched = (listRes.databases || []).find(
            (d) => typeof d.name === 'string' && d.name.toLowerCase() === targetLower
          );
          if (matched && matched.name !== targetName) {
            console.log(`[MongoDB] Auto-matched existing database case: '${targetName}' -> '${matched.name}'`);
            targetName = matched.name;
          }
        } catch {
          // Ignore if listDatabases permission is restricted
        }
        return connected.db(targetName);
      })
      .catch((err) => {
        console.error('[MongoError] Connection failed:', err instanceof Error ? err.message : err);
        mongoClientPromise = null;
        return null;
      });
  }
  return mongoClientPromise;
}

function getDbMode(): 'mongodb' | 'firebase' {
  return MONGODB_URI ? 'mongodb' : 'firebase';
}

function sanitizeMongoValue(val: unknown): unknown {
  if (Array.isArray(val)) {
    return val.map(sanitizeMongoValue);
  }
  if (val && typeof val === 'object') {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(val as Record<string, unknown>)) {
      if (k.startsWith('$') || k === '_id') continue;
      out[k] = sanitizeMongoValue(v);
    }
    return out;
  }
  return val;
}

function stripMongoId(doc: Record<string, unknown> | null): Record<string, unknown> | null {
  if (!doc) return null;
  const copy: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(doc)) {
    if (k !== '_id') copy[k] = v;
  }
  return copy;
}

function splitRtdbPath(subPath: string): { parts: string[]; query: URLSearchParams } {
  const [rawPath, rawQuery = ''] = subPath.split('?');
  const parts = rawPath
    .replace(/^\/+/, '')
    .replace(/\.json$/, '')
    .split('/')
    .filter(Boolean);
  return { parts, query: new URLSearchParams(rawQuery) };
}

function buildRtdbUrl(subPath: string): string {
  const clean = subPath.replace(/^\/+/, '').replace(/\.json$/, '');
  const base = `${FIREBASE_DB_URL}/${clean}.json`;
  return FIREBASE_SECRET ? `${base}?auth=${encodeURIComponent(FIREBASE_SECRET)}` : base;
}

async function rtdbGet<T = unknown>(subPath: string): Promise<T | null> {
  const db = await getMongoDb();
  if (db) {
    try {
      const { parts, query } = splitRtdbPath(subPath);
      if (parts.length === 0) return null;
      const colName = parts[0];
      if (colName === 'settings') {
        const doc = (await db.collection<{ _id: string }>('settings').findOne({ _id: 'global' })) as Record<string, unknown> | null;
        let cur: unknown = stripMongoId(doc) || {};
        for (const seg of parts.slice(1)) {
          if (cur && typeof cur === 'object' && seg in (cur as Record<string, unknown>)) {
            cur = (cur as Record<string, unknown>)[seg];
          } else {
            return null;
          }
        }
        return cur as T;
      }
      const col = db.collection<{ _id: string }>(colName);
      if (parts.length === 1) {
        const limitToLast = Number(query.get('limitToLast') || 0);
        const cursor = col.find({}).sort({ _id: limitToLast > 0 ? -1 : 1 });
        if (limitToLast > 0) cursor.limit(limitToLast);
        const docs = await cursor.toArray();
        if (limitToLast > 0) docs.reverse();
        const result: Record<string, unknown> = {};
        for (const d of docs) {
          result[String(d._id)] = stripMongoId(d as unknown as Record<string, unknown>);
        }
        return result as T;
      }
      const doc = (await col.findOne({ _id: parts[1] })) as Record<string, unknown> | null;
      if (!doc) return null;
      let cur: unknown = stripMongoId(doc);
      for (const seg of parts.slice(2)) {
        if (cur && typeof cur === 'object' && seg in (cur as Record<string, unknown>)) {
          cur = (cur as Record<string, unknown>)[seg];
        } else {
          return null;
        }
      }
      return cur as T;
    } catch {
      return null;
    }
  }
  try {
    const res = await fetch(buildRtdbUrl(subPath), { method: 'GET' });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

async function rtdbPut(subPath: string, payload: unknown): Promise<boolean> {
  const db = await getMongoDb();
  if (db) {
    try {
      const { parts } = splitRtdbPath(subPath);
      if (parts.length === 0) return false;
      const colName = parts[0];
      if (colName === 'settings') {
        if (parts.length === 1) {
          const clean = (sanitizeMongoValue(payload) as Record<string, unknown>) || {};
          await db.collection<{ _id: string }>('settings').replaceOne({ _id: 'global' }, { _id: 'global', ...clean }, { upsert: true });
          return true;
        }
        await db.collection<{ _id: string }>('settings').updateOne(
          { _id: 'global' },
          { $set: { [parts.slice(1).join('.')]: sanitizeMongoValue(payload) } },
          { upsert: true }
        );
        return true;
      }
      if (parts.length === 2) {
        const clean = (sanitizeMongoValue(payload) as Record<string, unknown>) || {};
        await db.collection<{ _id: string }>(colName).replaceOne({ _id: parts[1] }, { _id: parts[1], ...clean }, { upsert: true });
        return true;
      }
      if (parts.length > 2) {
        await db.collection<{ _id: string }>(colName).updateOne(
          { _id: parts[1] },
          { $set: { [parts.slice(2).join('.')]: sanitizeMongoValue(payload) } },
          { upsert: true }
        );
        return true;
      }
      return false;
    } catch {
      return false;
    }
  }
  try {
    const res = await fetch(buildRtdbUrl(subPath), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return res.ok;
  } catch {
    return false;
  }
}

async function rtdbPatch(subPath: string, payload: unknown): Promise<boolean> {
  const db = await getMongoDb();
  if (db) {
    try {
      const { parts } = splitRtdbPath(subPath);
      if (parts.length === 0 || !payload || typeof payload !== 'object') return false;
      const colName = parts[0];
      const setDoc: Record<string, unknown> = {};
      const prefix = colName === 'settings' ? parts.slice(1).join('.') : parts.slice(2).join('.');
      for (const [k, v] of Object.entries(payload as Record<string, unknown>)) {
        const keyPath = [prefix, k].filter(Boolean).join('.').replace(/\//g, '.');
        if (!keyPath || keyPath.startsWith('$')) continue;
        setDoc[keyPath] = sanitizeMongoValue(v);
      }
      if (Object.keys(setDoc).length === 0) return true;
      const docId = colName === 'settings' ? 'global' : parts[1];
      if (!docId) return false;
      await db.collection<{ _id: string }>(colName).updateOne({ _id: docId }, { $set: setDoc }, { upsert: true });
      return true;
    } catch {
      return false;
    }
  }
  try {
    const res = await fetch(buildRtdbUrl(subPath), {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return res.ok;
  } catch {
    return false;
  }
}

async function rtdbPost(subPath: string, payload: unknown): Promise<string | null> {
  const db = await getMongoDb();
  if (db) {
    try {
      const { parts } = splitRtdbPath(subPath);
      if (parts.length === 0) return null;
      const newId = `m_${String(Date.now()).padStart(13, '0')}_${crypto.randomBytes(4).toString('hex')}`;
      const colName = parts[0];
      if (colName === 'settings') {
        const keyPath = [...parts.slice(1), newId].join('.');
        await db.collection<{ _id: string }>('settings').updateOne(
          { _id: 'global' },
          { $set: { [keyPath]: sanitizeMongoValue(payload) } },
          { upsert: true }
        );
        return newId;
      }
      if (parts.length === 1) {
        const clean = (sanitizeMongoValue(payload) as Record<string, unknown>) || {};
        await db.collection<{ _id: string }>(colName).insertOne({ _id: newId, ...clean });
        return newId;
      }
      const keyPath = [...parts.slice(2), newId].join('.');
      await db.collection<{ _id: string }>(colName).updateOne(
        { _id: parts[1] },
        { $set: { [keyPath]: sanitizeMongoValue(payload) } },
        { upsert: true }
      );
      return newId;
    } catch {
      return null;
    }
  }
  try {
    const res = await fetch(buildRtdbUrl(subPath), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { name?: string };
    return data.name || null;
  } catch {
    return null;
  }
}

async function sendTelegramToChat(
  chatId: string,
  text: string,
  replyMarkup?: Record<string, unknown>
): Promise<boolean> {
  if (!BOT_TOKEN || !chatId) return false;
  try {
    const body: Record<string, unknown> = {
      chat_id: chatId,
      text,
      parse_mode: 'HTML',
      disable_web_page_preview: true,
    };
    if (replyMarkup) {
      body.reply_markup = replyMarkup;
    }
    const res = await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/sendMessage`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    return res.ok;
  } catch {
    return false;
  }
}

function parseChannelTarget(raw: string): string {
  const val = raw.trim();
  if (!val) return '';
  const priv = val.match(/t\.me\/c\/(\d+)/i);
  if (priv) return `-100${priv[1]}`;
  const pub = val.match(/t\.me\/([A-Za-z0-9_]{4,})/i);
  if (pub && !['c', 's', 'joinchat', 'addstickers'].includes(pub[1].toLowerCase())) {
    return `@${pub[1]}`;
  }
  if (/^\d+$/.test(val)) return `-100${val}`;
  return val;
}

async function sendChannelOrOwnerNotification(
  channelId: string,
  text: string,
  replyMarkup?: Record<string, unknown>
): Promise<boolean> {
  const cleanChannel = parseChannelTarget(channelId);
  if (cleanChannel) {
    const sentToChannel = await sendTelegramToChat(cleanChannel, text, replyMarkup);
    if (sentToChannel) return true;
  }
  const hint = cleanChannel
    ? `\n\n<i>⚠️ Channel <code>${escapeHtml(cleanChannel)}</code> send failed. Ensure bot wahan Admin hai.</i>`
    : '\n\n<i>💡 2nd channel pe bhejne ke liye apne channel mein bot ko Admin bana kar wahin <code>/setnotify</code> likhein.</i>';
  return sendTelegramToChat(OWNER_ID, text + hint, replyMarkup);
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function getApprovalChannelTarget(settings: Record<string, unknown> | null): string {
  return String(
    settings?.notificationChannelId ||
      NOTIFICATION_CHANNEL_ID ||
      settings?.feedbackChannelId ||
      FEEDBACK_CHANNEL_ID ||
      settings?.feedbackChannelUrl ||
      FEEDBACK_CHANNEL_URL ||
      ''
  ).trim();
}

function getClientIp(req: Request): string {
  const xff = req.get('x-forwarded-for') || '';
  if (xff) {
    return xff.split(',')[0].trim().slice(0, 64);
  }
  return (req.ip || 'Unknown').slice(0, 64);
}

function describeUserAgent(ua: string): string {
  const s = ua || '';
  let osLabel = 'Desktop';
  if (/android/i.test(s)) osLabel = 'Android Mobile';
  else if (/iphone|ipad|ipod/i.test(s)) osLabel = 'iPhone / iOS';
  else if (/windows/i.test(s)) osLabel = 'Windows PC';
  else if (/macintosh|mac os/i.test(s)) osLabel = 'Mac';
  else if (/linux/i.test(s)) osLabel = 'Linux';

  let browserLabel = 'Browser';
  if (/edg/i.test(s)) browserLabel = 'Edge';
  else if (/opr|opera/i.test(s)) browserLabel = 'Opera';
  else if (/chrome|crios/i.test(s)) browserLabel = 'Chrome';
  else if (/firefox|fxios/i.test(s)) browserLabel = 'Firefox';
  else if (/safari/i.test(s)) browserLabel = 'Safari';
  return `${osLabel} · ${browserLabel}`;
}

function sanitizeUserKey(raw: string): string {
  const trimmed = raw.trim();
  if (/^\d{5,20}$/.test(trimmed)) {
    return trimmed;
  }
  return trimmed
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '_')
    .replace(/_+/g, '_')
    .slice(0, 64) || 'guest_user';
}

function getEffectiveBaseUrl(req: Request): string {
  if (BASE_URL && !BASE_URL.includes('MY_APP_URL')) {
    return BASE_URL;
  }
  const proto = req.get('x-forwarded-proto') || req.protocol || 'https';
  const host = req.get('x-forwarded-host') || req.get('host') || `localhost:${PORT}`;
  return `${proto}://${host}`;
}

async function getActivePasswordInfo(): Promise<{ password: string; updatedAt: number }> {
  const settings = await rtdbGet<Record<string, unknown>>('settings');
  const rtdbPass = settings && typeof settings.userPassword === 'string' ? settings.userPassword.trim() : '';
  const rtdbUpdatedAt = settings && Number(settings.passwordUpdatedAt) ? Number(settings.passwordUpdatedAt) : 0;

  // If Firebase explicitly holds a non-empty password, use it; if Firebase explicitly cleared it,
  // respect offpass when passwordUpdatedAt > 0, else fallback to SITE_ACCESS_PASSWORD env var.
  if (rtdbPass) {
    return { password: rtdbPass, updatedAt: rtdbUpdatedAt || 1 };
  }
  if (settings && Object.prototype.hasOwnProperty.call(settings, 'userPassword') && settings.userPassword === '') {
    return { password: '', updatedAt: rtdbUpdatedAt };
  }
  if (SITE_ACCESS_PASSWORD) {
    return { password: SITE_ACCESS_PASSWORD, updatedAt: rtdbUpdatedAt || 1 };
  }
  return { password: '', updatedAt: rtdbUpdatedAt };
}

const ISO_LANG_MAP: Record<string, string> = {
  hi: 'Hindi',
  en: 'English',
  ta: 'Tamil',
  te: 'Telugu',
  ml: 'Malayalam',
  kn: 'Kannada',
  bn: 'Bengali',
  mr: 'Marathi',
  pa: 'Punjabi',
  ja: 'Japanese',
  ko: 'Korean',
  es: 'Spanish',
  fr: 'French',
  zh: 'Chinese',
};

function cleanRawMovieTitle(raw: string): string {
  return raw
    .replace(/https?:\/\/\S+/gi, ' ')
    .replace(/@[A-Za-z0-9_]+/g, ' ')
    .replace(/#[A-Za-z0-9_]+/g, ' ')
    .replace(/(?:©|\(c\)|by)\s*[A-Za-z0-9_.*™-]+/gi, ' ')
    .replace(/\.[a-zA-Z0-9]{2,4}$/i, '')
    .replace(/\[[^\]]*\]|\([^)]*\)|\{[^}]*\}/g, ' ')
    .replace(/\b\d+(?:\.\d+)?\s*(?:gb|mb|kb)\b/gi, ' ')
    .replace(/\bS\d{1,2}\s*E\d{1,3}\b/gi, ' ')
    .replace(/\bSeason\s*\d+(?:\s*[-–]\s*\d+)?\b/gi, ' ')
    .replace(/\b(?:19|20)\d{2}\b/g, ' ')
    .replace(/[._|/\\~*+™©®💎🎬🔥✨🎥📽️🍿]+/g, ' ')
    .replace(
      /\b(480p|720p|780p|1080p|2160p|4k|uhd|fhd|hd|sd|mp4|mkv|avi|mov|webm|web-dl|webdl|webrip|hdrip|bluray|bdrip|brrip|camrip|hdcam|hdtc|hevc|x264|x265|10bit|ds4|dd5\.?1|ddp5\.?1|esub|esubs|dual|multi|audio|hindi|hin|english|eng|bangla|bengali|tamil|telugu|malayalam|kannada|marathi|punjabi|rk2xbotz|spymoviebotz|moviesdrive|botz|tm)\b/gi,
      ' '
    )
    .replace(/\s+/g, ' ')
    .trim();
}

function parseFileLangAndQuality(raw: string, caption = ''): { language: string; quality: string; year: string; format: string } {
  const combined = `${raw} ${caption}`.trim();
  const yearMatch = combined.match(/\b((?:19|20)\d{2})\b/);
  const year = yearMatch ? yearMatch[1] : '2025';
  const extMatch = raw.trim().match(/\.([a-zA-Z0-9]{2,5})$/);
  const format = extMatch ? extMatch[1].toUpperCase() : 'MP4';

  const langChecks: Array<[string, RegExp]> = [
    ['Multi', /\b(multi|dual[\s._-]?audio)\b/i],
    ['Hindi', /\b(hindi|hin)\b/i],
    ['English', /\b(english|eng)\b/i],
    ['Bangla', /\b(bangla|bengali|ben)\b/i],
    ['Tamil', /\b(tamil|tam)\b/i],
    ['Telugu', /\b(telugu|tel)\b/i],
    ['Malayalam', /\b(malayalam|mal)\b/i],
    ['Kannada', /\b(kannada|kan)\b/i],
  ];
  const matchedLangs: string[] = [];
  for (const [label, re] of langChecks) {
    if (re.test(combined)) {
      if (label === 'Multi') {
        matchedLangs.length = 0;
        matchedLangs.push('Multi');
        break;
      }
      if (!matchedLangs.includes(label)) matchedLangs.push(label);
    }
  }
  const language = matchedLangs.length >= 2 ? matchedLangs.slice(0, 2).join(' + ') : matchedLangs[0] || 'Hindi';

  let quality = '720p';
  if (/\b(2160p|4k|uhd)\b/i.test(combined)) quality = '4K';
  else if (/\b(1080p|fhd)\b/i.test(combined)) quality = '1080p';
  else if (/\b(720p|780p|hd)\b/i.test(combined)) quality = '720p';
  else if (/\b(480p|sd)\b/i.test(combined)) quality = '480p';

  return { language, quality, year, format };
}

function formatTmdbRuntime(runtimeVal: unknown): string {
  const mins = Number(runtimeVal);
  if (!Number.isFinite(mins) || mins <= 0) return '';
  const total = Math.round(mins);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? (m > 0 ? `${h}h ${m}m` : `${h}h`) : `${m} min`;
}

const ADULT_18_RE =
  /(?:18\+|18\s*plus|adult\+\+|\badult\b|\bullu\b|\batrangii?\b|\balt\s*balaji\b|\bkooku\b|\bprime\s*play\b|\bnuefliks\b|\bvoovi\b|\bhot\s*shots\b|\bbesharams\b|\bmood\s*x\b|\brabbit\b|\bflick\s*zone\b|\buncut\b|\berotic\b|\bsoftcore\b|\br18\b|\bxxx\b|\bxx\b|\bporn\b|\bnsfw\b|\bnude\b|\bsex\b|\bsexy\b|\bbhabhi\b|\baunty\b|\bsteamy\b|\bseduction\b|\bintimate\b|\blingerie\b|\bbikini\b|\bonlyfans\b|\bmms\b|\bchudai\b|\bsuhagraat\b|\bstepmom\b|\bstepsis\b|\bmilf\b|\bhentai\b|\becchi\b|\bhot\s*video\b|\bhot\s*scene\b|\bkissing\b|\bfifty\s+shades\b|\bhunterr\b)/i;

function isAdult18Hint(...parts: Array<unknown>): boolean {
  return ADULT_18_RE.test(parts.map((p) => String(p || '')).join(' '));
}

async function fetchTmdbMetadataNode(title: string, year: string, language: string, rawHint = '') {
  if (!TMDB_API_KEY) return null;
  const cleaned = cleanRawMovieTitle(title) || title.trim();
  const isAdultHint = isAdult18Hint(title, rawHint);
  const words = cleaned.split(/\s+/).filter((w) => w.length >= 2);
  const queries: string[] = [cleaned];
  if (words.length >= 3) {
    queries.push(words.slice(0, 3).join(' '));
    queries.push(words.slice(-3).join(' '));
    queries.push(words.slice(0, 2).join(' '));
  }

  let results: Array<Record<string, unknown>> = [];
  for (const q of queries.slice(0, 5)) {
    if (!q || q.length < 2) continue;
    try {
      const url = new URL('https://api.themoviedb.org/3/search/multi');
      url.searchParams.set('api_key', TMDB_API_KEY);
      url.searchParams.set('query', q);
      url.searchParams.set('include_adult', isAdultHint ? 'true' : 'false');
      const res = await fetch(url.toString());
      if (!res.ok) continue;
      const data = (await res.json()) as { results?: Array<Record<string, unknown>> };
      const filtered = (data.results || []).filter(
        (r) => r.media_type === 'movie' || r.media_type === 'tv'
      );
      if (filtered.length > 0) {
        results = filtered;
        break;
      }
    } catch {
      // Try next candidate
    }
  }
  if (results.length === 0) return null;

  let best = results[0];
  if (year) {
    const byYear = results.find((r) =>
      String(r.release_date || r.first_air_date || '').startsWith(year)
    );
    if (byYear) best = byYear;
  }

  const mediaType = best.media_type === 'tv' ? 'tv' : 'movie';
  const tmdbId = Number(best.id || 0);
  let full: Record<string, unknown> = {};
  if (tmdbId > 0) {
    try {
      const detailUrl = new URL(`https://api.themoviedb.org/3/${mediaType}/${tmdbId}`);
      detailUrl.searchParams.set('api_key', TMDB_API_KEY);
      detailUrl.searchParams.set('append_to_response', 'credits,external_ids');
      const dRes = await fetch(detailUrl.toString());
      if (dRes.ok) {
        full = (await dRes.json()) as Record<string, unknown>;
      }
    } catch {
      // Use search payload
    }
  }

  const merged: Record<string, unknown> = { ...best, ...full };
  const posterPath = String(merged.poster_path || '');
  const backdropPath = String(merged.backdrop_path || '');
  const poster = posterPath ? `https://image.tmdb.org/t/p/w500${posterPath}` : '';
  const backdrop = backdropPath
    ? `https://image.tmdb.org/t/p/w1280${backdropPath}`
    : posterPath
    ? `https://image.tmdb.org/t/p/w1280${posterPath}`
    : '';

  const credits = (merged.credits && typeof merged.credits === 'object' ? merged.credits : {}) as Record<string, unknown>;
  const castArr = Array.isArray(credits.cast) ? (credits.cast as Array<Record<string, unknown>>) : [];
  const crewArr = Array.isArray(credits.crew) ? (credits.crew as Array<Record<string, unknown>>) : [];
  const cast = castArr
    .map((c) => String(c?.name || '').trim())
    .filter(Boolean)
    .slice(0, 6)
    .join(', ');
  const director = crewArr
    .filter((c) => c?.job === 'Director' && c?.name)
    .map((c) => String(c.name))
    .slice(0, 2)
    .join(', ');
  const writer = crewArr
    .filter((c) => (c?.job === 'Writer' || c?.job === 'Screenplay' || c?.department === 'Writing') && c?.name)
    .map((c) => String(c.name))
    .filter((v, idx, arr) => arr.indexOf(v) === idx)
    .slice(0, 3)
    .join(', ');

  const genresArr = Array.isArray(merged.genres)
    ? (merged.genres as Array<Record<string, unknown>>).map((g) => String(g?.name || '')).filter(Boolean)
    : [];
  const countriesArr = Array.isArray(merged.production_countries)
    ? (merged.production_countries as Array<Record<string, unknown>>).map((c) => String(c?.name || '')).filter(Boolean)
    : [];
  const origCode = String(merged.original_language || '').toLowerCase();
  const originalLanguage = ISO_LANG_MAP[origCode] || language || origCode.toUpperCase();

  const rawRuntime =
    merged.runtime ||
    (Array.isArray(merged.episode_run_time) && merged.episode_run_time[0]) ||
    0;
  const runtimeMinutes = Number(rawRuntime) || 0;
  const runtime = formatTmdbRuntime(runtimeMinutes);

  const extIds = (merged.external_ids && typeof merged.external_ids === 'object' ? merged.external_ids : {}) as Record<string, unknown>;
  const imdbId = String(merged.imdb_id || extIds.imdb_id || '').trim();
  const rawVote = Number(merged.vote_average || 0);
  const rating = rawVote > 0 ? Math.round(rawVote * 10) / 10 : 7.8;

  const relDate = String(merged.release_date || merged.first_air_date || '');
  const resolvedYear = relDate.length >= 4 ? relDate.slice(0, 4) : year;

  let category = 'Bollywood';
  const genreIds = Array.isArray(merged.genre_ids)
    ? (merged.genre_ids as number[])
    : Array.isArray(merged.genres)
    ? (merged.genres as Array<Record<string, unknown>>).map((g) => Number(g?.id || 0))
    : [];
  if (isAdult18Hint(title, rawHint) || Boolean(merged.adult)) category = '18+';
  else if (genreIds.includes(16)) category = 'Anime';
  else if (mediaType === 'tv' || merged.first_air_date) category = 'Web Series';
  else if (origCode === 'hi') category = 'Bollywood';
  else if (['ta', 'te', 'ml', 'kn'].includes(origCode)) category = 'South';
  else if (origCode === 'bn') category = 'Bangla';
  else if (origCode === 'en') category = 'Hollywood';

  return {
    title: String(merged.title || merged.name || cleaned),
    year: resolvedYear,
    rating,
    imdbRating: rating,
    imdbId,
    poster,
    backdrop,
    overview: String(merged.overview || '').trim(),
    category,
    genres: genresArr.slice(0, 4).join(', ') || category,
    country: countriesArr.slice(0, 2).join(', '),
    originalLanguage,
    cast,
    director,
    writer,
    runtime,
    runtimeMinutes,
    tmdbId,
  };
}

let catalogSyncInFlight = false;
let lastCatalogSyncAt = 0;

async function syncFirebaseCatalogWithTmdb(force = false): Promise<{ scanned: number; enriched: number; throttled?: boolean }> {
  if (!TMDB_API_KEY) {
    return { scanned: 0, enriched: 0 };
  }
  const now = Date.now();
  if (catalogSyncInFlight || (!force && now - lastCatalogSyncAt < 15000)) {
    return { scanned: 0, enriched: 0, throttled: true };
  }
  catalogSyncInFlight = true;
  lastCatalogSyncAt = now;
  try {
    const rawMovies = force
      ? await rtdbGet<Record<string, Record<string, unknown>>>('movies')
      : await rtdbGet<Record<string, Record<string, unknown>>>('movies?orderBy=%22%24key%22&limitToLast=40');
    if (!rawMovies || typeof rawMovies !== 'object') {
      return { scanned: 0, enriched: 0 };
    }
    const entries = Object.entries(rawMovies).filter(([, v]) => v && typeof v === 'object');
    entries.sort((a, b) => Number(b[1].createdAt || 0) - Number(a[1].createdAt || 0));

    let enriched = 0;
    const targets = entries.filter(([, item]) => {
      if (force) return true;
      if (item.tmdbSynced || item.tmdbSyncedAttempted) return false;
      const hasMeta =
        Boolean(item.cast) &&
        Boolean(item.runtime) &&
        Boolean(item.imdbRating || item.imdbId) &&
        Boolean(item.language) &&
        Boolean(item.quality);
      return !hasMeta;
    }).slice(0, 25);

    for (const [key, item] of targets) {
      const rawName = String(item.file_name || item.fileName || item.title || item.name || '').trim();
      if (!rawName) continue;
      const parsed = parseFileLangAndQuality(rawName, String(item.caption || ''));
      const lang = String(item.language || parsed.language);
      const qual = String(item.quality || parsed.quality);
      const yr = String(item.year || parsed.year);
      const captionText = String(item.caption || '');
      const tmdb = await fetchTmdbMetadataNode(rawName, yr, lang, captionText);
      const patch: Record<string, unknown> = {
        language: lang,
        quality: qual,
        format: String(item.format || parsed.format),
        tmdbSyncedAttempted: true,
        tmdbSyncedAt: Date.now(),
      };
      if (tmdb) {
        const existingCat = String(item.category || '').trim();
        const is18Hint = isAdult18Hint(rawName, captionText, item.genres);
        const keepManual = Boolean(item.manualCategory && existingCat);
        const normalizedExisting =
          existingCat.toLowerCase() === '18' || existingCat.toLowerCase() === '18+' || existingCat.toLowerCase() === 'adult' || existingCat.toLowerCase() === 'adult++'
            ? '18+'
            : existingCat;
        const resolvedCat = keepManual ? normalizedExisting : is18Hint ? '18+' : tmdb.category;
        patch.title = tmdb.title;
        patch.year = tmdb.year;
        patch.rating = tmdb.rating;
        patch.imdbRating = tmdb.imdbRating;
        patch.imdbId = tmdb.imdbId;
        patch.cast = tmdb.cast;
        patch.director = tmdb.director;
        patch.writer = tmdb.writer;
        patch.runtime = tmdb.runtime;
        patch.runtimeMinutes = tmdb.runtimeMinutes;
        patch.category = resolvedCat;
        patch.genres = tmdb.genres;
        patch.country = tmdb.country;
        patch.originalLanguage = tmdb.originalLanguage;
        patch.tmdbId = tmdb.tmdbId;
        patch.tmdbSynced = true;
        if (tmdb.poster) patch.poster = tmdb.poster;
        if (tmdb.backdrop) patch.backdrop = tmdb.backdrop;
        if (tmdb.overview) patch.overview = tmdb.overview;
      }
      const ok = await rtdbPatch(`movies/${key}`, patch);
      if (ok && tmdb) enriched += 1;
    }
    return { scanned: entries.length, enriched };
  } finally {
    catalogSyncInFlight = false;
  }
}

async function createApp() {
  const app = express();
  app.set('trust proxy', 1);
  app.use((req, res, next) => {
    res.setHeader('Access-Control-Allow-Origin', '*');
    res.setHeader('Access-Control-Allow-Methods', 'GET, POST, HEAD, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization, Range');
    res.setHeader('Access-Control-Expose-Headers', 'Content-Range, Content-Length, Accept-Ranges');
    if (req.method === 'OPTIONS') {
      return res.sendStatus(204);
    }
    return next();
  });
  app.use(
    express.json({
      limit: '1mb',
      verify: (req, _res, buf) => {
        (req as Request & { rawBody?: Buffer }).rawBody = buf;
      },
    })
  );

  app.get('/health', (_req: Request, res: Response) => {
    res.json({ status: 'ok', service: 'hot-in-hot-web', dbMode: getDbMode(), timestamp: Date.now() });
  });

  app.get('/api/catalog', async (req: Request, res: Response) => {
    const tail = Math.max(0, Math.min(100, Number(req.query.tail || 0) || 0));
    const limit = Math.max(0, Math.min(1000, Number(req.query.limit || 0) || 0));
    const before = Math.max(0, Number(req.query.before || 0) || 0);

    const db = await getMongoDb();
    let movies: Record<string, Record<string, unknown>> = {};
    let nextBefore = 0;

    if (db) {
      const col = db.collection<{ _id: string; createdAt?: number }>('movies');
      if (tail > 0) {
        const docs = await col.find({}).sort({ createdAt: -1 }).limit(tail).toArray();
        for (const d of docs) {
          movies[String(d._id)] = stripMongoId(d as unknown as Record<string, unknown>) || {};
        }
        return res.json({ ok: true, dbMode: 'mongodb', movies });
      }
      const query = before > 0 ? { createdAt: { $lt: before } } : {};
      const cursor = col.find(query).sort({ createdAt: -1 });
      if (limit > 0) cursor.limit(limit);
      const docs = await cursor.toArray();
      for (const d of docs) {
        movies[String(d._id)] = stripMongoId(d as unknown as Record<string, unknown>) || {};
      }
      if (limit > 0 && docs.length >= limit) {
        const pos = docs.map((d) => Number(d.createdAt || 0)).filter((n) => n > 0);
        if (pos.length > 0) nextBefore = Math.min(...pos);
      }
    } else if (tail > 0) {
      movies = (await rtdbGet<Record<string, Record<string, unknown>>>(`movies?orderBy=%22%24key%22&limitToLast=${tail}`)) || {};
      return res.json({ ok: true, dbMode: 'firebase', movies });
    } else {
      movies = (await rtdbGet<Record<string, Record<string, unknown>>>('movies')) || {};
    }

    if (before > 0) {
      return res.json({ ok: true, dbMode: getDbMode(), movies, nextBefore });
    }

    const [categories, rawSettings] = await Promise.all([
      rtdbGet<Record<string, unknown>>('categories'),
      rtdbGet<Record<string, unknown>>('settings'),
    ]);

    const safeKeys = [
      'baseUrl',
      'botUsername',
      'upiId',
      'paymentQrUrl',
      'paymentQrImageUrl',
      'howToVerifyUrl',
      'howToVerifyVideoUrl',
      'adminWhatsappNumber',
      'adminTelegramUsername',
      'telegramChannelUrl',
      'instagramUrl',
      'feedbackChannelUrl',
      'premiumEnabled',
      'verificationEnabled',
      'freeVideoLimit',
      'premiumDailyLimit',
      'cashfreeAppId',
      'cashfreeEnv',
      'razorpayKeyId',
      'passwordUpdatedAt',
      'userSongs',
      'commentNotice',
    ];
    const safeSettings: Record<string, unknown> = { freeDelayDays: 0 };
    if (rawSettings && typeof rawSettings === 'object') {
      for (const k of safeKeys) {
        if (k in rawSettings) safeSettings[k] = rawSettings[k];
      }
    }

    return res.json({
      ok: true,
      dbMode: getDbMode(),
      movies,
      categories: categories || {},
      settings: safeSettings,
      nextBefore,
    });
  });

  app.post('/api/catalog/sync', async (_req: Request, res: Response) => {
    if (!TMDB_API_KEY) {
      return res.json({ ok: false, enriched: 0, message: 'TMDB_API_KEY not configured.' });
    }
    const result = await syncFirebaseCatalogWithTmdb(false);
    return res.json({ ok: true, ...result });
  });

  app.get('/api/config', async (_req: Request, res: Response) => {
    const [settings, passInfo] = await Promise.all([
      rtdbGet<Record<string, unknown>>('settings'),
      getActivePasswordInfo(),
    ]);
    const [rzp, cf] = await Promise.all([
      getRazorpayCredentials(settings),
      getCashfreeCredentials(settings),
    ]);
    const { freeLimit, dailyLimit } = getQuotaLimitsFromSettings(settings);

    const premiumEnabled =
      settings && typeof settings.premiumEnabled === 'boolean'
        ? settings.premiumEnabled
        : PREMIUM_ENABLED;
    const verificationEnabled =
      settings && typeof settings.verificationEnabled === 'boolean'
        ? settings.verificationEnabled
        : VERIFICATION_ENABLED;

    res.json({
      passwordRequired: Boolean(passInfo.password),
      passwordUpdatedAt: passInfo.updatedAt,
      premiumEnabled,
      verificationEnabled,
      freeDelayDays: 0,
      freeVideoLimit: freeLimit,
      premiumDailyLimit: dailyLimit,
      cashfreeEnabled: Boolean(cf.appId && cf.secretKey),
      cashfreeEnv: cf.env,
      razorpayEnabled: Boolean(rzp.keyId && rzp.keySecret),
      razorpayKeyId: rzp.keyId && rzp.keySecret ? rzp.keyId : '',
      upiId: String(settings?.upiId || UPI_ID || ''),
      paymentQrImageUrl: String(settings?.paymentQrUrl || PAYMENT_QR_IMAGE_URL || ''),
      howToVerifyVideoUrl: String(settings?.howToVerifyUrl || HOW_TO_VERIFY_VIDEO_URL || ''),
      adminWhatsappNumber: String(settings?.adminWhatsappNumber || ADMIN_WHATSAPP_NUMBER || '').replace(/[^0-9]/g, ''),
      adminTelegramUsername: String(settings?.adminTelegramUsername || ADMIN_TELEGRAM_USERNAME || 'Prime_Movie_Request_bot').replace(/^@/, ''),
      telegramChannelUrl: String(settings?.telegramChannelUrl || TELEGRAM_CHANNEL_URL || 'https://t.me/Prime_Movie_YT_Group'),
      instagramUrl: String(settings?.instagramUrl || INSTAGRAM_URL || ''),
      feedbackChannelUrl: String(settings?.feedbackChannelUrl || FEEDBACK_CHANNEL_URL || ''),
      botUsername: String(settings?.botUsername || BOT_USERNAME || '').replace(/^@/, ''),
      baseUrl: String(settings?.baseUrl || (BASE_URL && !BASE_URL.includes('MY_APP_URL') ? BASE_URL : '') || '').replace(/\/+$/, ''),
      firebaseDbUrl: FIREBASE_DB_URL,
      dbMode: getDbMode(),
      commentNotice: String(settings?.commentNotice || ''),
    });
  });

  app.post('/api/password/verify', async (req: Request, res: Response) => {
    const candidate = typeof req.body?.password === 'string' ? req.body.password.trim() : '';
    const rawUserKey = typeof req.body?.userKey === 'string' ? req.body.userKey.trim() : '';
    const siteOrigin = typeof req.body?.origin === 'string' ? req.body.origin.trim().slice(0, 120) : '';
    const { password, updatedAt } = await getActivePasswordInfo();

    if (!password) {
      const token = createSignedToken({ unlocked: true, updatedAt, iat: Date.now() });
      return res.json({ valid: true, token, updatedAt });
    }

    if (!candidate || !timingSafeMatch(candidate, password)) {
      return res.status(401).json({ valid: false, message: 'Incorrect access password.' });
    }

    const nowMs = Date.now();
    const token = createSignedToken({ unlocked: true, updatedAt, iat: nowMs });
    const clientIp = getClientIp(req);
    const deviceLabel = describeUserAgent(req.get('user-agent') || '');

    void (async () => {
      try {
        const cleanKey = rawUserKey ? sanitizeUserKey(rawUserKey) : '';
        const [settings, existingUser] = await Promise.all([
          rtdbGet<Record<string, unknown>>('settings'),
          cleanKey ? rtdbGet<Partial<LocalUserRecord>>(`users/${cleanKey}`) : Promise.resolve(null),
        ]);
        const memberLine = existingUser
          ? `${escapeHtml(String(existingUser.name || cleanKey))}${existingUser.email ? ` (${escapeHtml(String(existingUser.email))})` : ''}`
          : 'Not signed into Member Profile yet';
        await rtdbPost('login_logs', {
          type: 'password_unlock',
          userKey: cleanKey,
          memberName: existingUser?.name || '',
          memberEmail: existingUser?.email || '',
          device: deviceLabel,
          ip: clientIp,
          origin: siteOrigin,
          createdAt: nowMs,
        });
        const formattedTime = new Date(nowMs).toUTCString();
        const alertText = [
          '<b>🔐 Website Password Login</b>',
          '<b>Status:</b> ✅ Unlocked Successfully',
          `<b>Password Used:</b> <code>${escapeHtml(candidate)}</code>`,
          `<b>Member Profile:</b> ${memberLine}`,
          `<b>Device:</b> ${escapeHtml(deviceLabel)}`,
          `<b>IP Address:</b> <code>${escapeHtml(clientIp)}</code>`,
          siteOrigin ? `<b>Website:</b> ${escapeHtml(siteOrigin)}` : '',
          `<b>Time:</b> ${escapeHtml(formattedTime)}`,
        ]
          .filter(Boolean)
          .join('\n');
        await sendChannelOrOwnerNotification(getApprovalChannelTarget(settings), alertText);
      } catch {
        // Non-blocking notification
      }
    })();

    return res.json({ valid: true, token, updatedAt });
  });

  app.get('/api/password/status', async (req: Request, res: Response) => {
    const authHeader = req.get('authorization') || '';
    const token = authHeader.startsWith('Bearer ') ? authHeader.slice(7).trim() : '';
    const { password, updatedAt } = await getActivePasswordInfo();

    if (!password) {
      return res.json({ passwordRequired: false, valid: true, updatedAt });
    }
    if (!token) {
      return res.json({ passwordRequired: true, valid: false, updatedAt });
    }
    const decoded = verifySignedToken<{ unlocked?: boolean; updatedAt?: number }>(token);
    const isValid = Boolean(decoded?.unlocked && Number(decoded.updatedAt || 0) >= updatedAt);
    return res.json({ passwordRequired: true, valid: isValid, updatedAt });
  });

  app.post('/api/comment', async (req: Request, res: Response) => {
    const name = typeof req.body?.name === 'string' ? req.body.name.trim().slice(0, 80) : '';
    const comment = typeof req.body?.comment === 'string' ? req.body.comment.trim().slice(0, 1200) : '';
    const source = typeof req.body?.source === 'string' ? req.body.source.trim().slice(0, 40) : 'website';

    if (!name || !comment) {
      return res.status(400).json({ ok: false, message: 'Please enter both your name and comment.' });
    }

    const timestamp = Date.now();
    const record = { name, comment, source, createdAt: timestamp };
    await rtdbPost('comments', record);

    const formattedTime = new Date(timestamp).toUTCString();
    const telegramText = [
      '<b>New Member Request / Comment</b>',
      `<b>From:</b> ${escapeHtml(name)}`,
      `<b>Source:</b> ${escapeHtml(source)}`,
      `<b>Time:</b> ${escapeHtml(formattedTime)}`,
      '',
      `<b>Message:</b>\n${escapeHtml(comment)}`,
    ].join('\n');

    const settings = await rtdbGet<Record<string, unknown>>('settings');
    const feedbackTarget = String(
      settings?.feedbackChannelId ||
        FEEDBACK_CHANNEL_ID ||
        settings?.notificationChannelId ||
        NOTIFICATION_CHANNEL_ID ||
        settings?.feedbackChannelUrl ||
        FEEDBACK_CHANNEL_URL ||
        ''
    ).trim();
    const forwarded = await sendChannelOrOwnerNotification(feedbackTarget, telegramText);

    return res.json({
      ok: true,
      forwarded,
      message: 'Thank you! Your comment has been received.',
    });
  });

  app.post('/api/verify/create', async (req: Request, res: Response) => {
    const settings = await rtdbGet<Record<string, unknown>>('settings');
    const verificationEnabled =
      settings && typeof settings.verificationEnabled === 'boolean'
        ? settings.verificationEnabled
        : VERIFICATION_ENABLED;
    if (!verificationEnabled) {
      return res.status(403).json({
        ok: false,
        message: 'Shortlink verification is turned OFF by Admin. New uploads require VIP Premium; older uploads are free.',
      });
    }
    let rawShortApi =
      String(settings?.shortlinkApiUrl || '').trim() ||
      SHORTLINK_API_URL ||
      (SHORTLINK_BASE_URL ? `${SHORTLINK_BASE_URL.replace(/\/+$/, '')}/api` : '');
    if (rawShortApi && !/^https?:\/\//i.test(rawShortApi)) {
      rawShortApi = `https://${rawShortApi.replace(/^\/+/, '')}`;
    }
    const shortKey = String(settings?.shortlinkApiKey || '').trim() || SHORTLINK_API_KEY;

    if (!rawShortApi || !shortKey || !isSafeExternalUrl(rawShortApi)) {
      return res.status(503).json({
        ok: false,
        message: 'Verification shortlink provider is not configured. Please buy Premium or contact Admin.',
      });
    }

    const candidates: string[] = [rawShortApi];
    try {
      const u = new URL(rawShortApi);
      if (u.pathname === '' || u.pathname === '/') {
        candidates.push(`${rawShortApi.replace(/\/+$/, '')}/api`);
      }
    } catch {
      // ignore
    }

    const token = crypto.randomBytes(24).toString('hex');
    const createdAt = Date.now();
    const origin = getEffectiveBaseUrl(req);
    const callbackUrl = `${origin}/verify-success?token=${encodeURIComponent(token)}`;
    let shortUrl = '';

    for (const candidateBase of candidates) {
      try {
        const apiUrl = new URL(candidateBase);
        apiUrl.searchParams.set('api', shortKey);
        apiUrl.searchParams.set('url', callbackUrl);
        apiUrl.searchParams.set('format', 'json');
        const resp = await fetch(apiUrl.toString(), {
          method: 'GET',
          headers: {
            'User-Agent': 'Mozilla/5.0 (compatible; HotInHot/1.0)',
            Accept: 'application/json, text/plain, */*',
          },
        });
        if (resp.ok) {
          const text = await resp.text();
          try {
            const json = JSON.parse(text) as Record<string, unknown>;
            const nested = (json.data && typeof json.data === 'object' ? json.data : {}) as Record<string, unknown>;
            const candidate = String(
              json.shortenedUrl ||
                json.short_url ||
                json.shortlink ||
                json.shortUrl ||
                json.url ||
                json.link ||
                nested.shortenedUrl ||
                nested.short_url ||
                nested.shortlink ||
                nested.shortUrl ||
                nested.url ||
                ''
            ).trim();
            if (candidate && isSafeExternalUrl(candidate)) {
              shortUrl = candidate;
              break;
            }
          } catch {
            if (text.trim().startsWith('http') && isSafeExternalUrl(text.trim())) {
              shortUrl = text.trim();
              break;
            }
          }
        }
      } catch {
        // try next candidate
      }
    }

    if (!shortUrl || shortUrl.includes('/verify-success')) {
      return res.status(502).json({
        ok: false,
        message: 'Shortlink generator failed to issue a link. Please try again or choose Premium.',
      });
    }

    const record: VerificationRecord = {
      token,
      createdAt,
      verified: false,
      shortlinkIssued: true,
    };

    localVerifications.set(token, record);
    await rtdbPut(`verifications/${token}`, record);

    return res.json({
      ok: true,
      token,
      shortUrl,
    });
  });

  app.get('/api/verify/callback', async (req: Request, res: Response) => {
    const token = typeof req.query.token === 'string' ? req.query.token.trim() : '';
    if (!token || !/^[a-f0-9]{16,128}$/i.test(token)) {
      return res.status(400).json({ ok: false, message: 'Invalid verification token.' });
    }

    let record = localVerifications.get(token) || (await rtdbGet<VerificationRecord>(`verifications/${token}`));
    if (!record) {
      return res.status(404).json({ ok: false, message: 'Verification session not found or expired.' });
    }
    if (!record.shortlinkIssued) {
      return res.status(403).json({ ok: false, message: 'Verification link was not completed through shortlink.' });
    }

    const now = Date.now();
    const minWaitMs = MIN_VERIFY_SECONDS * 1000;
    if (record.verified) {
      if (record.verifiedAt && now - record.verifiedAt <= 20000 && record.expiresAt && record.expiresAt > now) {
        const passToken = createSignedToken({ token, verifiedAt: record.verifiedAt, expiresAt: record.expiresAt });
        return res.json({ ok: true, token, passToken, verifiedAt: record.verifiedAt, expiresAt: record.expiresAt });
      }
      return res.status(403).json({ ok: false, message: 'This verification link has already been used.' });
    }

    if (!record.createdAt || now - record.createdAt < minWaitMs) {
      return res.status(403).json({
        ok: false,
        message: 'Verification incomplete. Please complete all shortlink steps before returning.',
      });
    }

    const verifiedAt = now;
    const expiresAt = verifiedAt + 12 * 60 * 60 * 1000;
    record = { ...record, verified: true, verifiedAt, expiresAt };
    localVerifications.set(token, record);
    await rtdbPatch(`verifications/${token}`, { verified: true, verifiedAt, expiresAt });

    const passToken = createSignedToken({ token, verifiedAt, expiresAt });
    return res.json({ ok: true, token, passToken, verifiedAt, expiresAt });
  });

  app.get('/api/verify/status', async (req: Request, res: Response) => {
    const passToken = typeof req.query.passToken === 'string' ? req.query.passToken.trim() : '';
    if (!passToken) {
      return res.json({ verified: false });
    }
    const decoded = verifySignedToken<{ verifiedAt?: number; expiresAt?: number }>(passToken);
    if (!decoded || !decoded.expiresAt || Date.now() > decoded.expiresAt) {
      return res.json({ verified: false });
    }
    return res.json({
      verified: true,
      verifiedAt: decoded.verifiedAt,
      expiresAt: decoded.expiresAt,
    });
  });

  app.post('/api/premium/request', async (req: Request, res: Response) => {
    const name = typeof req.body?.name === 'string' ? req.body.name.trim().slice(0, 80) : '';
    const email = typeof req.body?.email === 'string' ? req.body.email.trim().slice(0, 120) : '';
    const telegramUserId = typeof req.body?.telegramUserId === 'string' ? req.body.telegramUserId.trim().slice(0, 40) : '';
    const userKeyInput =
      typeof req.body?.userKey === 'string' && req.body.userKey.trim()
        ? req.body.userKey.trim()
        : telegramUserId || email || name;
    const planLabel = typeof req.body?.planLabel === 'string' ? req.body.planLabel.trim().slice(0, 50) : '1 Month Plan';
    const days = Math.max(1, Math.min(365, Number(req.body?.days) || 30));
    const amount = Math.max(1, Number(req.body?.amount) || 79);
    const utr = typeof req.body?.utr === 'string' ? req.body.utr.trim().slice(0, 60) : '';

    if (!name && !email && !telegramUserId) {
      return res.status(400).json({ ok: false, message: 'Please enter your Telegram User ID, Name, or Email.' });
    }

    const userKey = sanitizeUserKey(userKeyInput);
    const requestId = crypto.randomBytes(6).toString('hex');
    const createdAt = Date.now();

    const payload = {
      requestId,
      userKey,
      telegramUserId,
      name: name || telegramUserId || userKey,
      email,
      planLabel,
      days,
      amount,
      utr: utr || 'Not provided',
      status: 'pending',
      createdAt,
    };

    await rtdbPut(`premium_requests/${requestId}`, payload);

    const telegramText = [
      '<b>New Premium Plan Payment Request</b>',
      `<b>User:</b> ${escapeHtml(payload.name)}`,
      `<b>User Key / ID:</b> <code>${escapeHtml(userKey)}</code>`,
      telegramUserId ? `<b>Telegram ID:</b> <code>${escapeHtml(telegramUserId)}</code>` : '',
      email ? `<b>Email:</b> ${escapeHtml(email)}` : '',
      `<b>Plan:</b> ${escapeHtml(planLabel)} (${days} Days)`,
      `<b>Amount:</b> ₹${amount}`,
      `<b>UTR / Ref:</b> <code>${escapeHtml(payload.utr)}</code>`,
      '',
      `Approve via command:\n<code>/giveprem ${escapeHtml(userKey)} ${days}</code>`,
    ]
      .filter(Boolean)
      .join('\n');

    const replyMarkup = {
      inline_keyboard: [
        [
          { text: `Approve (${days}d)`, callback_data: `approve_prem:${userKey}:${days}:${requestId}` },
          { text: 'Reject', callback_data: `reject_prem:${userKey}:${requestId}` },
        ],
      ],
    };

    const settings = await rtdbGet<Record<string, unknown>>('settings');
    const notifyTarget = String(
      settings?.notificationChannelId ||
        NOTIFICATION_CHANNEL_ID ||
        settings?.feedbackChannelId ||
        FEEDBACK_CHANNEL_ID ||
        settings?.feedbackChannelUrl ||
        FEEDBACK_CHANNEL_URL ||
        ''
    ).trim();
    const notified = await sendChannelOrOwnerNotification(notifyTarget, telegramText, replyMarkup);

    return res.json({
      ok: true,
      requestId,
      userKey,
      notified,
      message: 'Payment confirmation sent to Admin! Your Premium access will activate once approved.',
    });
  });

  app.post('/api/user/auth', async (req: Request, res: Response) => {
    const email = typeof req.body?.email === 'string' ? req.body.email.trim().slice(0, 120) : '';
    const name = typeof req.body?.name === 'string' ? req.body.name.trim().slice(0, 80) : '';
    const telegramUserId = typeof req.body?.telegramUserId === 'string' ? req.body.telegramUserId.trim().slice(0, 40) : '';
    const siteOrigin = typeof req.body?.origin === 'string' ? req.body.origin.trim().slice(0, 120) : '';
    if (!email && !name && !telegramUserId) {
      return res.status(400).json({ ok: false, message: 'Name and Email are required.' });
    }
    const userKey = sanitizeUserKey(telegramUserId || email || name);
    const [rtdbUser, premUser, settings] = await Promise.all([
      rtdbGet<Partial<LocalUserRecord> & { createdAt?: number; loginCount?: number }>(`users/${userKey}`),
      rtdbGet<{ expiresAt?: number; planLabel?: string; active?: boolean }>(`premium_users/${userKey}`),
      rtdbGet<Record<string, unknown>>('settings'),
    ]);
    const existingLocal = localUsers.get(userKey);

    const now = Date.now();
    const expiresAt = Math.max(
      Number(premUser?.expiresAt || 0),
      Number(rtdbUser?.premiumExpiresAt || 0),
      Number(existingLocal?.premiumExpiresAt || 0)
    );
    const isPremium = Boolean(expiresAt > now && (premUser?.active !== false || rtdbUser?.isPremium || existingLocal?.isPremium));
    const { freeLimit, dailyLimit } = getQuotaLimitsFromSettings(settings);
    const quota = extractQuotaSummary(rtdbUser || existingLocal, freeLimit, dailyLimit);

    const profile: LocalUserRecord = {
      userKey,
      name: name || String(rtdbUser?.name || existingLocal?.name || (email ? email.split('@')[0] : 'Member')),
      email: email || String(rtdbUser?.email || existingLocal?.email || ''),
      isPremium,
      premiumPlan: premUser?.planLabel || rtdbUser?.premiumPlan || existingLocal?.premiumPlan,
      premiumExpiresAt: expiresAt || undefined,
      freeVideoIds: quota.freeVideoIds,
      dailyVideoIds: quota.dailyVideoIds,
      dailyDate: quota.dailyDate,
      likedMovies: Array.isArray(rtdbUser?.likedMovies)
        ? rtdbUser!.likedMovies
        : existingLocal?.likedMovies || [],
      watchHistory: Array.isArray(rtdbUser?.watchHistory)
        ? rtdbUser!.watchHistory
        : existingLocal?.watchHistory || [],
    };

    const isNewMember = !rtdbUser;
    const nextLoginCount = Number(rtdbUser?.loginCount || 0) + 1;
    const clientIp = getClientIp(req);
    const deviceLabel = describeUserAgent(req.get('user-agent') || '');

    localUsers.set(userKey, profile);
    await rtdbPatch(`users/${userKey}`, {
      userKey: profile.userKey,
      name: profile.name,
      email: profile.email,
      ...(telegramUserId ? { telegramUserId } : {}),
      createdAt: Number(rtdbUser?.createdAt || now),
      lastLoginAt: now,
      lastDevice: deviceLabel,
      lastIp: clientIp,
      loginCount: nextLoginCount,
      updatedAt: now,
    });

    void (async () => {
      try {
        await rtdbPost('login_logs', {
          type: 'member_profile',
          isNewMember,
          userKey: profile.userKey,
          memberName: profile.name,
          memberEmail: profile.email,
          isPremium,
          device: deviceLabel,
          ip: clientIp,
          origin: siteOrigin,
          createdAt: now,
        });
        const planLine = isPremium
          ? `👑 Active Premium (${escapeHtml(String(profile.premiumPlan || 'VIP'))})`
          : `🆓 Free Member (${quota.freeUsed}/${quota.freeLimit} videos)`;
        const formattedTime = new Date(now).toUTCString();
        const alertText = [
          '<b>👤 Member Profile Login</b>',
          `<b>Member Type:</b> ${isNewMember ? '🆕 New Member' : '🔄 Returning Member'}`,
          `<b>Name:</b> ${escapeHtml(profile.name)}`,
          profile.email ? `<b>Email:</b> <code>${escapeHtml(profile.email)}</code>` : '',
          `<b>Member Key:</b> <code>${escapeHtml(profile.userKey)}</code>`,
          `<b>Plan Status:</b> ${planLine}`,
          `<b>Device:</b> ${escapeHtml(deviceLabel)}`,
          `<b>IP Address:</b> <code>${escapeHtml(clientIp)}</code>`,
          siteOrigin ? `<b>Website:</b> ${escapeHtml(siteOrigin)}` : '',
          `<b>Logins / Likes / Watched:</b> ${nextLoginCount} | ❤️ ${profile.likedMovies.length} | 🎬 ${profile.watchHistory.length}`,
          `<b>Time:</b> ${escapeHtml(formattedTime)}`,
        ]
          .filter(Boolean)
          .join('\n');
        await sendChannelOrOwnerNotification(getApprovalChannelTarget(settings), alertText);
      } catch {
        // Non-blocking notification
      }
    })();

    return res.json({
      ok: true,
      profile: {
        ...profile,
        freeUsed: quota.freeUsed,
        freeLimit: quota.freeLimit,
        dailyUsed: quota.dailyUsed,
        dailyLimit: quota.dailyLimit,
      },
    });
  });

  app.get('/api/user/profile', async (req: Request, res: Response) => {
    const rawKey = typeof req.query.userKey === 'string' ? req.query.userKey : '';
    if (!rawKey) return res.status(400).json({ ok: false });
    const userKey = sanitizeUserKey(rawKey);
    const [rtdbUser, premUser, settings] = await Promise.all([
      rtdbGet<Partial<LocalUserRecord>>(`users/${userKey}`),
      rtdbGet<{ expiresAt?: number; planLabel?: string; active?: boolean }>(`premium_users/${userKey}`),
      rtdbGet<Record<string, unknown>>('settings'),
    ]);
    const existingLocal = localUsers.get(userKey);
    const merged = { ...(existingLocal || {}), ...(rtdbUser || {}), userKey };
    const now = Date.now();
    const expiresAt = Math.max(Number(premUser?.expiresAt || 0), Number(merged.premiumExpiresAt || 0));
    const isPremium = Boolean(expiresAt > now && (premUser?.active !== false || merged.isPremium));
    const { freeLimit, dailyLimit } = getQuotaLimitsFromSettings(settings);
    const quota = extractQuotaSummary(merged, freeLimit, dailyLimit);
    return res.json({
      ok: true,
      profile: {
        userKey,
        name: merged.name || 'Member',
        email: merged.email || '',
        isPremium,
        premiumPlan: premUser?.planLabel || merged.premiumPlan,
        premiumExpiresAt: expiresAt || undefined,
        freeUsed: quota.freeUsed,
        freeLimit: quota.freeLimit,
        dailyUsed: quota.dailyUsed,
        dailyLimit: quota.dailyLimit,
        freeVideoIds: quota.freeVideoIds,
        dailyVideoIds: quota.dailyVideoIds,
        dailyDate: quota.dailyDate,
        likedMovies: Array.isArray(merged.likedMovies) ? merged.likedMovies : [],
        watchHistory: Array.isArray(merged.watchHistory) ? merged.watchHistory : [],
      },
    });
  });

  app.post('/api/user/sync', async (req: Request, res: Response) => {
    const rawKey = typeof req.body?.userKey === 'string' ? req.body.userKey : '';
    if (!rawKey) return res.status(400).json({ ok: false });
    const userKey = sanitizeUserKey(rawKey);
    const likedMovies = Array.isArray(req.body?.likedMovies) ? req.body.likedMovies.slice(0, 100) : undefined;
    const watchHistory = Array.isArray(req.body?.watchHistory) ? req.body.watchHistory.slice(0, 50) : undefined;

    const current = localUsers.get(userKey) || {
      userKey,
      name: 'Member',
      email: '',
      isPremium: false,
      likedMovies: [],
      watchHistory: [],
    };
    const updated: LocalUserRecord = {
      ...current,
      ...(likedMovies ? { likedMovies } : {}),
      ...(watchHistory ? { watchHistory } : {}),
    };
    localUsers.set(userKey, updated);
    await rtdbPatch(`users/${userKey}`, {
      ...(likedMovies ? { likedMovies } : {}),
      ...(watchHistory ? { watchHistory } : {}),
      updatedAt: Date.now(),
    });
    return res.json({ ok: true });
  });

  app.post('/api/quota/consume', async (req: Request, res: Response) => {
    const rawKey = typeof req.body?.userKey === 'string' ? req.body.userKey.trim() : '';
    const movieId = typeof req.body?.movieId === 'string' ? req.body.movieId.trim().slice(0, 120) : '';
    if (!rawKey || !movieId) {
      return res.status(400).json({ ok: false, allowed: false, message: 'userKey and movieId are required.' });
    }
    const userKey = sanitizeUserKey(rawKey);
    const [rtdbUser, premUser, settings] = await Promise.all([
      rtdbGet<Partial<LocalUserRecord>>(`users/${userKey}`),
      rtdbGet<{ expiresAt?: number; planLabel?: string; active?: boolean }>(`premium_users/${userKey}`),
      rtdbGet<Record<string, unknown>>('settings'),
    ]);
    const existingLocal = localUsers.get(userKey);
    const merged: Partial<LocalUserRecord> = { ...(existingLocal || {}), ...(rtdbUser || {}), userKey };
    const now = Date.now();
    const expiresAt = Math.max(Number(premUser?.expiresAt || 0), Number(merged.premiumExpiresAt || 0));
    const isPremium = Boolean(expiresAt > now && (premUser?.active !== false || merged.isPremium));
    const { freeLimit, dailyLimit } = getQuotaLimitsFromSettings(settings);
    const quota = extractQuotaSummary(merged, freeLimit, dailyLimit);

    if (isPremium) {
      if (quota.dailyVideoIds.includes(movieId)) {
        return res.json({
          ok: true,
          allowed: true,
          alreadyCounted: true,
          isPremium: true,
          freeUsed: quota.freeUsed,
          freeLimit,
          dailyUsed: quota.dailyUsed,
          dailyLimit,
          dailyDate: quota.dailyDate,
        });
      }
      if (quota.dailyUsed >= dailyLimit) {
        return res.json({
          ok: true,
          allowed: false,
          reason: 'premium_daily_limit',
          isPremium: true,
          freeUsed: quota.freeUsed,
          freeLimit,
          dailyUsed: quota.dailyUsed,
          dailyLimit,
          dailyDate: quota.dailyDate,
          message: `Aaj ki Premium limit (${dailyLimit}/${dailyLimit} files) poori ho gayi hai! Kal subah 12:00 AM IST pe dubara ${dailyLimit} files reset hongi.`,
        });
      }
      const nextDaily = [...quota.dailyVideoIds, movieId].slice(-1000);
      localUsers.set(userKey, {
        ...(existingLocal || { userKey, name: merged.name || 'Member', email: merged.email || '', isPremium: true, likedMovies: [], watchHistory: [] }),
        dailyDate: quota.dailyDate,
        dailyVideoIds: nextDaily,
      });
      await rtdbPatch(`users/${userKey}`, {
        userKey,
        dailyDate: quota.dailyDate,
        dailyVideoIds: nextDaily,
        updatedAt: now,
      });
      return res.json({
        ok: true,
        allowed: true,
        alreadyCounted: false,
        isPremium: true,
        freeUsed: quota.freeUsed,
        freeLimit,
        dailyUsed: nextDaily.length,
        dailyLimit,
        dailyDate: quota.dailyDate,
      });
    }

    if (quota.freeVideoIds.includes(movieId)) {
      return res.json({
        ok: true,
        allowed: true,
        alreadyCounted: true,
        isPremium: false,
        freeUsed: quota.freeUsed,
        freeLimit,
        dailyUsed: quota.dailyUsed,
        dailyLimit,
        dailyDate: quota.dailyDate,
      });
    }
    if (quota.freeUsed >= freeLimit) {
      return res.json({
        ok: true,
        allowed: false,
        reason: 'free_limit_reached',
        isPremium: false,
        freeUsed: quota.freeUsed,
        freeLimit,
        dailyUsed: quota.dailyUsed,
        dailyLimit,
        dailyDate: quota.dailyDate,
        message: `Aapke ${freeLimit} free videos complete ho gaye hain! Aage videos aur roz ${dailyLimit} files paane ke liye Premium buy karein.`,
      });
    }
    const nextFree = [...quota.freeVideoIds, movieId].slice(-500);
    localUsers.set(userKey, {
      ...(existingLocal || { userKey, name: merged.name || 'Member', email: merged.email || '', isPremium: false, likedMovies: [], watchHistory: [] }),
      freeVideoIds: nextFree,
    });
    await rtdbPatch(`users/${userKey}`, {
      userKey,
      freeVideoIds: nextFree,
      updatedAt: now,
    });
    return res.json({
      ok: true,
      allowed: true,
      alreadyCounted: false,
      isPremium: false,
      freeUsed: nextFree.length,
      freeLimit,
      dailyUsed: quota.dailyUsed,
      dailyLimit,
      dailyDate: quota.dailyDate,
    });
  });

  async function activateRazorpayOrderOnce(
    orderId: string,
    paymentId: string,
    sourceLabel = 'checkout'
  ): Promise<{ ok: boolean; message: string; order?: Record<string, unknown> }> {
    const order =
      localRazorpayOrders.get(orderId) || (await rtdbGet<Record<string, unknown>>(`razorpay_orders/${orderId}`));
    if (!order) {
      return { ok: false, message: 'Razorpay order record not found.' };
    }
    if (order.status === 'paid') {
      return { ok: true, message: 'Already activated', order };
    }
    const userKey = String(order.userKey || '').trim();
    const days = Number(order.days || 30);
    const planLabel = String(order.planLabel || `${days} Days Premium`).trim();
    const amount = Number(order.amount || 0);
    const name = String(order.name || '').trim();
    const email = String(order.email || '').trim();
    const tgUid = String(order.telegramUserId || '').trim();
    if (!userKey) {
      return { ok: false, message: 'Invalid order userKey' };
    }

    const nowMs = Date.now();
    const [existingPrem, existingUser] = await Promise.all([
      rtdbGet<{ expiresAt?: number }>(`premium_users/${userKey}`),
      rtdbGet<Partial<LocalUserRecord> & { createdAt?: number; telegramUserId?: string }>(`users/${userKey}`),
    ]);
    const currentExp = Math.max(Number(existingPrem?.expiresAt || 0), Number(existingUser?.premiumExpiresAt || 0));
    const baseMs = currentExp > nowMs ? currentExp : nowMs;
    const expiresAt = baseMs + days * 86400 * 1000;

    await Promise.all([
      rtdbPut(`premium_users/${userKey}`, {
        userKey,
        active: true,
        days,
        planLabel,
        grantedAt: nowMs,
        expiresAt,
      }),
      rtdbPatch(`users/${userKey}`, {
        userKey,
        ...(name && !existingUser?.name ? { name } : {}),
        ...(email && !existingUser?.email ? { email } : {}),
        ...(tgUid && !existingUser?.telegramUserId ? { telegramUserId: tgUid } : {}),
        createdAt: Number(existingUser?.createdAt || nowMs),
        isPremium: true,
        premiumPlan: planLabel,
        premiumExpiresAt: expiresAt,
        updatedAt: nowMs,
      }),
    ]);

    const prevLocal = localUsers.get(userKey);
    localUsers.set(userKey, {
      ...(prevLocal || { userKey, name: name || 'Member', email, likedMovies: [], watchHistory: [] }),
      isPremium: true,
      premiumPlan: planLabel,
      premiumExpiresAt: expiresAt,
    });

    const paidPatch = {
      status: 'paid',
      paymentId,
      paidAt: nowMs,
      activatedBy: sourceLabel,
      expiresAt,
    };
    const mergedOrder = { ...order, ...paidPatch };
    localRazorpayOrders.set(orderId, mergedOrder);
    await rtdbPatch(`razorpay_orders/${orderId}`, paidPatch);

    void (async () => {
      try {
        const settings = await rtdbGet<Record<string, unknown>>('settings');
        const expStr = new Date(expiresAt).toUTCString();
        const text = [
          '<b>💳 Razorpay Auto-Activated VIP Premium</b>',
          '<b>Status:</b> ✅ Paid & Auto-Activated',
          `<b>User Key:</b> <code>${escapeHtml(userKey)}</code>`,
          `<b>Name:</b> ${escapeHtml(name || userKey)}`,
          email ? `<b>Email:</b> <code>${escapeHtml(email)}</code>` : '',
          `<b>Plan:</b> ${escapeHtml(planLabel)} (${days} Days)`,
          `<b>Amount:</b> ₹${amount}`,
          `<b>Payment ID:</b> <code>${escapeHtml(paymentId)}</code>`,
          `<b>Order ID:</b> <code>${escapeHtml(orderId)}</code>`,
          `<b>Expires At:</b> ${escapeHtml(expStr)}`,
        ]
          .filter(Boolean)
          .join('\n');
        await sendChannelOrOwnerNotification(getApprovalChannelTarget(settings), text);
      } catch {
        // Non-blocking notify
      }
    })();

    return { ok: true, message: 'Activated', order: mergedOrder };
  }

  app.post('/api/razorpay/order', async (req: Request, res: Response) => {
    const planId = typeof req.body?.planId === 'string' ? req.body.planId.trim() : '';
    const plan = SERVER_PREMIUM_PLANS[planId];
    if (!plan) {
      return res.status(400).json({ ok: false, message: 'Invalid plan selected.' });
    }
    const name = typeof req.body?.name === 'string' ? req.body.name.trim().slice(0, 80) : '';
    const email = typeof req.body?.email === 'string' ? req.body.email.trim().slice(0, 120) : '';
    const telegramUserId =
      typeof req.body?.telegramUserId === 'string' ? req.body.telegramUserId.trim().slice(0, 40) : '';
    const rawUserKey =
      (typeof req.body?.userKey === 'string' && req.body.userKey.trim()) || telegramUserId || email || name;
    if (!rawUserKey) {
      return res.status(400).json({ ok: false, message: 'User ID, Name, or Email is required.' });
    }

    const userKey = sanitizeUserKey(rawUserKey);
    const rzp = await getRazorpayCredentials();
    if (!rzp.keyId || !rzp.keySecret) {
      return res.status(503).json({
        ok: false,
        message: 'Razorpay auto-checkout abhi configure nahi hai. Admin /setrazorpay set karein.',
      });
    }

    const amountInr = plan.price;
    const amountPaise = amountInr * 100;
    const receipt = `hih_${crypto.randomBytes(6).toString('hex')}`;
    const authHeader = 'Basic ' + Buffer.from(`${rzp.keyId}:${rzp.keySecret}`).toString('base64');

    let orderId = '';
    try {
      const rzpRes = await fetch('https://api.razorpay.com/v1/orders', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: authHeader,
        },
        body: JSON.stringify({
          amount: amountPaise,
          currency: 'INR',
          receipt,
          notes: { planId: plan.id, userKey, days: String(plan.days) },
        }),
      });
      const rawRzpText = await rzpRes.text();
      let rzpData: { id?: string; error?: { description?: string } } = {};
      try {
        rzpData = JSON.parse(rawRzpText) as { id?: string; error?: { description?: string } };
      } catch {
        rzpData = {};
      }
      if (!rzpRes.ok || !rzpData.id) {
        return res.status(502).json({
          ok: false,
          message: rzpData.error?.description || `Razorpay order creation failed (HTTP ${rzpRes.status}).`,
        });
      }
      orderId = rzpData.id;
    } catch {
      return res.status(502).json({ ok: false, message: 'Unable to reach Razorpay servers.' });
    }

    const orderRecord = {
      orderId,
      receipt,
      userKey,
      telegramUserId,
      name: name || telegramUserId || userKey,
      email,
      planId: plan.id,
      planLabel: plan.label,
      days: plan.days,
      amount: amountInr,
      amountPaise,
      currency: 'INR',
      status: 'created',
      createdAt: Date.now(),
    };
    localRazorpayOrders.set(orderId, orderRecord);
    await rtdbPut(`razorpay_orders/${orderId}`, orderRecord);

    return res.json({
      ok: true,
      orderId,
      keyId: rzp.keyId,
      amount: amountInr,
      amountPaise,
      currency: 'INR',
      planId: plan.id,
      planLabel: plan.label,
      days: plan.days,
      userKey,
    });
  });

  app.post('/api/razorpay/verify', async (req: Request, res: Response) => {
    const orderId = typeof req.body?.razorpay_order_id === 'string' ? req.body.razorpay_order_id.trim() : '';
    const paymentId = typeof req.body?.razorpay_payment_id === 'string' ? req.body.razorpay_payment_id.trim() : '';
    const signature = typeof req.body?.razorpay_signature === 'string' ? req.body.razorpay_signature.trim() : '';
    if (!orderId || !paymentId || !signature) {
      return res.status(400).json({ ok: false, message: 'Missing Razorpay payment fields.' });
    }
    const rzp = await getRazorpayCredentials();
    if (!rzp.keySecret) {
      return res.status(503).json({ ok: false, message: 'Razorpay secret not configured.' });
    }
    const expectedSig = crypto.createHmac('sha256', rzp.keySecret).update(`${orderId}|${paymentId}`).digest('hex');
    const sigBuf = Buffer.from(signature, 'utf8');
    const expBuf = Buffer.from(expectedSig, 'utf8');
    if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
      return res.status(400).json({ ok: false, message: 'Payment signature verification failed.' });
    }

    const result = await activateRazorpayOrderOnce(orderId, paymentId, 'checkout');
    if (!result.ok || !result.order) {
      return res.status(404).json({ ok: false, message: result.message });
    }
    return res.json({
      ok: true,
      userKey: result.order.userKey,
      planLabel: result.order.planLabel,
      days: result.order.days,
      expiresAt: result.order.expiresAt,
      paymentId,
      message: 'Payment verified! VIP Premium automatically activate ho gaya hai.',
    });
  });

  app.post('/api/razorpay/webhook', async (req: Request, res: Response) => {
    const sig = String(req.get('x-razorpay-signature') || '').trim();
    const rawBuf = (req as Request & { rawBody?: Buffer }).rawBody;
    const rzp = await getRazorpayCredentials();
    const verifySecret = rzp.webhookSecret || rzp.keySecret;
    if (!verifySecret || !sig || !rawBuf) {
      return res.status(400).json({ ok: false });
    }
    const expectedSig = crypto.createHmac('sha256', verifySecret).update(rawBuf).digest('hex');
    const sigBuf = Buffer.from(sig, 'utf8');
    const expBuf = Buffer.from(expectedSig, 'utf8');
    if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
      return res.status(400).json({ ok: false, message: 'Invalid webhook signature.' });
    }
    const eventName = String(req.body?.event || '');
    if (eventName === 'payment.captured' || eventName === 'order.paid') {
      const paymentEntity = req.body?.payload?.payment?.entity || {};
      const orderEntity = req.body?.payload?.order?.entity || {};
      const orderId = String(paymentEntity.order_id || orderEntity.id || '').trim();
      const paymentId = String(paymentEntity.id || '').trim();
      if (orderId && paymentId) {
        await activateRazorpayOrderOnce(orderId, paymentId, 'webhook');
      }
    }
    return res.json({ ok: true });
  });

  function cashfreeApiBase(cfEnv: 'production' | 'sandbox'): string {
    return cfEnv === 'sandbox' ? 'https://sandbox.cashfree.com/pg' : 'https://api.cashfree.com/pg';
  }

  async function activateCashfreeOrderOnce(
    orderId: string,
    paymentId: string,
    sourceLabel = 'checkout'
  ): Promise<{ ok: boolean; message: string; order?: Record<string, unknown> }> {
    const order =
      localCashfreeOrders.get(orderId) || (await rtdbGet<Record<string, unknown>>(`cashfree_orders/${orderId}`));
    if (!order) {
      return { ok: false, message: 'Cashfree order record not found.' };
    }
    if (order.status === 'paid') {
      return { ok: true, message: 'Already activated', order };
    }
    const userKey = String(order.userKey || '').trim();
    const days = Number(order.days || 30);
    const planLabel = String(order.planLabel || `${days} Days Premium`).trim();
    const amount = Number(order.amount || 0);
    const name = String(order.name || '').trim();
    const email = String(order.email || '').trim();
    const tgUid = String(order.telegramUserId || '').trim();
    if (!userKey) {
      return { ok: false, message: 'Invalid order userKey' };
    }

    const nowMs = Date.now();
    const [existingPrem, existingUser] = await Promise.all([
      rtdbGet<{ expiresAt?: number }>(`premium_users/${userKey}`),
      rtdbGet<Partial<LocalUserRecord> & { createdAt?: number; telegramUserId?: string }>(`users/${userKey}`),
    ]);
    const currentExp = Math.max(Number(existingPrem?.expiresAt || 0), Number(existingUser?.premiumExpiresAt || 0));
    const baseMs = currentExp > nowMs ? currentExp : nowMs;
    const expiresAt = baseMs + days * 86400 * 1000;

    await Promise.all([
      rtdbPut(`premium_users/${userKey}`, {
        userKey,
        active: true,
        days,
        planLabel,
        grantedAt: nowMs,
        expiresAt,
      }),
      rtdbPatch(`users/${userKey}`, {
        userKey,
        ...(name && !existingUser?.name ? { name } : {}),
        ...(email && !existingUser?.email ? { email } : {}),
        ...(tgUid && !existingUser?.telegramUserId ? { telegramUserId: tgUid } : {}),
        createdAt: Number(existingUser?.createdAt || nowMs),
        isPremium: true,
        premiumPlan: planLabel,
        premiumExpiresAt: expiresAt,
        updatedAt: nowMs,
      }),
    ]);

    const prevLocal = localUsers.get(userKey);
    localUsers.set(userKey, {
      ...(prevLocal || { userKey, name: name || 'Member', email, likedMovies: [], watchHistory: [] }),
      isPremium: true,
      premiumPlan: planLabel,
      premiumExpiresAt: expiresAt,
    });

    const paidPatch = {
      status: 'paid',
      paymentId,
      paidAt: nowMs,
      activatedBy: sourceLabel,
      expiresAt,
    };
    const mergedOrder = { ...order, ...paidPatch };
    localCashfreeOrders.set(orderId, mergedOrder);
    await rtdbPatch(`cashfree_orders/${orderId}`, paidPatch);

    void (async () => {
      try {
        const settings = await rtdbGet<Record<string, unknown>>('settings');
        const expStr = new Date(expiresAt).toUTCString();
        const text = [
          '<b>💳 Cashfree Auto-Activated VIP Premium</b>',
          '<b>Status:</b> ✅ Paid & Auto-Activated',
          `<b>User Key:</b> <code>${escapeHtml(userKey)}</code>`,
          `<b>Name:</b> ${escapeHtml(name || userKey)}`,
          email ? `<b>Email:</b> <code>${escapeHtml(email)}</code>` : '',
          `<b>Plan:</b> ${escapeHtml(planLabel)} (${days} Days)`,
          `<b>Amount:</b> ₹${amount}`,
          `<b>Payment ID:</b> <code>${escapeHtml(paymentId)}</code>`,
          `<b>Order ID:</b> <code>${escapeHtml(orderId)}</code>`,
          `<b>Expires At:</b> ${escapeHtml(expStr)}`,
        ]
          .filter(Boolean)
          .join('\n');
        await sendChannelOrOwnerNotification(getApprovalChannelTarget(settings), text);
      } catch {
        // Non-blocking notify
      }
    })();

    return { ok: true, message: 'Activated', order: mergedOrder };
  }

  app.post('/api/cashfree/order', async (req: Request, res: Response) => {
    const planId = typeof req.body?.planId === 'string' ? req.body.planId.trim() : '';
    const plan = SERVER_PREMIUM_PLANS[planId];
    if (!plan) {
      return res.status(400).json({ ok: false, message: 'Invalid plan selected.' });
    }
    const name = typeof req.body?.name === 'string' ? req.body.name.trim().slice(0, 80) : '';
    const email = typeof req.body?.email === 'string' ? req.body.email.trim().slice(0, 120) : '';
    const rawPhone = typeof req.body?.phone === 'string' ? req.body.phone.replace(/\D/g, '') : '';
    const customerPhone = rawPhone.length >= 10 ? rawPhone.slice(-10) : '9999999999';
    const telegramUserId =
      typeof req.body?.telegramUserId === 'string' ? req.body.telegramUserId.trim().slice(0, 40) : '';
    const rawUserKey =
      (typeof req.body?.userKey === 'string' && req.body.userKey.trim()) || telegramUserId || email || name;
    if (!rawUserKey) {
      return res.status(400).json({ ok: false, message: 'User ID, Name, or Email is required.' });
    }

    const userKey = sanitizeUserKey(rawUserKey);
    const cf = await getCashfreeCredentials();
    if (!cf.appId || !cf.secretKey) {
      return res.status(503).json({
        ok: false,
        message: 'Cashfree auto-checkout abhi configure nahi hai. Admin /setcashfree set karein.',
      });
    }

    const orderId = `hih_cf_${crypto.randomBytes(8).toString('hex')}`;
    const origin = getEffectiveBaseUrl(req).replace(/\/+$/, '');
    const returnUrl = `${origin}/?cf_order_id=${encodeURIComponent(orderId)}`;
    const customerId = userKey.replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 45) || 'member';

    let paymentSessionId = '';
    try {
      const cfRes = await fetch(`${cashfreeApiBase(cf.env)}/orders`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'x-api-version': '2023-08-01',
          'x-client-id': cf.appId,
          'x-client-secret': cf.secretKey,
        },
        body: JSON.stringify({
          order_id: orderId,
          order_amount: plan.price,
          order_currency: 'INR',
          customer_details: {
            customer_id: customerId,
            customer_name: name || userKey,
            customer_email: email || `${customerId}@hotinhot.local`,
            customer_phone: customerPhone,
          },
          order_meta: {
            return_url: returnUrl,
          },
          order_note: `${plan.label} (${plan.days}d)`,
        }),
      });
      const rawCfText = await cfRes.text();
      let cfData: { payment_session_id?: string; message?: string } = {};
      try {
        cfData = JSON.parse(rawCfText) as { payment_session_id?: string; message?: string };
      } catch {
        cfData = {};
      }
      if (!cfRes.ok || !cfData.payment_session_id) {
        return res.status(502).json({
          ok: false,
          message: cfData.message || `Cashfree order creation failed (HTTP ${cfRes.status}).`,
        });
      }
      paymentSessionId = cfData.payment_session_id;
    } catch {
      return res.status(502).json({ ok: false, message: 'Unable to reach Cashfree servers.' });
    }

    const orderRecord = {
      orderId,
      paymentSessionId,
      userKey,
      telegramUserId,
      name: name || telegramUserId || userKey,
      email,
      planId: plan.id,
      planLabel: plan.label,
      days: plan.days,
      amount: plan.price,
      currency: 'INR',
      cashfreeEnv: cf.env,
      status: 'created',
      createdAt: Date.now(),
    };
    localCashfreeOrders.set(orderId, orderRecord);
    await rtdbPut(`cashfree_orders/${orderId}`, orderRecord);

    return res.json({
      ok: true,
      orderId,
      paymentSessionId,
      cashfreeEnv: cf.env,
      amount: plan.price,
      currency: 'INR',
      planId: plan.id,
      planLabel: plan.label,
      days: plan.days,
      userKey,
    });
  });

  app.post('/api/cashfree/verify', async (req: Request, res: Response) => {
    const orderId = typeof req.body?.orderId === 'string'
      ? req.body.orderId.trim()
      : typeof req.body?.order_id === 'string'
      ? req.body.order_id.trim()
      : '';
    if (!orderId || !/^[A-Za-z0-9_-]{6,64}$/.test(orderId)) {
      return res.status(400).json({ ok: false, message: 'Invalid Cashfree order ID.' });
    }

    const order =
      localCashfreeOrders.get(orderId) || (await rtdbGet<Record<string, unknown>>(`cashfree_orders/${orderId}`));
    if (!order) {
      return res.status(404).json({ ok: false, message: 'Cashfree order record not found.' });
    }
    if (order.status === 'paid') {
      return res.json({
        ok: true,
        userKey: order.userKey,
        planLabel: order.planLabel,
        days: order.days,
        expiresAt: order.expiresAt,
        paymentId: order.paymentId,
        message: 'Payment already verified! VIP Premium active hai.',
      });
    }

    const cf = await getCashfreeCredentials();
    if (!cf.appId || !cf.secretKey) {
      return res.status(503).json({ ok: false, message: 'Cashfree credentials not configured.' });
    }
    const orderEnv: 'production' | 'sandbox' =
      order.cashfreeEnv === 'sandbox' ? 'sandbox' : cf.env;

    try {
      const cfRes = await fetch(`${cashfreeApiBase(orderEnv)}/orders/${encodeURIComponent(orderId)}`, {
        method: 'GET',
        headers: {
          'x-api-version': '2023-08-01',
          'x-client-id': cf.appId,
          'x-client-secret': cf.secretKey,
        },
      });
      const cfData = (await cfRes.json()) as {
        order_status?: string;
        order_amount?: number;
        cf_order_id?: string | number;
      };
      const statusStr = String(cfData.order_status || '').toUpperCase();
      const paidAmt = Number(cfData.order_amount || 0);
      const expectedAmt = Number(order.amount || 0);
      if (!cfRes.ok || statusStr !== 'PAID' || paidAmt + 0.01 < expectedAmt) {
        return res.status(400).json({
          ok: false,
          orderStatus: statusStr || 'PENDING',
          message: `Payment abhi complete nahi hua (${statusStr || 'PENDING'}).`,
        });
      }

      const paymentId = String(cfData.cf_order_id || orderId);
      const result = await activateCashfreeOrderOnce(orderId, paymentId, 'checkout');
      if (!result.ok || !result.order) {
        return res.status(404).json({ ok: false, message: result.message });
      }
      return res.json({
        ok: true,
        userKey: result.order.userKey,
        planLabel: result.order.planLabel,
        days: result.order.days,
        expiresAt: result.order.expiresAt,
        paymentId,
        message: 'Cashfree payment verified! VIP Premium automatically activate ho gaya hai.',
      });
    } catch {
      return res.status(502).json({ ok: false, message: 'Unable to verify payment with Cashfree.' });
    }
  });

  app.post('/api/cashfree/webhook', async (req: Request, res: Response) => {
    const sig = String(req.get('x-webhook-signature') || '').trim();
    const ts = String(req.get('x-webhook-timestamp') || '').trim();
    const rawBuf = (req as Request & { rawBody?: Buffer }).rawBody;
    const cf = await getCashfreeCredentials();
    if (!cf.secretKey || !sig || !ts || !rawBuf) {
      return res.status(400).json({ ok: false });
    }

    const signedPayload = Buffer.concat([Buffer.from(ts, 'utf8'), rawBuf]);
    const expectedB64 = crypto.createHmac('sha256', cf.secretKey).update(signedPayload).digest('base64');
    const sigBuf = Buffer.from(sig, 'utf8');
    const expBuf = Buffer.from(expectedB64, 'utf8');
    if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
      return res.status(400).json({ ok: false, message: 'Invalid Cashfree webhook signature.' });
    }

    const eventType = String(req.body?.type || '').toUpperCase();
    const orderObj = req.body?.data?.order || {};
    const payObj = req.body?.data?.payment || {};
    const orderId = String(orderObj.order_id || '').trim();
    const payStatus = String(payObj.payment_status || '').toUpperCase();
    const paymentId = String(payObj.cf_payment_id || orderObj.cf_order_id || orderId).trim();
    if (orderId && (eventType === 'PAYMENT_SUCCESS_WEBHOOK' || payStatus === 'SUCCESS')) {
      await activateCashfreeOrderOnce(orderId, paymentId, 'webhook');
    }
    return res.json({ ok: true });
  });

  // Optional stream/download proxy when Node runs alongside Python bot upstream
  app.get('/stream/:messageId', async (req: Request, res: Response) => {
    const messageId = req.params.messageId;
    const chParam =
      typeof req.query.ch === 'string' && /^-?\d+$/.test(req.query.ch.trim())
        ? `?ch=${encodeURIComponent(req.query.ch.trim())}`
        : '';
    if (STREAM_UPSTREAM_URL && isSafeExternalUrl(STREAM_UPSTREAM_URL)) {
      const target = `${STREAM_UPSTREAM_URL}/stream/${encodeURIComponent(String(messageId))}${chParam}`;
      return res.redirect(302, target);
    }
    return res.status(503).json({
      error: 'Telegram stream engine is served by the Python aiohttp bot worker in production deployment.',
      messageId,
    });
  });

  app.get('/dl/:sig/:messageId/:filename', async (req: Request, res: Response) => {
    const { sig, messageId, filename } = req.params;
    const chParam =
      typeof req.query.ch === 'string' && /^-?\d+$/.test(req.query.ch.trim())
        ? `?ch=${encodeURIComponent(req.query.ch.trim())}`
        : '';
    if (STREAM_UPSTREAM_URL && isSafeExternalUrl(STREAM_UPSTREAM_URL)) {
      const target = `${STREAM_UPSTREAM_URL}/dl/${encodeURIComponent(String(sig))}/${encodeURIComponent(String(messageId))}/${encodeURIComponent(String(filename))}${chParam}`;
      return res.redirect(302, target);
    }
    return res.status(503).json({
      error: 'Telegram direct download engine is served by the Python aiohttp bot worker in production deployment.',
      messageId,
    });
  });

  // Frontend middleware (Vite in dev, static dist in prod)
  const isProd = process.env.NODE_ENV === 'production';
  if (!isProd) {
    const { createServer: createViteServer } = await import('vite');
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distDir));
    app.get('*', (_req: Request, res: Response) => {
      const indexHtml = path.join(distDir, 'index.html');
      if (fs.existsSync(indexHtml)) {
        return res.sendFile(indexHtml);
      }
      return res.status(404).send('Build not found.');
    });
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`HOT IN HOT web server running on http://0.0.0.0:${PORT}`);
  });
}

createApp();
