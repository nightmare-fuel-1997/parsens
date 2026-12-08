/** Normalization helpers bridging live Django API enums/IDs and mock fixtures. */

import type { TelemetryPoint } from '../api/types';
import { jalaliDateTime } from './format';

export function isAlertActive(status?: string | null): boolean {
  return status === 'ACTIVE' || Boolean(status && status.startsWith('ACTIVE_TIER_'));
}

export function isVelocityAlert(alertType?: string | null): boolean {
  return alertType === 'VELOCITY_SPIKE' || alertType === 'ROC_SPIKE';
}

export function isOfflineAlert(alertType?: string | null): boolean {
  return alertType === 'DEVICE_OFFLINE' || alertType === 'LOS_OFFLINE';
}

export function isCriticalOrEmergency(severity?: string | null): boolean {
  return severity === 'CRITICAL' || severity === 'EMERGENCY';
}

export function isPendingInstallStatus(status?: string | null): boolean {
  return status === 'PENDING' || status === 'PENDING_REVIEW';
}

export function normalizeWsTelemetry(
  payload: unknown,
  prev: TelemetryPoint | undefined,
  fallbackSlotId: string,
): TelemetryPoint | null {
  if (!payload || typeof payload !== 'object' || !('metrics' in payload)) return null;
  const raw = payload as Partial<TelemetryPoint> & { ts?: number; err?: string[] };
  const tsMs = typeof raw.ts === 'number' && Number.isFinite(raw.ts) ? raw.ts * 1000 : null;
  const isoTs =
    raw.server_received_ts ??
    (tsMs !== null ? new Date(tsMs).toISOString() : prev?.server_received_ts ?? new Date().toISOString());
  const jalaliTs =
    raw.jalali_ts ||
    (tsMs !== null ? jalaliDateTime.format(new Date(tsMs)) : prev?.jalali_ts ?? '');
  const sensorErrors = Array.isArray(raw.err)
    ? raw.err
    : Array.isArray(raw.sensor_errors)
      ? raw.sensor_errors
      : (prev?.sensor_errors ?? []);

  return {
    server_received_ts: isoTs,
    device_ts: raw.device_ts ?? (tsMs !== null ? isoTs : prev?.device_ts ?? null),
    jalali_ts: jalaliTs,
    slot_id: raw.slot_id ?? fallbackSlotId,
    unit_id: raw.unit_id ?? prev?.unit_id ?? null,
    metrics: raw.metrics ?? prev?.metrics ?? {},
    sensor_errors: sensorErrors,
    clock_drift: raw.clock_drift ?? prev?.clock_drift ?? null,
  };
}

export function isMuteCurrentlyActive(
  m: { is_active?: boolean; starts_at?: string; ends_at?: string },
  now = Date.now(),
): boolean {
  if (typeof m.is_active === 'boolean') return m.is_active;
  const endMs = m.ends_at ? Date.parse(m.ends_at) : NaN;
  if (Number.isNaN(endMs) || now > endMs) return false;
  const startMs = m.starts_at ? Date.parse(m.starts_at) : NaN;
  return Number.isNaN(startMs) || now >= startMs;
}

export function formatMuteEnd(m: { ends_at_jalali?: string; ends_at?: string }): string {
  if (m.ends_at_jalali) return m.ends_at_jalali;
  if (!m.ends_at) return '—';
  const d = new Date(m.ends_at);
  return Number.isNaN(d.getTime()) ? '—' : jalaliDateTime.format(d);
}

export function idKey(id: string | number | null | undefined): string {
  return id == null ? '' : String(id);
}

export function sameId(
  a: string | number | null | undefined,
  b: string | number | null | undefined,
): boolean {
  return a != null && b != null && String(a) === String(b);
}

export function isSlotPending(status?: string | null): boolean {
  return status === 'PENDING_INSTALL' || status === 'PENDING_INSTALLATION';
}

export function isSlotOffline(status?: string | null): boolean {
  return status === 'OFFLINE_LOS' || status === 'DECOMMISSIONED';
}

export function isSlotFault(status?: string | null): boolean {
  return status === 'SENSOR_FAULT';
}

export function isSlotSuspended(status?: string | null): boolean {
  return status === 'SUSPENDED';
}

export function isSlotOnline(status?: string | null): boolean {
  return status === 'PROVISIONED' || status === 'INSTALLED_ACTIVE' || status === 'SENSOR_FAULT';
}

export function hasSensorError(
  pt: { sensor_errors?: readonly string[] | null } | null | undefined,
  code: string,
): boolean {
  return Array.isArray(pt?.sensor_errors) && pt.sensor_errors.includes(code);
}

export function hasMetric(
  slot: { supported_metrics?: readonly string[] | null } | null | undefined,
  code: string,
): boolean {
  return Array.isArray(slot?.supported_metrics) && slot.supported_metrics.includes(code);
}

/** Extract `HH:MM` from `"1405/09/06 14:17:46"` or `"1405/09/06 14:17"`. */
export function formatJalaliClock(jalaliTs?: string | null): string {
  if (!jalaliTs) return '—';
  const trimmed = jalaliTs.trim();
  if (!trimmed) return '—';
  const parts = trimmed.split(/\s+/);
  const timePart = parts.length > 1 ? parts[parts.length - 1] : parts[0];
  return timePart.slice(0, 5) || '—';
}

/** Return a shallow copy sorted ascending (oldest -> newest) for time-series charts. */
export function sortTelemetryChronological<
  T extends { server_received_ts?: string | null; device_ts?: string | null; jalali_ts?: string | null },
>(points: readonly T[]): T[] {
  return [...points].sort((a, b) => {
    const ka = a.server_received_ts ?? a.device_ts ?? a.jalali_ts ?? '';
    const kb = b.server_received_ts ?? b.device_ts ?? b.jalali_ts ?? '';
    return ka.localeCompare(kb);
  });
}
