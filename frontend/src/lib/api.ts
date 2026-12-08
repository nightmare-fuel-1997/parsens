// Minimal REST client for /api/v1 with JWT (Bearer), scoped support token, and single-flight refresh.
// Access tokens live in memory (or sessionStorage for temporary support sessions);
// refresh token stays in localStorage so reloads preserve the 7-day server session.

import { addBreadcrumb, reportClientError } from './errorReporter';

const BASE = '/api/v1';
const REFRESH_KEY = 'parsense-refresh';

export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;
  readonly requestId: string | null;
  constructor(status: number, body: unknown, requestId: string | null = null) {
    super(`API error ${status}`);
    this.status = status;
    this.body = body;
    this.requestId = requestId;
  }
}

let access: string | null = null;
let scopedAccess: string | null = null;
let refreshing: Promise<string | null> | null = null;
let authGeneration = 0;
const clearListeners = new Set<() => void>();
const expireListeners = new Set<() => void>();
const scopedExpireListeners = new Set<() => void>();

function readRefresh(): string | null {
  try {
    return localStorage.getItem(REFRESH_KEY);
  } catch {
    return null;
  }
}

export const tokens = {
  get access() {
    return scopedAccess ?? access;
  },
  get scopedAccess() {
    return scopedAccess;
  },
  get refresh() {
    return readRefresh();
  },
  set(pair: { access: string; refresh: string }) {
    access = pair.access;
    try {
      localStorage.setItem(REFRESH_KEY, pair.refresh);
    } catch {
      /* ignore */
    }
  },
  setScopedAccess(token: string | null) {
    scopedAccess = token;
  },
  clear() {
    authGeneration += 1;
    access = null;
    scopedAccess = null;
    try {
      localStorage.removeItem(REFRESH_KEY);
    } catch {
      /* ignore */
    }
    clearListeners.forEach((l) => l());
  },
  onClear(listener: () => void) {
    clearListeners.add(listener);
    return () => {
      clearListeners.delete(listener);
    };
  },
  onExpire(listener: () => void) {
    expireListeners.add(listener);
    return () => {
      expireListeners.delete(listener);
    };
  },
  onScopedExpire(listener: () => void) {
    scopedExpireListeners.add(listener);
    return () => {
      scopedExpireListeners.delete(listener);
    };
  },
  async ensureAccess(): Promise<string | null> {
    if (scopedAccess) return scopedAccess;
    return access ? access : refreshAccess();
  },
  async ensurePrimaryAccess(): Promise<string | null> {
    return access ? access : refreshAccess();
  },
  forceRefresh(): Promise<string | null> {
    access = null;
    return refreshAccess();
  },
};

function parse(text: string): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function refreshAccess(): Promise<string | null> {
  const refresh = readRefresh();
  if (!refresh) return Promise.resolve(null);
  if (!refreshing) {
    const gen = authGeneration;
    refreshing = (async () => {
      try {
        const res = await fetch(`${BASE}/auth/token/refresh/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify({ refresh }),
        });
        if (gen !== authGeneration) {
          return null;
        }
        if (!res.ok) {
          // 401 = expired or revoked session: drop it and notify expire listeners.
          if (res.status === 401) {
            expireListeners.forEach((l) => l());
            tokens.clear();
          }
          return null;
        }
        const data = parse(await res.text()) as { access?: string } | null;
        if (gen !== authGeneration) {
          return null;
        }
        access = data?.access ?? null;
        return access;
      } catch {
        return null;
      } finally {
        refreshing = null;
      }
    })();
  }
  return refreshing;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  /** Send the Bearer token (default true). */
  auth?: boolean;
  /** Force primary staff/user access token instead of an open support/installer session token. */
  usePrimaryAuth?: boolean;
  signal?: AbortSignal;
}

export async function api<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, auth = true, usePrimaryAuth = false, signal } = opts;

  const send = async (token: string | null) => {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth && token) headers.Authorization = `Bearer ${token}`;
    try {
      return await fetch(BASE + path, {
        method,
        signal,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') throw e;
      if (!path.includes('/client-errors') && (typeof navigator === 'undefined' || navigator.onLine !== false)) {
        reportClientError(e instanceof Error ? e : new Error('Network failure'), {
          kind: 'network_error',
          httpStatus: 0,
          apiPath: BASE + path,
          apiMethod: method,
        });
      }
      throw new ApiError(0, null);
    }
  };

  const forcePrimary = usePrimaryAuth || path.startsWith('/auth/') || path === '/platform/support/session/';
  let token = auth ? await (forcePrimary ? tokens.ensurePrimaryAccess() : tokens.ensureAccess()) : null;
  let res = await send(token);
  if (auth && res.status === 401) {
    if (scopedAccess && !forcePrimary) {
      scopedAccess = null;
      scopedExpireListeners.forEach((l) => l());
    } else {
      token = await tokens.forceRefresh();
      if (token) res = await send(token);
    }
  }

  const requestId = res.headers?.get?.('X-Request-ID') ?? null;
  addBreadcrumb('api', `${method} ${path} -> ${res.status}`);

  const data = parse(await res.text());
  if (!res.ok) {
    const apiErr = new ApiError(res.status, data, requestId);
    const isUpstreamOutage = res.status === 502 || res.status === 503 || res.status === 504;
    const isUnreportedServerError = res.status >= 500 && !requestId;
    if ((isUpstreamOutage || isUnreportedServerError) && !path.includes('/client-errors')) {
      reportClientError(apiErr, {
        kind: 'api_error',
        httpStatus: res.status,
        requestId,
        apiPath: BASE + path,
        apiMethod: method,
      });
    }
    throw apiErr;
  }
  return data as T;
}

/** Authenticated binary download (CSV/XLSX Jalali exports). */
export async function apiDownload(path: string, fallbackFilename: string): Promise<void> {
  let token = await tokens.ensureAccess();
  let res = await fetch(BASE + path, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (res.status === 401 && !scopedAccess) {
    token = await tokens.forceRefresh();
    if (token) {
      res = await fetch(BASE + path, {
        headers: { Authorization: `Bearer ${token}` },
      });
    }
  }
  if (!res.ok) throw new ApiError(res.status, parse(await res.text()));
  const blob = await res.blob();
  const cd = res.headers.get('content-disposition');
  const match = cd?.match(/filename="?([^"]+)"?/i);
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = match?.[1] ?? fallbackFilename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** WebSocket URL for /ws/... — browsers cannot set headers, so the JWT goes in ?token=. */
export async function wsUrl(path: string): Promise<string | null> {
  const token = await tokens.ensureAccess();
  if (!token) return null;
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${location.host}${path}?token=${encodeURIComponent(token)}`;
}
