import { ApiError } from './api';

const BY_CODE: Record<string, string> = {
  'invalid credentials': 'شناسه یا رمز عبور درست نیست.',
  'identifier and password are required': 'شناسه و رمز عبور را وارد کنید.',
  'platform staff cannot be org owner':
    'ایمیل یا شماره واردشده متعلق به حساب کارکنان پلتفرم است و نمی‌تواند مالک سازمان مشتری باشد؛ لطفاً ایمیل یا شماره دیگری برای مالک وارد کنید.',
  'unit is bound to a sensorslot — use replace-unit first':
    'این سنسورپک به یک جایگاه فعال متصل است و تا قبل از تعویض یا جداسازی قابل بازنشستگی نیست.',
  'infrastructure unit cannot be modified':
    'این شناسه مربوط به سرویس داخلی سرور است و قابل تغییر یا بازنشستگی نیست.',
  'unit_id already registered': 'این شناسه سنسورپک قبلاً ثبت شده است.',
  'hardware_id already registered': 'این سریال سخت‌افزار قبلاً ثبت شده است.',
  invalid_or_expired_otp: 'کد واردشده درست نیست یا منقضی شده است.',
  'account not eligible for otp': 'ورود با کد یک‌بارمصرف برای این حساب فعال نیست. با رمز عبور وارد شوید.',
  otp_cooldown: 'کد قبلی همین الان فرستاده شد. کمی صبر کنید و دوباره درخواست دهید.',
  mfa_required: 'کد تأیید دومرحله‌ای (TOTP) لازم است.',
};

function bodyError(body: unknown): string | undefined {
  if (!body || typeof body !== 'object') return undefined;
  const record = body as Record<string, unknown>;
  for (const key of ['error', 'detail']) {
    const v = record[key];
    if (typeof v === 'string' && v.trim()) return v.trim();
  }
  return undefined;
}

export function retryAfterSec(body: unknown): number | null {
  if (body && typeof body === 'object' && 'retry_after_sec' in body) {
    const v = Number((body as { retry_after_sec: unknown }).retry_after_sec);
    return Number.isFinite(v) && v > 0 ? v : null;
  }
  return null;
}

/** Persian, user-facing message for any thrown value. */
export function errorMessage(e: unknown, fallback400 = 'اطلاعات واردشده کامل یا درست نیست.'): string {
  if (!(e instanceof ApiError)) return 'خطای غیرمنتظره‌ای رخ داد. دوباره تلاش کنید.';
  const code = bodyError(e.body);
  const mapped = code ? (BY_CODE[code] ?? BY_CODE[code.toLowerCase()]) : undefined;
  if (mapped) return mapped;
  if (e.status === 0) return 'ارتباط با سرور برقرار نشد. اتصال اینترنت را بررسی کنید.';
  if (e.status === 400) return fallback400;
  if (e.status === 401) return 'نشست شما منقضی شده است. دوباره وارد شوید.';
  if (e.status === 403) return 'دسترسی به این بخش را ندارید.';
  if (e.status === 404) return 'مورد درخواستی پیدا نشد.';
  if (e.status === 409) return 'این عملیات به دلیل تداخل با اطلاعات یا وضعیت فعلی انجام نشد.';
  if (e.status === 429) return 'تعداد تلاش‌ها زیاد شد. چند دقیقه بعد دوباره امتحان کنید.';
  if (e.status >= 500) return 'خطای سرور. چند لحظه بعد دوباره تلاش کنید.';
  return 'درخواست انجام نشد. دوباره تلاش کنید.';
}
