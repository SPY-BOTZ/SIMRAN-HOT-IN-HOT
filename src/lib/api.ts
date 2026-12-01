/**
 * Cross-origin API & media URL helper.
 * Supports both single-origin deployments (Koyeb / Express) and split static frontends
 * (e.g. Vercel hosting dist/) by automatically falling back to Firebase's settings.baseUrl.
 */

const DEFAULT_DB_URL = 'https://spy-movie-botz-default-rtdb.firebaseio.com';

let backendBaseUrl = (
  (typeof import.meta !== 'undefined' &&
    (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE_URL) ||
  ''
)
  .trim()
  .replace(/\/+$/, '');

let firebaseDbUrl = DEFAULT_DB_URL;
let discoveringBaseUrlPromise: Promise<string> | null = null;

function normalizeBaseUrl(raw?: string | null): string {
  const val = String(raw || '').trim().replace(/\/+$/, '');
  if (!val || val.includes('MY_APP_URL')) return '';
  if (!/^https?:\/\//i.test(val)) return '';
  return val;
}

export function setApiContext(opts: { baseUrl?: string; firebaseDbUrl?: string }): void {
  if (opts.firebaseDbUrl) {
    firebaseDbUrl = opts.firebaseDbUrl.trim().replace(/\/+$/, '') || DEFAULT_DB_URL;
  }
  const normalized = normalizeBaseUrl(opts.baseUrl);
  if (normalized) {
    backendBaseUrl = normalized;
  }
}

export function getApiBaseUrl(): string {
  return backendBaseUrl;
}

export function getFirebaseDbUrl(): string {
  return firebaseDbUrl;
}

export async function discoverBackendBaseUrl(): Promise<string> {
  if (backendBaseUrl) return backendBaseUrl;
  if (discoveringBaseUrlPromise) return discoveringBaseUrlPromise;
  discoveringBaseUrlPromise = fetch(`${firebaseDbUrl}/settings/baseUrl.json`)
    .then((r) => (r.ok ? r.json() : ''))
    .then((val) => {
      const normalized = normalizeBaseUrl(typeof val === 'string' ? val : '');
      if (normalized) backendBaseUrl = normalized;
      return backendBaseUrl;
    })
    .catch(() => '')
    .finally(() => {
      discoveringBaseUrlPromise = null;
    });
  return discoveringBaseUrlPromise;
}

export function resolveMediaUrl(url?: string): string {
  const clean = String(url || '').trim();
  if (!clean) return '';
  if (/^https?:\/\//i.test(clean) || clean.startsWith('data:') || clean.startsWith('blob:')) {
    return clean;
  }
  // Keep bundled Vite local assets on same origin
  if (clean.startsWith('/src/assets/') || clean.startsWith('/assets/')) {
    return clean;
  }
  if (clean.startsWith('/') && backendBaseUrl) {
    const sameOrigin =
      typeof window !== 'undefined' && window.location.origin.replace(/\/+$/, '') === backendBaseUrl;
    if (!sameOrigin) {
      return `${backendBaseUrl}${clean}`;
    }
  }
  return clean;
}

function isJsonResponse(res: Response): boolean {
  const ct = (res.headers.get('content-type') || '').toLowerCase();
  return ct.includes('application/json') || ct.includes('+json');
}

export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  if (/^https?:\/\//i.test(path)) {
    return fetch(path, init);
  }

  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const sameOriginUrl = typeof window !== 'undefined' ? window.location.origin.replace(/\/+$/, '') : '';
  const hasRemoteBackend = Boolean(backendBaseUrl && backendBaseUrl !== sameOriginUrl);

  // If running on a static host like Vercel where we already know the remote Koyeb backend,
  // try same-origin only when backendBaseUrl is unknown or matches same origin.
  if (!hasRemoteBackend) {
    try {
      const localRes = await fetch(normalizedPath, init);
      if (isJsonResponse(localRes) && localRes.status !== 404 && localRes.status !== 405) {
        return localRes;
      }
      // Same-origin returned HTML (SPA rewrite) or 404/405: discover backend baseUrl from Firebase
      const discovered = await discoverBackendBaseUrl();
      if (discovered && discovered !== sameOriginUrl) {
        return await fetch(`${discovered}${normalizedPath}`, init);
      }
      if (!isJsonResponse(localRes)) {
        return new Response(JSON.stringify({ ok: false, message: 'Backend API unreachable' }), {
          status: 503,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return localRes;
    } catch (err) {
      const discovered = await discoverBackendBaseUrl();
      if (discovered && discovered !== sameOriginUrl) {
        return fetch(`${discovered}${normalizedPath}`, init);
      }
      throw err;
    }
  }

  return fetch(`${backendBaseUrl}${normalizedPath}`, init);
}
