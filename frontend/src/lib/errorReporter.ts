// Frontend error capture, sanitization, breadcrumb ring buffer, and reporting to /api/v1/client-errors/.

export type ClientErrorKind =
  | 'react_error_boundary'
  | 'window_error'
  | 'unhandled_rejection'
  | 'api_error'
  | 'network_error'
  | 'custom';

export interface ErrorBreadcrumb {
  ts: string;
  type: 'api' | 'nav' | 'ui';
  detail: string;
}

export interface ClientErrorPayload {
  kind: ClientErrorKind;
  name: string;
  message: string;
  stack: string;
  component_stack: string;
  url: string;
  route: string;
  request_id: string;
  http_status: number | null;
  api_path: string;
  api_method: string;
  release: string;
  viewport: string;
  breadcrumbs: ErrorBreadcrumb[];
}

export interface ReportClientErrorOptions {
  kind?: ClientErrorKind;
  componentStack?: string;
  requestId?: string | null;
  httpStatus?: number | null;
  apiPath?: string;
  apiMethod?: string;
  url?: string;
  route?: string;
}

const CLIENT_ERROR_ENDPOINT = '/api/v1/client-errors/';
const MAX_BREADCRUMBS = 8;
const DEDUP_WINDOW_MS = 30_000;
const MAX_REPORTS_PER_MIN = 10;

const breadcrumbs: ErrorBreadcrumb[] = [];
const recentFingerprints = new Map<string, number>();
let recentWindowStart = 0;
let recentWindowCount = 0;
let handlersInstalled = false;

const SENSITIVE_QS_RE = /([?&](?:token|access|refresh|api_key|password|secret|otp)=)[^&\s]+/gi;
const BEARER_RE = /(Bearer\s+)[A-Za-z0-9._\-]+/gi;

export function sanitizeClientText(input: unknown, maxLen = 1000): string {
  const raw = input == null ? '' : String(input);
  const redacted = raw.replace(SENSITIVE_QS_RE, '$1[REDACTED]').replace(BEARER_RE, '$1[REDACTED]');
  if (redacted.length <= maxLen) return redacted;
  return maxLen > 3 ? `${redacted.slice(0, maxLen - 3)}...` : redacted.slice(0, maxLen);
}

export function addBreadcrumb(type: ErrorBreadcrumb['type'], detail: string): void {
  const entry: ErrorBreadcrumb = {
    ts: new Date().toISOString(),
    type,
    detail: sanitizeClientText(detail, 180),
  };
  breadcrumbs.push(entry);
  if (breadcrumbs.length > MAX_BREADCRUMBS) {
    breadcrumbs.splice(0, breadcrumbs.length - MAX_BREADCRUMBS);
  }
}

export function clearBreadcrumbs(): void {
  breadcrumbs.length = 0;
}

export function resetErrorReporterStateForTest(): void {
  breadcrumbs.length = 0;
  recentFingerprints.clear();
  recentWindowStart = 0;
  recentWindowCount = 0;
}

function getEnvMode(): string {
  const meta = import.meta as { env?: Record<string, unknown> };
  return typeof meta.env?.MODE === 'string' ? meta.env.MODE : '';
}

function getRelease(): string {
  const meta = import.meta as { env?: Record<string, unknown> };
  return typeof meta.env?.VITE_APP_RELEASE === 'string' ? meta.env.VITE_APP_RELEASE : '';
}

function extractErrorFields(err: unknown): {
  name: string;
  message: string;
  stack: string;
  status?: number;
  requestId?: string | null;
} {
  if (err instanceof Error) {
    const ext = err as Error & { status?: unknown; requestId?: unknown };
    return {
      name: err.name || 'Error',
      message: err.message || 'Unknown error',
      stack: err.stack || '',
      status: typeof ext.status === 'number' ? ext.status : undefined,
      requestId: typeof ext.requestId === 'string' ? ext.requestId : null,
    };
  }
  if (typeof err === 'string') {
    return { name: 'Error', message: err, stack: '' };
  }
  try {
    return { name: 'NonErrorThrown', message: JSON.stringify(err), stack: '' };
  } catch {
    return { name: 'NonErrorThrown', message: String(err), stack: '' };
  }
}

