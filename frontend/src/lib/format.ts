// All user-facing dates and times are Jalali in Asia/Tehran.
export const TZ = 'Asia/Tehran';

export const jalaliDate = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  timeZone: TZ,
  year: 'numeric',
  month: 'long',
  day: 'numeric',
}); // ۳ آذر ۱۴۰۵

export const jalaliDateTime = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  timeZone: TZ,
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

export const clock = new Intl.DateTimeFormat('en-GB', {
  timeZone: TZ,
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
}); // 23:05

const faInt = new Intl.NumberFormat('fa-IR', { useGrouping: false });

/** Persian digits for descriptive text («۱۲ ثانیه پیش»). Measurements stay Latin via Num. */
export function faNum(n: number): string {
  return faInt.format(n);
}

/** Latin digits with fixed decimals for measured values and thresholds. */
export function formatValue(value: number, digits = 1): string {
  return new Intl.NumberFormat('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** Convert Persian/Arabic-Indic digits typed by the user to ASCII digits. */
export function toLatinDigits(s: string): string {
  return s
    .replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0))
    .replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660));
}

export function relativeFa(date: Date | string | number, now = Date.now()): string {
  const t = new Date(date).getTime();
  if (Number.isNaN(t)) return '—';
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return `${faNum(s)} ثانیه پیش`;
  const m = Math.round(s / 60);
  if (m < 60) return `${faNum(m)} دقیقه پیش`;
  const h = Math.round(m / 60);
  if (h < 24) return `${faNum(h)} ساعت پیش`;
  return jalaliDate.format(t);
}

export function mmss(totalSec: number): string {
  const s = Math.max(0, Math.floor(totalSec));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}
