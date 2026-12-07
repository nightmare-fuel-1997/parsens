/** Normalization helpers bridging live Django API enums/IDs and mock fixtures. */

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
