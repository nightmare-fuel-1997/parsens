import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import type {
  AlertItem,
  DeviceCommand,
  DevicePhoto,
  HardwareHistoryItem,
  RocConfigResponse,
  SensorSlot,
  SlotThreshold,
  TelemetryPoint,
  TelemetryRange,
} from '../api/types';
import { usePermissions } from '../auth/permissions';
import { ThresholdChart, type ChartPoint, type IndexRange } from '../components/charts/ThresholdChart';
import { SlotConfigModal } from '../components/slot/SlotConfigModal';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../components/ui/primitives';
import { Modal } from '../components/ui/Modal';
import { useToast } from '../components/ui/Toast';
import { api, apiDownload, ApiError } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { clock, faNum, formatValue } from '../lib/format';
import { useLive } from '../lib/LiveContext';
import {
  formatJalaliClock,
  hasMetric,
  hasSensorError,
  idKey,
  isAlertActive,
  isCriticalOrEmergency,
  isSlotFault,
  isSlotOffline,
  isSlotPending,
  isVelocityAlert,
  normalizeWsTelemetry,
  sortTelemetryChronological,
} from '../lib/slotStatus';
import { ParsenseSocket } from '../lib/ws';
import { ForbiddenPage } from './ForbiddenPage';
import { NotFoundPage } from './NotFoundPage';

const RANGE_OPTIONS: { value: TelemetryRange; label: string }[] = [
  { value: '1h', label: '۱ س' },
  { value: '24h', label: '۲۴ س' },
  { value: '7d', label: '۷ ر' },
  { value: '180d', label: '۱۸۰ ر' },
];

function rangeToStartIso(r: TelemetryRange): string {
  const hours = r === '1h' ? 1 : r === '24h' ? 24 : r === '7d' ? 24 * 7 : 24 * 180;
  return new Date(Date.now() - hours * 3600_000).toISOString();
}

function findNullRanges(points: ChartPoint[], gapLabel = 'قطع داده'): IndexRange[] {
  const ranges: IndexRange[] = [];
  let start = -1;
  points.forEach((pt, idx) => {
    if (pt.value === null) {
      if (start < 0) start = idx;
    } else if (start >= 0) {
      ranges.push({ startIdx: start, endIdx: idx - 1, label: gapLabel });
      start = -1;
    }
  });
  if (start >= 0) ranges.push({ startIdx: start, endIdx: points.length - 1, label: 'قطع (LOS)' });
  return ranges;
}

function formatChartLabel(jalaliTs: string | null | undefined, range: TelemetryRange): string {
  if (!jalaliTs) return '—';
  if (range === '180d') return jalaliTs;
  if (range === '7d') return jalaliTs.split(' ')[0] ?? jalaliTs;
  return formatJalaliClock(jalaliTs);
}

function statusPill(slot: SensorSlot, alert?: AlertItem): { label: string; tone: PillTone } {
  if (isSlotOffline(slot.provisioning_status)) return { label: 'قطع ارتباط (OFFLINE)', tone: 'ink' };
  if (isSlotPending(slot.provisioning_status)) return { label: 'در انتظار نصب', tone: 'line' };
  if (isSlotFault(slot.provisioning_status)) return { label: 'خطای سنسور', tone: 'warn' };
  if (alert && isCriticalOrEmergency(alert.severity)) {
    const baseLabel = alert.severity === 'EMERGENCY' ? 'هشدار اضطراری' : 'هشدار بحرانی';
    const tier = alert.escalated_tier3_at ? 'TIER 3' : alert.escalated_tier2_at ? 'TIER 2' : baseLabel;
    return { label: tier, tone: 'warn' };
  }
  if (alert) {
    return { label: 'هشدار فعال', tone: 'warn' };
  }
  return { label: 'متصل و پایدار', tone: 'accent' };
}