export function buildClientErrorPayload(
  err: unknown,
  opts: ReportClientErrorOptions = {},
): ClientErrorPayload {
  const fields = extractErrorFields(err);
  const win = typeof window !== 'undefined' ? window : undefined;
  const rawUrl = opts.url ?? (win?.location ? win.location.href : '');
  const rawRoute = opts.route ?? (win?.location ? win.location.pathname : '/');
  const viewport = win ? `${win.innerWidth}x${win.innerHeight}` : '';

  return {
    kind: opts.kind ?? 'window_error',
    name: sanitizeClientText(fields.name, 120) || 'Error',
    message: sanitizeClientText(fields.message, 1000) || 'Unknown frontend error',
    stack: sanitizeClientText(fields.stack, 6000),
    component_stack: sanitizeClientText(opts.componentStack ?? '', 4000),
    url: sanitizeClientText(rawUrl, 500),
    route: sanitizeClientText(rawRoute, 255) || '/',
    request_id: sanitizeClientText(opts.requestId ?? fields.requestId ?? '', 80),
    http_status: opts.httpStatus ?? fields.status ?? null,
    api_path: sanitizeClientText(opts.apiPath ?? '', 255),
    api_method: sanitizeClientText(opts.apiMethod ?? '', 16),
    release: sanitizeClientText(getRelease(), 80),
    viewport: sanitizeClientText(viewport, 40),
    breadcrumbs: breadcrumbs.slice(-MAX_BREADCRUMBS),
  };
}

function shouldDropByDedupOrRate(payload: ClientErrorPayload, now = Date.now()): boolean {
  if (payload.api_path.includes('/client-errors')) return true;

  for (const [k, exp] of recentFingerprints.entries()) {
    if (exp <= now) recentFingerprints.delete(k);
  }
  const fp = `${payload.kind}|${payload.name}|${payload.route}|${payload.message.slice(0, 120)}`;
  const existingExp = recentFingerprints.get(fp);
  if (existingExp && existingExp > now) {
    return true;
  }

  if (now - recentWindowStart >= 60_000) {
    recentWindowStart = now;
    recentWindowCount = 0;
  }
  if (recentWindowCount >= MAX_REPORTS_PER_MIN) {
    return true;
  }

  recentFingerprints.set(fp, now + DEDUP_WINDOW_MS);
  recentWindowCount += 1;
  return false;
}

export function reportClientError(err: unknown, opts: ReportClientErrorOptions = {}): boolean {
  if (getEnvMode() === 'mock') return false;
  if (typeof fetch !== 'function') return false;

  const payload = buildClientErrorPayload(err, opts);
  if (shouldDropByDedupOrRate(payload)) return false;

  try {
    void fetch(CLIENT_ERROR_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(payload),
      keepalive: true,
    }).catch(() => {
      /* never cascade */
    });
    return true;
  } catch {
    return false;
  }
}

function shouldIgnoreUnhandledReason(reason: unknown): boolean {
  if (reason instanceof DOMException && reason.name === 'AbortError') return true;
  if (reason && typeof reason === 'object' && 'status' in reason) {
    const status = Number((reason as { status: unknown }).status);
    // Expected 4xx client/auth statuses are handled by UI validation & auth flow.
    if (status >= 400 && status < 500) return true;
    // 5xx/0 from api.ts are reported at source with apiPath/method context.
    if (status === 0 || status >= 500) return true;
  }
  return false;
}

export function installGlobalErrorHandlers(): void {
  if (typeof window === 'undefined' || handlersInstalled) return;
  handlersInstalled = true;

  window.addEventListener('error', (event: ErrorEvent) => {
    const err = event.error instanceof Error ? event.error : new Error(event.message || 'Window error');
    reportClientError(err, { kind: 'window_error' });
  });

  window.addEventListener('unhandledrejection', (event: PromiseRejectionEvent) => {
    if (shouldIgnoreUnhandledReason(event.reason)) return;
    reportClientError(event.reason, { kind: 'unhandled_rejection' });
  });
}