export function SlotDetailPage() {
  const { slotId = '' } = useParams<{ slotId: string }>();
  const perms = usePermissions();
  const { refreshCounts } = useLive();
  const { push } = useToast();

  const [loading, setLoading] = useState(true);
  const [httpError, setHttpError] = useState<403 | 404 | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [slot, setSlot] = useState<SensorSlot | null>(null);
  const [latest, setLatest] = useState<TelemetryPoint | null>(null);
  const [series, setSeries] = useState<TelemetryPoint[]>([]);
  const [thresholds, setThresholds] = useState<SlotThreshold[]>([]);
  const [rocRes, setRocRes] = useState<RocConfigResponse | null>(null);
  const [history, setHistory] = useState<HardwareHistoryItem[]>([]);
  const [photos, setPhotos] = useState<DevicePhoto[]>([]);
  const [commands, setCommands] = useState<DeviceCommand[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);

  const [range, setRange] = useState<TelemetryRange>('24h');
  const rangeRef = useRef<TelemetryRange>(range);
  rangeRef.current = range;
  const loadedRangeRef = useRef<{ slotId: string; range: TelemetryRange } | null>(null);
  const [metricView, setMetricView] = useState<'temp' | 'humidity'>('temp');
  const [configOpen, setConfigOpen] = useState(false);
  const [rebootOpen, setRebootOpen] = useState(false);
  const [busyAction, setBusyAction] = useState<'ack' | 'diag' | 'reboot' | 'export' | null>(null);
  const [losChecks, setLosChecks] = useState<{ power: boolean; antenna: boolean; signal: boolean }>({
    power: false,
    antenna: false,
    signal: false,
  });

  const loadSlotAll = useCallback(
    async (signal?: AbortSignal) => {
      if (!slotId) {
        setHttpError(404);
        return;
      }
      setHttpError(null);
      setLoadError(null);
      try {
        const loadedSlot = await api<SensorSlot>(`/slots/${slotId}/`, { signal });
        if (signal?.aborted) return;
        setSlot(loadedSlot);

        const activeRange = rangeRef.current;
        const startIso = encodeURIComponent(rangeToStartIso(activeRange));
        const [latestR, seriesR, thrR, rocR, histR, photoR, cmdR, alertR] = await Promise.allSettled([
          api<TelemetryPoint>(`/slots/${slotId}/telemetry/latest/`, { signal }),
          api<TelemetryPoint[]>(`/slots/${slotId}/telemetry/?start=${startIso}&limit=500`, { signal }),
          api<SlotThreshold[]>(`/thresholds/?slot_id=${encodeURIComponent(slotId)}`, { signal }),
          api<RocConfigResponse>(`/slots/${slotId}/roc-config/`, { signal }),
          api<HardwareHistoryItem[]>(`/slots/${slotId}/hardware-history/`, { signal }),
          api<DevicePhoto[]>(`/slots/${slotId}/photos/`, { signal }),
          api<DeviceCommand[]>(`/slots/${slotId}/commands/`, { signal }),
          api<AlertItem[]>(`/alerts/?slot_id=${slotId}`, { signal }),
        ]);
        if (signal?.aborted) return;

        loadedRangeRef.current = { slotId, range: activeRange };
        setLatest(latestR.status === 'fulfilled' ? latestR.value : null);
        setSeries(
          seriesR.status === 'fulfilled' && Array.isArray(seriesR.value)
            ? sortTelemetryChronological(seriesR.value)
            : [],
        );
        setThresholds(thrR.status === 'fulfilled' && Array.isArray(thrR.value) ? thrR.value : []);
        setRocRes(rocR.status === 'fulfilled' ? rocR.value : null);
        setHistory(histR.status === 'fulfilled' && Array.isArray(histR.value) ? histR.value : []);
        setPhotos(photoR.status === 'fulfilled' && Array.isArray(photoR.value) ? photoR.value : []);
        setCommands(cmdR.status === 'fulfilled' && Array.isArray(cmdR.value) ? cmdR.value : []);
        setAlerts(alertR.status === 'fulfilled' && Array.isArray(alertR.value) ? alertR.value : []);
      } catch (e) {
        if (signal?.aborted) return;
        if (e instanceof ApiError && (e.status === 403 || e.status === 404)) {
          setHttpError(e.status);
        } else {
          setLoadError(errorMessage(e));
        }
      }
    },
    [slotId],
  );

  useEffect(() => {
    const ac = new AbortController();
    setLoading(true);
    void loadSlotAll(ac.signal).finally(() => {
      if (!ac.signal.aborted) setLoading(false);
    });
    return () => ac.abort();
  }, [loadSlotAll]);

  // Reload telemetry points smoothly when user switches range without wiping the whole page.
  useEffect(() => {
    if (!slot || loading) return;
    if (loadedRangeRef.current?.slotId === slotId && loadedRangeRef.current?.range === range) {
      return;
    }
    const ac = new AbortController();
    const startIso = encodeURIComponent(rangeToStartIso(range));
    api<TelemetryPoint[]>(`/slots/${slotId}/telemetry/?start=${startIso}&limit=500`, { signal: ac.signal })
      .then((pts) => {
        if (!ac.signal.aborted && Array.isArray(pts)) {
          loadedRangeRef.current = { slotId, range };
          setSeries(sortTelemetryChronological(pts));
        }
      })
      .catch(() => {});
    return () => ac.abort();
  }, [slotId, range, slot?.id, loading]);

  // Live slot telemetry subscription when online
  const slotEntityId = slot?.id;
  const slotStatus = slot?.provisioning_status;
  useEffect(() => {
    if (!slotEntityId || isSlotOffline(slotStatus) || isSlotPending(slotStatus)) return;
    const sock = new ParsenseSocket(`/ws/slots/${slotEntityId}/telemetry`, {
      onMessage: (payload) => {
        setLatest((prev) => normalizeWsTelemetry(payload, prev ?? undefined, idKey(slotEntityId)) ?? prev);
      },
    });
    sock.connect();
    return () => sock.disconnect();
  }, [slotEntityId, slotStatus]);

  const activeAlert = useMemo(
    () => alerts.find((a) => isAlertActive(a.status)) ?? undefined,
    [alerts],
  );

  const mainPoints = useMemo<ChartPoint[]>(
    () =>
      series.map((pt) => ({
        label: formatChartLabel(pt.jalali_ts, range),
        value: typeof pt.metrics?.[metricView] === 'number' ? pt.metrics[metricView] : null,
      })),
    [series, metricView, range],
  );

  const pressurePoints = useMemo<ChartPoint[]>(
    () =>
      series.map((pt) => ({
        label: formatChartLabel(pt.jalali_ts, range),
        value: typeof pt.metrics?.pressure === 'number' ? pt.metrics.pressure : null,
      })),
    [series, range],
  );

  if (httpError === 404) return <NotFoundPage embedded />;
  if (httpError === 403) return <ForbiddenPage resourceLabel="این جایگاه پایش" />;

  if (!loading && loadError && !slot) {
    return (
      <div className="sd-wrap">
        <Card style={{ padding: '20px' }}>
          <h2 style={{ margin: '0 0 8px' }}>خطا در بارگذاری اطلاعات جایگاه</h2>
          <p className="ps-hint" style={{ margin: '0 0 14px' }}>
            {loadError}
          </p>
          <Button
            size="sm"
            onClick={() => {
              setLoading(true);
              void loadSlotAll().finally(() => setLoading(false));
            }}
          >
            تلاش مجدد
          </Button>
        </Card>
      </div>
    );
  }

  if (loading || !slot) {
    return (
      <div className="sd-wrap" aria-busy="true">
        <div className="sd-head">
          <div className="stack">
            <Skeleton width={220} height={14} />
            <Skeleton width={280} height={26} />
          </div>
          <div className="sd-head__actions">
            <Skeleton width={120} height={38} radius={12} />
            <Skeleton width={150} height={38} radius={12} />
          </div>
        </div>
        <Skeleton height={220} radius={18} />
        <Skeleton height={260} radius={18} />
        <div className="sd-bottom">
          <Skeleton height={210} radius={18} />
          <Skeleton height={210} radius={18} />
          <Skeleton height={210} radius={18} />
        </div>
      </div>
    );
  }

  const isOffline = isSlotOffline(slot.provisioning_status);
  const isPending = isSlotPending(slot.provisioning_status);
  const isFault = isSlotFault(slot.provisioning_status);
  const hasPressure = hasMetric(slot, 'pressure');
  const pill = statusPill(slot, activeAlert);

  const rocCfg = rocRes?.roc_config ?? slot.roc_config ?? {};
  const tempThreshold = thresholds.find((t) => t.metric_code === 'temp');
  const humThreshold = thresholds.find((t) => t.metric_code === 'humidity');
  const activeThreshold = metricView === 'temp' ? tempThreshold : humThreshold;

  const mainGapRanges = findNullRanges(mainPoints);
  const pressureGapRanges = findNullRanges(pressurePoints, 'بدون داده');
  const rocRanges: IndexRange[] =
    !isOffline && isVelocityAlert(activeAlert?.alert_type) && mainPoints.length >= 6
      ? [{ startIdx: mainPoints.length - 4, endIdx: mainPoints.length - 1, label: 'RoC' }]
      : [];

  const diag = slot.last_diag ?? {};
  const rssi = typeof diag.rssi === 'number' ? diag.rssi : null;
  const csq = typeof diag.csq === 'number' ? diag.csq : null;
  const ramUsed = typeof diag.ram_used_kb === 'number' ? diag.ram_used_kb : null;
  const ramTotal = typeof diag.ram_total_kb === 'number' ? diag.ram_total_kb : null;
  const fw = typeof diag.fw === 'string' ? diag.fw : null;
  const cfgVer = typeof rocRes?.config_version === 'number' ? rocRes.config_version : (typeof diag.config_version === 'number' ? diag.config_version : null);
  const appliedVer = typeof diag.applied_config_version === 'number' ? diag.applied_config_version : cfgVer;
  const offlineSince = typeof diag.lwt_offline_jalali === 'string'
    ? diag.lwt_offline_jalali
    : (activeAlert?.alert_type === 'DEVICE_OFFLINE' ? activeAlert.jalali_triggered_at : null);
  const offlineDuration = typeof diag.offline_duration_label === 'string' ? diag.offline_duration_label : null;

  const handleAck = async () => {
    if (!activeAlert || !perms.canAckAlert) return;
    setBusyAction('ack');
    try {
      const updated = await api<AlertItem>(`/alerts/${activeAlert.alert_id}/acknowledge/`, { method: 'POST' });
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      await refreshCounts();
      push({ title: 'هشدار تأیید شد', detail: 'وضعیت به پیگیری‌شده تغییر یافت.', tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در تأیید هشدار', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setBusyAction(null);
    }
  };

  const handleExport = async () => {
    setBusyAction('export');
    try {
      const startIso = encodeURIComponent(rangeToStartIso(range));
      await apiDownload(
        `/slots/${slot.id}/telemetry/export/?export_format=csv&start=${startIso}`,
        `parsense-${slot.code}-${range}.csv`,
      );
      push({ title: 'فایل خروجی آماده شد', detail: 'داده‌ها با زمان شمسی و اختلاف ساعت دانلود شدند.', tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در دریافت خروجی', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setBusyAction(null);
    }
  };

  const sendCommand = async (kind: 'diagnostics' | 'reboot') => {
    if (isOffline || isPending || !perms.canSendCommands) return;
    setBusyAction(kind === 'diagnostics' ? 'diag' : 'reboot');
    try {
      const cmd = await api<DeviceCommand>(`/slots/${slot.id}/${kind}/`, { method: 'POST', body: {} });
      setCommands((prev) => [cmd, ...prev]);
      if (kind === 'reboot') setRebootOpen(false);
      push({
        title: kind === 'diagnostics' ? 'درخواست عیب‌یابی ارسال شد' : 'فرمان ریبوت ارسال شد',
        detail: `شناسه فرمان ${cmd.command_id.slice(0, 10)} در وضعیت ${cmd.status} ثبت شد.`,
        tone: 'fill',
      });
    } catch (e) {
      push({ title: 'خطا در ارسال فرمان', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="sd-wrap">
      {/* Header & Breadcrumb */}
      <header className="sd-head">
        <div>
          <div className="sd-head__crumb">
            <Link to="/groups">گروه‌ها و جایگاه‌ها</Link>
            <span>/</span>
            <span>{slot.group_name ?? 'جایگاه مستقل'}</span>
            <span>/</span>
            <span>
              جایگاه منطقی (<Ltr>org_id</Ltr> ثابت)
            </span>
          </div>
          <div className="sd-head__title-row">
            <h1 className="sd-head__title">{slot.name}</h1>
            <Pill tone="line">
              <Ltr>{slot.code}</Ltr>
              {slot.hardware_id ? (
                <>
                  {' · '}
                  <Ltr>{slot.hardware_id}</Ltr>
                </>
              ) : null}
            </Pill>
            <Pill tone={pill.tone}>{pill.label}</Pill>
            {isOffline && offlineSince ? (
              <Pill tone="neutral">
                قطع از <Ltr>{offlineSince}</Ltr>
              </Pill>
            ) : null}
          </div>
        </div>

        <div className="sd-head__actions">
          <Link to="/">
            <Button variant="line" size="sm">
              <Icon name="back" size="sm" />
              بازگشت به داشبورد
            </Button>
          </Link>
          <Button size="sm" loading={busyAction === 'export'} onClick={handleExport}>
            <Icon name="download" size="sm" />
            خروجی CSV شمسی
          </Button>
        </div>
      </header>

      {/* Top Live Readings + Status/Escalation Fill Banner */}
      <section className="sd-top" aria-label="وضعیت و خوانش لحظه‌ای جایگاه">
        <div className="sd-live">
          <div className="sd-live__head">
            <h2>خوانش لحظه‌ای جایگاه</h2>
            {isOffline ? (
              <Pill tone="line">دریافت داده متوقف است</Pill>
            ) : hasPressure ? (
              <Pill tone="accent">تشخیص خودکار فشار فعال</Pill>
            ) : (
              <Pill tone="neutral">ارسال هر {faNum(slot.report_interval_sec)} ثانیه</Pill>
            )}
          </div>

          <div className="sd-metrics">
            <div className="sd-metric">
              <span className="sd-metric__lbl">
                <span>دمای فعلی</span>
                <Icon name="thermo" size="sm" />
              </span>
              <span className="sd-metric__val">
                {isOffline ? (
                  '—'
                ) : isFault || hasSensorError(latest, 'temp') ? (
                  'خطای سنسور'
                ) : (
                  <Num value={latest?.metrics?.temp ?? null} unit="°C" digits={1} />
                )}
              </span>
              <span className="sd-metric__sub">
                {isOffline ? (
                  <>
                    آخرین: <Num value={latest?.metrics?.temp ?? null} unit="°C" digits={1} />
                  </>
                ) : tempThreshold?.max_value != null ? (
                  <>
                    آستانه سقف: <Num value={tempThreshold.max_value} unit="°C" digits={1} />
                  </>
                ) : (
                  'پایش فعال'
                )}
              </span>
            </div>

            <div className="sd-metric">
              <span className="sd-metric__lbl">
                <span>رطوبت نسبی</span>
                <Icon name="drop" size="sm" />
              </span>
              <span className="sd-metric__val">
                {isOffline ? '—' : <Num value={latest?.metrics?.humidity ?? null} unit="%" digits={1} />}
              </span>
              <span className="sd-metric__sub">
                {isOffline ? (
                  <>
                    آخرین: <Num value={latest?.metrics?.humidity ?? null} unit="%" digits={1} />
                  </>
                ) : (
                  'به‌روزرسانی بلادرنگ'
                )}
              </span>
            </div>

            {hasPressure ? (
              <div className="sd-metric">
                <span className="sd-metric__lbl">
                  <span>فشار محیط</span>
                  <Icon name="gauge" size="sm" />
                </span>
                <span className="sd-metric__val">
                  {isOffline ? '—' : <Num value={latest?.metrics?.pressure ?? null} unit="hPa" digits={1} />}
                </span>
                <span className="sd-metric__sub">
                  {isOffline ? (
                    <>
                      آخرین: <Num value={latest?.metrics?.pressure ?? null} unit="hPa" digits={1} />
                    </>
                  ) : (
                    'کشف خودکار'
                  )}
                </span>
              </div>
            ) : null}
          </div>

          <div className="sd-live__foot">
            <span>
              <Icon name="clock" size="sm" />{' '}
              {isOffline ? (
                offlineDuration && offlineSince ? (
                  <>
                    آخرین خوانش {offlineDuration} پیش (<Ltr>{offlineSince}</Ltr>)
                  </>
                ) : offlineSince ? (
                  <>
                    آخرین قطع: <Ltr>{offlineSince}</Ltr>
                  </>
                ) : (
                  'ارتباط با دستگاه برقرار نیست'
                )
              ) : latest?.jalali_ts ? (
                <>
                  آخرین ثبت: <Ltr>{latest.jalali_ts}</Ltr>
                </>
              ) : (
                'در انتظار اولین بسته تله‌متری'
              )}
            </span>
            <span>
              وضعیت <Ltr>{isOffline ? 'LWT OFFLINE retained' : 'MQTT QoS 1 OK'}</Ltr>
            </span>
          </div>
        </div>

        <aside className="sd-banner" aria-label="وضعیت محافظ هوشمند و هشدار">
          <div className="sd-banner__top">
            <div className="sd-banner__badges">
              {isOffline ? (
                <>
                  <span className="sd-chip-warn">قطع ارتباط · سطح ۲</span>
                  <span className="sd-chip-on-fill">آفلاین</span>
                </>
              ) : rocCfg.enabled ? (
                <span className="sd-chip-on-fill">
                  {isVelocityAlert(activeAlert?.alert_type) ? 'جهش سریع فعال' : 'پایش جهش سریع فعال'}
                </span>
              ) : null}
            </div>
            {activeAlert?.status === 'ACKNOWLEDGED' ? (
              <span className="sd-chip-on-fill">
                <Icon name="check" size="sm" />
                تأیید شده
              </span>
            ) : null}
          </div>

          <div>
            <h2 className="sd-banner__headline">
              {isOffline ? (
                offlineDuration ? `${offlineDuration} بدون ارتباط` : 'دستگاه بدون ارتباط (آفلاین)'
              ) : isPending ? (
                'جایگاه منتظر اتصال سخت‌افزار است'
              ) : activeAlert?.alert_type === 'ROC_SPIKE' || activeAlert?.alert_type === 'VELOCITY_SPIKE' ? (
                'جهش سریع نرخ تغییر فعال'
              ) : isFault ? (
                'خطای سنسور دما گزارش شده است'
              ) : (
                'پایش سرعت و آستانه عادی است'
              )}
            </h2>
            <p className="sd-banner__desc">
              {isOffline
                ? `پایشگر اتصال هر ۶۰ ثانیه آنلاین بودن دستگاه را بررسی می‌کند؛${offlineSince ? ` آخرین قطع از ${offlineSince} ثبت شده و` : ''} با مقدار مصنوعی پر نمی‌شود.`
                : activeAlert?.alert_type === 'ROC_SPIKE' || activeAlert?.alert_type === 'VELOCITY_SPIKE'
                  ? 'گارد تست ۵۵ تا ۶۰ ثانیه فعال و محافظت در برابر فلت‌شدن برای جلوگیری از هشدارهای کاذب برقرار است.'
                  : 'پایش هوشمند نرخ تغییر دمای لحظه‌ای فعال است تا نوسان ناگهانی پیش از عبور از سقف آستانه شناسایی شود.'}
            </p>
          </div>

          <div className="sd-banner__meta">
            {isOffline ? (
              <>
                {offlineSince ? <span className="sd-chip-on-fill">قطع از <Ltr>{offlineSince}</Ltr></span> : null}
                <span className="sd-chip-on-fill">سطح ۱ · سطح ۲</span>
                <span className="sd-chip-on-fill">بررسی خودکار هر ۶۰ ثانیه</span>
              </>
            ) : (
              <>
                <span className="sd-chip-on-fill">
                  آستانه جهش: <Ltr>{formatValue(Number(rocCfg.thresholds?.temp ?? rocCfg.rate_limit ?? 0.8), 1)} °C/10s</Ltr>
                </span>
                <span className="sd-chip-on-fill">
                  نسبت خروج: <Ltr>{formatValue(Number(rocCfg.exit_ratio ?? 0.3), 1)}</Ltr>
                </span>
                <span className="sd-chip-on-fill">
                  پایداری خروج: {faNum(Number(rocCfg.settling_hold_sec ?? 30))} ثانیه
                </span>
                <span className="sd-chip-on-fill">
                  <Ltr>max_live: {Number(rocCfg.max_live_duration_sec ?? 180)}s</Ltr>
                </span>
                <span className="sd-chip-on-fill">
                  <Ltr>lockout: {Number(rocCfg.lockout_cooldown_sec ?? 600)}s</Ltr>
                </span>
              </>
            )}
          </div>

          <div className="sd-banner__actions">
            {activeAlert && isAlertActive(activeAlert.status) ? (
              <Button
                variant="on-fill"
                size="sm"
                loading={busyAction === 'ack'}
                locked={!perms.canAckAlert}
                title={
                  perms.lockedBySupportSession
                    ? 'در حالت جلسه پشتیبانی فقط‌خواندنی قفل است'
                    : !perms.canAckAlert
                      ? 'نیازمند دسترسی اپراتور یا مالک'
                      : undefined
                }
                onClick={handleAck}
              >
                <Icon name="check" size="sm" />
                تأیید هشدار
              </Button>
            ) : null}
            {!isOffline ? (
              <Button
                variant="on-fill"
                size="sm"
                locked={!perms.canManageThresholds}
                title={perms.lockedBySupportSession ? 'در حالت فقط‌خواندنی قفل است' : undefined}
                onClick={() => setConfigOpen(true)}
              >
                <Icon name="sliders" size="sm" />
                تنظیم آستانه و RoC
              </Button>
            ) : null}
            <Link to="/alerts">
              <Button variant="on-fill" size="sm">
                مرکز هشدارها
              </Button>
            </Link>
          </div>
        </aside>
      </section>

      {/* Dual Chart Section */}
      <section
        className={['sd-charts', !hasPressure ? 'sd-charts--single' : ''].filter(Boolean).join(' ')}
        aria-label="نمودارهای سری زمانی"
      >
        <div className="sd-chart-card">
          <div className="sd-chart-head">
            <div>
              <h2>روند دما و رطوبت (<Ltr>TimescaleDB</Ltr>)</h2>
            </div>
            <div className="sd-controls">
              <div className="sd-ranges" role="group" aria-label="انتخاب متریک">
                <button
                  type="button"
                  className={['sd-range-btn', metricView === 'temp' ? 'is-active' : ''].filter(Boolean).join(' ')}
                  aria-pressed={metricView === 'temp'}
                  onClick={() => setMetricView('temp')}
                >
                  دما (<Ltr>°C</Ltr>)
                </button>
                <button
                  type="button"
                  className={['sd-range-btn', metricView === 'humidity' ? 'is-active' : ''].filter(Boolean).join(' ')}
                  aria-pressed={metricView === 'humidity'}
                  onClick={() => setMetricView('humidity')}
                >
                  رطوبت (<Ltr>%</Ltr>)
                </button>
              </div>
              <div className="sd-ranges" role="group" aria-label="بازه زمانی">
                {RANGE_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    aria-pressed={range === opt.value}
                    className={['sd-range-btn', range === opt.value ? 'is-active' : ''].filter(Boolean).join(' ')}
                    onClick={() => setRange(opt.value)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {mainPoints.length > 0 ? (
            <ThresholdChart
              inCard
              points={mainPoints}
              threshold={
                activeThreshold?.max_value != null
                  ? { value: activeThreshold.max_value, label: 'آستانه هشدار' }
                  : undefined
              }
              gapRanges={mainGapRanges}
              rocRanges={rocRanges}
              unit={metricView === 'temp' ? '°C' : '%'}
              digits={1}
              ariaLabel={`روند ${metricView === 'temp' ? 'دما' : 'رطوبت'} برای ${slot.name}`}
            />
          ) : (
            <p className="ps-hint" style={{ margin: '28px 0', textAlign: 'center' }}>
              داده‌ای برای این بازه وجود ندارد.
            </p>
          )}
        </div>

        {hasPressure ? (
          <div className="sd-chart-card">
            <div className="sd-chart-head">
              <h2>روند فشار محیط (<Ltr>hPa</Ltr> — تشخیص خودکار)</h2>
              <span className="ps-hint">بازه {RANGE_OPTIONS.find((r) => r.value === range)?.label}</span>
            </div>
            {pressurePoints.some((p) => p.value !== null) ? (
              <ThresholdChart
                inCard
                points={pressurePoints}
                gapRanges={pressureGapRanges}
                unit="hPa"
                digits={1}
                ariaLabel={`نمودار فشار محیط ${slot.name}`}
              />
            ) : (
              <p className="ps-hint" style={{ margin: '28px 0', textAlign: 'center' }}>
                داده فشار در بازه انتخاب‌شده ثبت نشده است.
              </p>
            )}
          </div>
        ) : null}
      </section>

      {/* Bottom 3 Panels */}
      <section className="sd-bottom" aria-label="جزئیات پیکربندی، عیب‌یابی و سخت‌افزار">
        {isOffline ? (
          /* Panel 1 (LOS): Escalation Timeline */
          <article className="sd-panel">
            <div>
              <div className="sd-panel__head">
                <h2>روند هشدار <Ltr>LOS</Ltr></h2>
                <Pill tone="warn">TIER 2</Pill>
              </div>
              <div className="sd-timeline" style={{ marginTop: 8 }}>
                <div className="sd-tline-item">
                  <span className="sd-tline-item__l">
                    <span className="sd-tline-dot" />
                    دریافت <Ltr>LWT OFFLINE</Ltr>
                  </span>
                  <Ltr>{offlineSince ?? '—'}</Ltr>
                </div>
                <div className="sd-tline-item">
                  <span className="sd-tline-item__l">
                    <span className="sd-tline-dot" />
                    ایجاد هشدار <Ltr>LOS · Tier 1</Ltr>
                  </span>
                  <Ltr>{activeAlert?.jalali_triggered_at ?? '—'}</Ltr>
                </div>
                <div className="sd-tline-item">
                  <span className="sd-tline-item__l">
                    <span className="sd-tline-dot sd-tline-dot--warn" />
                    ارتقا به <Ltr>Tier 2</Ltr> (دقیقه ۱۵)
                  </span>
                  <span>
                    {activeAlert?.escalated_tier2_at
                      ? !Number.isNaN(Date.parse(activeAlert.escalated_tier2_at))
                        ? clock.format(new Date(activeAlert.escalated_tier2_at))
                        : formatJalaliClock(activeAlert.escalated_tier2_at)
                      : 'در انتظار'}
                  </span>
                </div>
                <div className="sd-tline-item">
                  <span className="sd-tline-item__l">
                    <span className="sd-tline-dot sd-tline-dot--muted" />
                    سطح ۳ (توقف با تأیید اپراتور)
                  </span>
                  <span>{activeAlert?.status === 'ACKNOWLEDGED' ? 'متوقف‌شده' : 'در انتظار'}</span>
                </div>
              </div>
            </div>
            <p className="ps-hint" style={{ margin: 0 }}>
              پارسنس هیچ داده تله‌متری مصنوعی برای بازه قطع ثبت نمی‌کند.
            </p>
          </article>
        ) : (
          /* Panel 1 (Live): Thresholds Table */
          <article className="sd-panel">
            <div>
              <div className="sd-panel__head">
                <h2>آستانه‌های هشدار</h2>
                <Button
                  variant="line"
                  size="sm"
                  locked={!perms.canManageThresholds}
                  onClick={() => setConfigOpen(true)}
                >
                  ویرایش
                </Button>
              </div>
              <div className="sd-kv-list" style={{ marginTop: 6 }}>
                <div className="sd-kv">
                  <span className="sd-kv__k">حد بالای هشدار (دما)</span>
                  <span className="sd-kv__v">
                    <Num value={tempThreshold?.max_value ?? null} unit="°C" digits={1} />
                  </span>
                </div>
                <div className="sd-kv">
                  <span className="sd-kv__k">حد پایین مجاز (دما)</span>
                  <span className="sd-kv__v">
                    <Num value={tempThreshold?.min_value ?? null} unit="°C" digits={1} />
                  </span>
                </div>
                <div className="sd-kv">
                  <span className="sd-kv__k">بازه اطمینان بازگشت</span>
                  <span className="sd-kv__v">
                    <Num value={tempThreshold?.hysteresis ?? 0.5} unit="°C" digits={1} />
                  </span>
                </div>
                <div className="sd-kv">
                  <span className="sd-kv__k">تأخیر پایداری</span>
                  <span className="sd-kv__v">{faNum(tempThreshold?.breach_duration_sec ?? 120)} ثانیه</span>
                </div>
              </div>
            </div>
            <p className="ps-hint" style={{ margin: 0 }}>
              آستانه‌های تغییر سریع در پنجره تنظیمات قابل ویرایش است.
            </p>
          </article>
        )}

        {/* Panel 2: Diagnostics (Online) vs LOS Troubleshooting Checklist (Offline) */}
        <article className="sd-panel">
          {isOffline ? (
            <>
              <div>
                <div className="sd-panel__head">
                  <h2>عیب‌یابی قطع ارتباط</h2>
                  <Pill tone="line">
                    <Ltr>{slot.code}</Ltr> · آفلاین
                  </Pill>
                </div>
                <div className="sd-checklist" style={{ marginTop: 8 }}>
                  <button
                    type="button"
                    className="sd-check-item"
                    onClick={() => setLosChecks((p) => ({ ...p, power: !p.power }))}
                  >
                    <div>
                      <div className="sd-check-item__title">برق تابلو و فیوز تغذیه</div>
                      <div className="sd-check-item__sub">اطمینان از وصل بودن آداپتور و باتری پشتیبان</div>
                    </div>
                    <Pill tone={losChecks.power ? 'accent' : 'neutral'}>{losChecks.power ? 'بررسی شد' : 'بررسی‌نشده'}</Pill>
                  </button>

                  <button
                    type="button"
                    className="sd-check-item"
                    onClick={() => setLosChecks((p) => ({ ...p, antenna: !p.antenna }))}
                  >
                    <div>
                      <div className="sd-check-item__title">آنتن <Ltr>4G</Ltr> و اعتبار سیم‌کارت</div>
                      <div className="sd-check-item__sub">وضعیت بسته اینترنت و اتصال فیزیکی کانکتور</div>
                    </div>
                    <Pill tone={losChecks.antenna ? 'accent' : 'neutral'}>{losChecks.antenna ? 'بررسی شد' : 'بررسی‌نشده'}</Pill>
                  </button>
                </div>

                <div className="sd-diag-meter" style={{ marginTop: 10 }}>
                  <div className="sd-diag-meter__top">
                    <span>آخرین سیگنال پیش از قطع</span>
                    <Ltr>{rssi !== null && csq !== null ? `RSSI ${rssi} dBm · CSQ ${csq}/31` : 'ثبت نشده'}</Ltr>
                  </div>
                  <div className="sd-bar">
                    <div className="sd-bar__fill sd-bar__fill--warn" style={{ width: `${csq !== null ? Math.min(100, Math.round((csq / 31) * 100)) : 0}%` }} />
                  </div>
                </div>
              </div>

              <div className="stack">
                <div className="row">
                  <Button variant="line" size="sm" disabled title="دستگاه از زمان قطع در دسترس نیست">
                    <Icon name="pulse" size="sm" />
                    تست سلامت دستگاه
                  </Button>
                  <Link to="/install-requests">
                    <Button size="sm">
                      <Icon name="wrench" size="sm" />
                      ثبت درخواست بازدید نصاب
                    </Button>
                  </Link>
                </div>
                <div className="sd-notice-lock">
                  <Icon name="info" size="sm" />
                  <span>
                    دستور عیب‌یابی فقط به دستگاه آنلاین تحویل می‌شود{offlineSince ? <>؛ این سنسورپک از <Ltr>{offlineSince}</Ltr> آفلاین است</> : '.'}
                  </span>
                </div>
              </div>
            </>
          ) : (
            <>
              <div>
                <div className="sd-panel__head">
                  <h2>عیب‌یابی سخت‌افزار</h2>
                  <Pill tone="accent">
                    {appliedVer !== null && cfgVer !== null ? `نسخه ${faNum(appliedVer)} از ${faNum(cfgVer)} همگام` : 'در انتظار همگام‌سازی'}
                  </Pill>
                </div>

                <div className="stack" style={{ marginTop: 10 }}>
                  <div className="sd-diag-meter">
                    <div className="sd-diag-meter__top">
                      <span>سیگنال مودم</span>
                      <Ltr>{rssi !== null && csq !== null ? `RSSI ${rssi} dBm | CSQ ${csq}/31` : 'ثبت نشده'}</Ltr>
                    </div>
                    <div className="sd-bar">
                      <div className="sd-bar__fill" style={{ width: `${csq !== null ? Math.min(100, Math.round((csq / 31) * 100)) : 0}%` }} />
                    </div>
                  </div>

                  <div className="sd-diag-meter">
                    <div className="sd-diag-meter__top">
                      <span>حافظه آزاد دستگاه</span>
                      <Ltr>{ramUsed !== null && ramTotal !== null ? `${formatValue(ramUsed, 1)} / ${formatValue(ramTotal, 1)} KB` : 'ثبت نشده'}</Ltr>
                    </div>
                    <div className="sd-bar">
                      <div className="sd-bar__fill" style={{ width: `${ramUsed !== null && ramTotal ? Math.min(100, Math.round((ramUsed / ramTotal) * 100)) : 0}%` }} />
                    </div>
                  </div>

                  <div className="sd-kv">
                    <span className="sd-kv__k">نرم‌افزار و ساعت دستگاه</span>
                    <span className="sd-kv__v">
                      {fw ? <>نسخه <Ltr>{fw}</Ltr> · ساعت همگام</> : 'ثبت نشده'}
                    </span>
                  </div>
                </div>
              </div>

              <div className="stack">
                <div className="row">
                  <Button
                    size="sm"
                    variant="line"
                    loading={busyAction === 'diag'}
                    locked={!perms.canSendCommands || isPending}
                    onClick={() => void sendCommand('diagnostics')}
                  >
                    <Icon name="pulse" size="sm" />
                    تست سلامت دستگاه
                  </Button>
                  <Button
                    size="sm"
                    locked={!perms.canSendCommands || isPending}
                    onClick={() => setRebootOpen(true)}
                  >
                    <Icon name="power" size="sm" />
                    ریبوت سخت‌افزار
                  </Button>
                </div>
                {commands[0] ? (
                  <p className="ps-hint" style={{ margin: 0 }}>
                    آخرین فرمان: <Ltr>{commands[0].action} · {commands[0].status}</Ltr>
                  </p>
                ) : null}
              </div>
            </>
          )}
        </article>

        {/* Panel 3: Hardware Swap History */}
        <article className="sd-panel">
          <div>
            <div className="sd-panel__head">
              <h2>تاریخچه سخت‌افزار</h2>
              {photos.length > 0 ? <Pill tone="neutral">{faNum(photos.length)} تصویر</Pill> : null}
            </div>

            <div className="sd-kv-list" style={{ marginTop: 4, marginBottom: 8 }}>
              <div className="sd-kv">
                <span className="sd-kv__k">آخرین پیکربندی اعمال‌شده</span>
                <span className="sd-kv__v">
                  {appliedVer !== null && cfgVer !== null
                    ? `نسخه ${faNum(appliedVer)} از ${faNum(cfgVer)}`
                    : 'در انتظار همگام‌سازی'}
                </span>
              </div>
              <div className="sd-kv">
                <span className="sd-kv__k">آخرین نسخه نرم‌افزار</span>
                <span className="sd-kv__v">
                  {fw ? <Ltr>{fw}</Ltr> : 'ثبت نشده'}
                </span>
              </div>
            </div>

            <div className="sd-hw-list">
              {history.length === 0 ? (
                <p className="ps-hint" style={{ margin: 0 }}>
                  هنوز سخت‌افزار فعالی به این جایگاه متصل نشده است.
                </p>
              ) : (
                history.map((item) => {
                  const isActive = item.removed_at === null;
                  return (
                    <div key={item.id} className="sd-hw-item">
                      <div>
                        <div className="sd-hw-item__id">
                          <Ltr>{item.hardware_id}</Ltr>
                        </div>
                        <div className="sd-hw-item__meta">
                          {item.installed_jalali ?? 'نصب فعال'}
                          {item.replace_reason ? ` · ${item.replace_reason}` : ''}
                        </div>
                      </div>
                      <Pill tone={isActive ? 'alert' : 'neutral'}>{isActive ? 'متصل' : 'بازنشسته'}</Pill>
                    </div>
                  );
                })
              )}
            </div>
          </div>
          <p className="ps-hint" style={{ margin: 0 }}>
            جایگاه منطقی ثابت می‌ماند و سوابق تله‌متری هنگام تعویض قطعه حفظ می‌شوند.
          </p>
        </article>
      </section>

      <SlotConfigModal
        open={configOpen}
        onClose={() => setConfigOpen(false)}
        slotId={idKey(slot.id)}
        slotName={slot.name}
        initialThreshold={tempThreshold}
        initialRoc={rocCfg}
        onThresholdSaved={(saved) => {
          setThresholds((prev) => {
            const exists = prev.some((t) => t.metric_code === saved.metric_code);
            return exists ? prev.map((t) => (t.metric_code === saved.metric_code ? saved : t)) : [...prev, saved];
          });
        }}
        onRocSaved={(saved) => setRocRes(saved)}
      />

      <Modal
        open={rebootOpen}
        onClose={() => setRebootOpen(false)}
        title="تأیید ریبوت سخت‌افزار"
        subtitle={`${slot.name} (${slot.code})`}
        size="sm"
      >
        <div className="stack">
          <p className="ps-hint" style={{ margin: 0, lineHeight: 1.7 }}>
            با ارسال فرمان <Ltr>REBOOT</Ltr>، سنسورپک مجدداً راه‌اندازی می‌شود و برای حدود ۲۰ تا ۴۰ ثانیه داده‌ای
            ارسال نخواهد شد. آیا اطمینان دارید؟
          </p>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setRebootOpen(false)}>انصراف</Button>
            <Button loading={busyAction === 'reboot'} onClick={() => void sendCommand('reboot')}>
              ارسال فرمان ریبوت
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
