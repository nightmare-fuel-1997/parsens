import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import type {
  AlertItem,
  InstallationRequest,
  MaintenanceMute,
  SensorGroup,
  SensorSlot,
  SlotThreshold,
  TelemetryPoint,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { usePermissions } from '../auth/permissions';
import { useSupportSession } from '../auth/SupportSessionContext';
import { Sparkline } from '../components/charts/Sparkline';
import { ThresholdChart, type ChartPoint, type IndexRange } from '../components/charts/ThresholdChart';
import { DashboardSkeleton } from '../components/dashboard/DashboardSkeleton';
import { EmptyOrgState } from '../components/dashboard/EmptyOrgState';
import { SupportSessionPanel } from '../components/session/SupportSessionPanel';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';
import { Ltr, Num, Pill, type PillTone } from '../components/ui/primitives';
import { SlotEdgeRail, StatusRail, type RailSegment, type RailTone } from '../components/ui/StatusRail';
import { useToast } from '../components/ui/Toast';
import { api } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { clock, faNum, formatValue } from '../lib/format';
import { useLive } from '../lib/LiveContext';
import {
  formatJalaliClock,
  formatMuteEnd,
  hasMetric,
  hasSensorError,
  idKey,
  isAlertActive,
  isMuteCurrentlyActive,
  isSlotFault,
  isSlotOffline,
  isSlotOnline,
  isSlotPending,
  sameId,
  sortTelemetryChronological,
} from '../lib/slotStatus';
import { ParsenseSocket } from '../lib/ws';

type StatusFilter = 'all' | 'alert' | 'offline' | 'ok';

function findNullRanges(points: ChartPoint[]): IndexRange[] {
  const ranges: IndexRange[] = [];
  let start = -1;
  points.forEach((pt, idx) => {
    if (pt.value === null) {
      if (start < 0) start = idx;
    } else if (start >= 0) {
      ranges.push({ startIdx: start, endIdx: idx - 1, label: 'قطع داده' });
      start = -1;
    }
  });
  if (start >= 0) ranges.push({ startIdx: start, endIdx: points.length - 1, label: 'قطع (LOS)' });
  return ranges;
}

function slotVisualTone(slot: SensorSlot, activeAlert?: AlertItem, isMuted?: boolean): RailTone {
  if (isSlotOffline(slot.provisioning_status)) return 'ink';
  if (isSlotPending(slot.provisioning_status)) return 'dashed';
  if (isSlotFault(slot.provisioning_status)) return 'warn';
  if (activeAlert?.severity === 'CRITICAL') return 'warn';
  if (isMuted) return 'muted';
  if (activeAlert) return 'accent';
  return 'fill';
}

function slotStatusBadge(
  slot: SensorSlot,
  activeAlert?: AlertItem,
  isMuted?: boolean,
): { label: string; tone: PillTone } {
  if (isSlotOffline(slot.provisioning_status)) return { label: 'قطع ارتباط', tone: 'ink' };
  if (isSlotPending(slot.provisioning_status)) return { label: 'در انتظار نصب', tone: 'line' };
  if (isSlotFault(slot.provisioning_status)) return { label: 'خطای سنسور', tone: 'warn' };
  if (activeAlert?.severity === 'CRITICAL') {
    const tier = activeAlert.escalated_tier3_at ? 'بحرانی (سطح ۳)' : activeAlert.escalated_tier2_at ? 'بحرانی (سطح ۲)' : 'بحرانی';
    return { label: tier, tone: 'warn' };
  }
  if (activeAlert) return { label: 'هشدار', tone: 'warn' };
  if (isMuted) return { label: 'بی‌صدا (نگهداری)', tone: 'neutral' };
  return { label: 'عادی و برخط', tone: 'accent' };
}

function buildSegments(slots: SensorSlot[], alertBySlot: Map<string, AlertItem>, mutedIds: Set<string>): RailSegment[] {
  let ok = 0;
  let warn = 0;
  let los = 0;
  let pending = 0;
  let muted = 0;
  slots.forEach((s) => {
    const key = idKey(s.id);
    const al = alertBySlot.get(key);
    if (isSlotOffline(s.provisioning_status)) los++;
    else if (isSlotPending(s.provisioning_status)) pending++;
    else if (isSlotFault(s.provisioning_status) || al) warn++;
    else if (mutedIds.has(key)) muted++;
    else ok++;
  });
  return [
    { tone: 'fill', count: ok, label: `${faNum(ok)} عادی` },
    { tone: 'warn', count: warn, label: `${faNum(warn)} هشدار یا خطا` },
    { tone: 'ink', count: los, label: `${faNum(los)} قطع` },
    { tone: 'muted', count: muted, label: `${faNum(muted)} بی‌صدا` },
    { tone: 'dashed', count: pending, label: `${faNum(pending)} در انتظار نصب` },
  ];
}

export function DashboardPage() {
  const { user } = useAuth();
  const perms = usePermissions();
  const { session } = useSupportSession();
  const { wsStatus, lastUpdatedAt, refreshCounts, simulateDisconnect, subscribeAlerts } = useLive();
  const { push } = useToast();
  const [searchParams] = useSearchParams();

  const devState = import.meta.env.DEV ? searchParams.get('state') : null;
  const orgName = session?.orgName ?? user?.org_name ?? 'سازمان پارسنس';

  const [loading, setLoading] = useState(true);
  const [groups, setGroups] = useState<SensorGroup[]>([]);
  const [slots, setSlots] = useState<SensorSlot[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [mutes, setMutes] = useState<MaintenanceMute[]>([]);
  const [requests, setRequests] = useState<InstallationRequest[]>([]);
  const [latestMap, setLatestMap] = useState<Record<string, TelemetryPoint>>({});
  const [seriesMap, setSeriesMap] = useState<Record<string, TelemetryPoint[]>>({});
  const [thresholdMap, setThresholdMap] = useState<Record<string, SlotThreshold[]>>({});

  const [selectedGroupId, setSelectedGroupId] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [focusedSlotId, setFocusedSlotId] = useState<string>('');
  const [ackBusy, setAckBusy] = useState(false);

  const wsLostTriggeredRef = useRef(false);
  useEffect(() => {
    if (devState === 'ws_lost' && wsStatus === 'connected' && !wsLostTriggeredRef.current) {
      wsLostTriggeredRef.current = true;
      simulateDisconnect();
    }
  }, [devState, wsStatus, simulateDisconnect]);

  const loadFleet = useCallback(async (signal?: AbortSignal) => {
    const [gRes, sRes, aRes, mRes, rRes] = await Promise.allSettled([
      api<SensorGroup[]>('/groups/', { signal }),
      api<SensorSlot[]>('/slots/', { signal }),
      api<AlertItem[]>('/alerts/?status=active', { signal }),
      api<MaintenanceMute[]>('/mutes/', { signal }),
      api<InstallationRequest[]>('/provisioning/requests/?status=pending', { signal }),
    ]);
    if (signal?.aborted) return;

    const nextGroups = gRes.status === 'fulfilled' && Array.isArray(gRes.value) ? gRes.value : [];
    const nextSlots = sRes.status === 'fulfilled' && Array.isArray(sRes.value) ? sRes.value : [];
    const nextAlerts = aRes.status === 'fulfilled' && Array.isArray(aRes.value) ? aRes.value : [];
    const nextMutes = mRes.status === 'fulfilled' && Array.isArray(mRes.value) ? mRes.value : [];
    const nextRequests = rRes.status === 'fulfilled' && Array.isArray(rRes.value) ? rRes.value : [];

    setGroups(nextGroups);
    setSlots(nextSlots);
    setAlerts(nextAlerts);
    setMutes(nextMutes);
    setRequests(nextRequests);

    const activeSlotIds = nextSlots
      .filter((s) => !isSlotPending(s.provisioning_status))
      .map((s) => idKey(s.id));
    const latestResults = await Promise.allSettled(
      activeSlotIds.map(async (id) => ({
        id,
        point: await api<TelemetryPoint>(`/slots/${id}/telemetry/latest/`, { signal }),
      })),
    );
    if (signal?.aborted) return;

    const nextLatest: Record<string, TelemetryPoint> = {};
    latestResults.forEach((res) => {
      if (res.status === 'fulfilled' && res.value.point) {
        nextLatest[res.value.id] = res.value.point;
      }
    });
    setLatestMap(nextLatest);

    // Fetch compact sparkline series for each active slot in background
    const seriesResults = await Promise.allSettled(
      activeSlotIds.map(async (id) => ({
        id,
        points: await api<TelemetryPoint[]>(`/slots/${id}/telemetry/?limit=24`, { signal }),
      })),
    );
    if (signal?.aborted) return;
    const nextSeries: Record<string, TelemetryPoint[]> = {};
    seriesResults.forEach((res) => {
      if (res.status === 'fulfilled' && Array.isArray(res.value.points)) {
        nextSeries[res.value.id] = sortTelemetryChronological(res.value.points);
      }
    });
    setSeriesMap(nextSeries);

    // Default hero selection prioritizes active critical alert slot
    setFocusedSlotId((prev) => {
      if (prev && nextSlots.some((s) => sameId(s.id, prev))) return prev;
      const hotAlert = nextAlerts.find((a) => isAlertActive(a.status));
      return idKey(hotAlert?.slot_id ?? nextSlots[0]?.id);
    });
  }, []);

  useEffect(() => {
    if (devState === 'loading' || devState === 'empty') {
      setLoading(false);
      return;
    }
    const ac = new AbortController();
    setLoading(true);
    void loadFleet(ac.signal).finally(() => {
      if (!ac.signal.aborted) setLoading(false);
    });
    return () => ac.abort();
  }, [devState, loadFleet]);

  // Reload active alerts cleanly on global WS alert_event
  useEffect(() => {
    return subscribeAlerts(() => {
      api<AlertItem[]>('/alerts/?status=active')
        .then((list) => Array.isArray(list) && setAlerts(list))
        .catch(() => {});
    });
  }, [subscribeAlerts]);

  // Fetch thresholds and subscribe focused slot live socket
  useEffect(() => {
    if (!focusedSlotId || devState === 'loading' || devState === 'empty') return;
    const ac = new AbortController();
    api<SlotThreshold[]>(`/thresholds/?slot_id=${encodeURIComponent(focusedSlotId)}`, { signal: ac.signal })
      .then((list) => {
        if (!ac.signal.aborted && Array.isArray(list)) {
          setThresholdMap((prev) => ({ ...prev, [focusedSlotId]: list }));
        }
      })
      .catch(() => {});

    const sock = new ParsenseSocket(`/ws/slots/${focusedSlotId}/telemetry`, {
      onMessage: (payload) => {
        if (payload && typeof payload === 'object' && 'metrics' in payload) {
          const raw = payload as Partial<TelemetryPoint>;
          setLatestMap((prev) => {
            const cur = prev[focusedSlotId];
            return {
              ...prev,
              [focusedSlotId]: {
                server_received_ts: raw.server_received_ts ?? cur?.server_received_ts ?? new Date().toISOString(),
                device_ts: raw.device_ts ?? cur?.device_ts ?? null,
                jalali_ts: raw.jalali_ts ?? cur?.jalali_ts ?? '',
                slot_id: raw.slot_id ?? focusedSlotId,
                unit_id: raw.unit_id ?? cur?.unit_id ?? null,
                metrics: raw.metrics ?? cur?.metrics ?? {},
                sensor_errors: Array.isArray(raw.sensor_errors) ? raw.sensor_errors : [],
                clock_drift: raw.clock_drift ?? cur?.clock_drift ?? null,
              },
            };
          });
        }
      },
    });
    sock.connect();
    return () => {
      ac.abort();
      sock.disconnect();
    };
  }, [focusedSlotId, devState]);

  const alertBySlot = useMemo(() => {
    const map = new Map<string, AlertItem>();
    alerts.forEach((a) => {
      const k = idKey(a.slot_id);
      if (isAlertActive(a.status) && k && !map.has(k)) {
        map.set(k, a);
      }
    });
    return map;
  }, [alerts]);

  const mutedIds = useMemo(() => {
    const set = new Set<string>();
    mutes.forEach((m) => {
      if (!isMuteCurrentlyActive(m)) return;
      if (m.slot_id != null) set.add(idKey(m.slot_id));
      if (m.group_id != null) {
        slots.filter((s) => sameId(s.group_id, m.group_id)).forEach((s) => set.add(idKey(s.id)));
      }
    });
    return set;
  }, [mutes, slots]);

  const fleetStats = useMemo(() => {
    const total = slots.length;
    const online = slots.filter((s) => isSlotOnline(s.provisioning_status)).length;
    const los = slots.filter((s) => isSlotOffline(s.provisioning_status)).length;
    const pending = slots.filter((s) => isSlotPending(s.provisioning_status)).length;
    const sla = total > 0 ? Math.round((online / total) * 1000) / 10 : 0;
    const activeAlerts = alerts.filter((a) => isAlertActive(a.status)).length;
    const mutedCount = mutedIds.size;
    const activeMute = mutes.find((m) => isMuteCurrentlyActive(m));
    const latestMuteEnd = activeMute ? formatMuteEnd(activeMute) : undefined;
    return { total, online, los, pending, sla, activeAlerts, mutedCount, latestMuteEnd };
  }, [slots, alerts, mutedIds, mutes]);

  const filteredSlots = useMemo(() => {
    return slots.filter((slot) => {
      if (selectedGroupId === '__ungrouped__' && slot.group_id !== null) return false;
      if (selectedGroupId !== 'all' && selectedGroupId !== '__ungrouped__' && !sameId(slot.group_id, selectedGroupId)) {
        return false;
      }
      const hasAlert = alertBySlot.has(idKey(slot.id));
      const isOffOrFault = isSlotOffline(slot.provisioning_status) || isSlotFault(slot.provisioning_status);
      const pending = isSlotPending(slot.provisioning_status);
      if (statusFilter === 'alert') return hasAlert;
      if (statusFilter === 'offline') return isOffOrFault || pending;
      if (statusFilter === 'ok') return !hasAlert && !isOffOrFault && !pending;
      return true;
    });
  }, [slots, selectedGroupId, statusFilter, alertBySlot]);

  const bands = useMemo(() => {
    const list: { id: string; title: string; subtitle?: string | null; items: SensorSlot[] }[] = [];
    groups.forEach((g) => {
      const items = filteredSlots.filter((s) => sameId(s.group_id, g.id));
      if (items.length > 0) {
        list.push({ id: idKey(g.id), title: g.name, subtitle: g.description, items });
      }
    });
    const ungrouped = filteredSlots.filter((s) => s.group_id === null);
    if (ungrouped.length > 0) {
      list.push({
        id: '__ungrouped__',
        title: 'جایگاه‌های مستقل (بدون گروه)',
        subtitle: 'جایگاه‌های متصل بدون عضویت در گروه مکانی',
        items: ungrouped,
      });
    }
    return list;
  }, [groups, filteredSlots]);

  if (devState === 'loading' || loading) {
    return <DashboardSkeleton orgName={orgName} />;
  }

  if (devState === 'empty' || slots.length === 0) {
    return <EmptyOrgState orgName={orgName} requests={requests} canRequestInstall={perms.canRequestInstall} />;
  }

  const focusedSlot = slots.find((s) => sameId(s.id, focusedSlotId)) ?? slots[0];
  const focusedKey = idKey(focusedSlot.id);
  const focusedLatest = latestMap[focusedKey];
  const focusedSeries = seriesMap[focusedKey] ?? [];
  const focusedAlert = alertBySlot.get(focusedKey);
  const focusedThreshold = (thresholdMap[focusedKey] ?? []).find((t) => t.metric_code === 'temp');
  const focusedBadge = slotStatusBadge(focusedSlot, focusedAlert, mutedIds.has(focusedKey));
  const focusedChartPoints: ChartPoint[] = focusedSeries.map((pt) => ({
    label: formatJalaliClock(pt.jalali_ts),
    value: typeof pt.metrics?.temp === 'number' ? pt.metrics.temp : null,
  }));
  const focusedGapRanges = findNullRanges(focusedChartPoints);
  const focusedRocRanges: IndexRange[] =
    focusedAlert?.alert_type === 'ROC_SPIKE' && focusedChartPoints.length >= 6
      ? [{ startIdx: focusedChartPoints.length - 5, endIdx: focusedChartPoints.length - 1, label: 'جهش سریع' }]
      : [];

  const isStaleFeed = wsStatus === 'reconnecting' || wsStatus === 'disconnected' || devState === 'ws_lost';
  const ungroupedCount = slots.filter((s) => s.group_id === null).length;

  const handleAckFocused = async () => {
    if (!focusedAlert || !perms.canAckAlert) return;
    setAckBusy(true);
    try {
      await api(`/alerts/${focusedAlert.alert_id}/acknowledge/`, { method: 'POST' });
      setAlerts((prev) => prev.filter((a) => a.alert_id !== focusedAlert.alert_id));
      await refreshCounts();
      push({ title: 'هشدار تأیید شد', detail: `${focusedSlot.name} در وضعیت پیگیری ثبت شد.`, tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در تأیید هشدار', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setAckBusy(false);
    }
  };

  const donutRadius = 30;
  const donutCircum = 2 * Math.PI * donutRadius;
  const donutDash = (Math.min(100, fleetStats.sla) / 100) * donutCircum;

  const dashboardNode = (
    <div className={['db-wrap', isStaleFeed ? 'is-stale-feed' : ''].filter(Boolean).join(' ')}>
      <div className="db-head">
        <div>
          <h1 className="db-head__title">داشبورد زنده پایش محیطی</h1>
          <p className="db-head__sub">
            {orgName} · {faNum(fleetStats.total)} جایگاه پایش · آخرین همگام‌سازی{' '}
            <Ltr>{lastUpdatedAt ? clock.format(new Date(lastUpdatedAt)) : '—'}</Ltr>
          </p>
        </div>

        <div className="db-head__actions">
          {isStaleFeed ? (
            <span className="db-stale-pill">
              <Icon name="offline" size="sm" />
              داده کش‌شده (آفلاین)
            </span>
          ) : null}
          <Link to="/alerts" style={{ textDecoration: 'none' }}>
            <Button variant="line" size="sm">
              <Icon name="bell" size="sm" />
              هشدارها ({faNum(fleetStats.activeAlerts)})
            </Button>
          </Link>
          <Link to="/install-requests" style={{ textDecoration: 'none' }}>
            <Button size="sm" locked={!perms.canRequestInstall}>
              <Icon name="plus" size="sm" />
              درخواست نصب
            </Button>
          </Link>
        </div>
      </div>

      {/* Desktop Fleet Status Ribbon */}
      <section className="db-ribbon" aria-label="خلاصه وضعیت ناوگان" data-tour="dashboard-ribbon">
        <div className="db-ribbon__top">
          <div className="db-ribbon__rail">
            <div className="db-ribbon__sla">
              <strong>
                <Ltr>{formatValue(fleetStats.sla, 1)}%</Ltr>
              </strong>
              <span>پایداری اتصال ناوگان ({faNum(fleetStats.online)} از {faNum(fleetStats.total)} جایگاه فعال)</span>
            </div>
            <StatusRail
              segments={buildSegments(slots, alertBySlot, mutedIds)}
              ariaLabel={`پراکندگی وضعیت ${faNum(fleetStats.total)} جایگاه`}
            />
          </div>
          <div className="db-kpis">
            <span className="db-kpi-chip">
              <span className="db-kpi-dot db-kpi-dot--fill" />
              {faNum(fleetStats.online)} متصل
            </span>
            <span className={fleetStats.activeAlerts > 0 ? 'db-kpi-chip db-kpi-chip--warn' : 'db-kpi-chip'}>
              <span className="db-kpi-dot db-kpi-dot--ink" />
              {faNum(fleetStats.activeAlerts)} هشدار فعال
            </span>
            <span className="db-kpi-chip">
              <span className="db-kpi-dot db-kpi-dot--ink" />
              {faNum(fleetStats.los)} قطع ارتباط
            </span>
            <span className="db-kpi-chip">
              <span className="db-kpi-dot db-kpi-dot--muted" />
              {faNum(fleetStats.pending)} در انتظار نصب
            </span>
            {fleetStats.mutedCount > 0 ? (
              <span className="db-kpi-chip">
                {faNum(fleetStats.mutedCount)} بی‌صدا تا <Ltr>{fleetStats.latestMuteEnd ?? '۲۱:۰۰'}</Ltr>
              </span>
            ) : null}
          </div>
        </div>
      </section>

      {/* Mobile Radial Fleet Summary Card */}
      <section className="db-mfleet" aria-label="وضعیت ناوگان موبایل">
        <div className="db-mfleet__top">
          <div className="db-donut" role="img" aria-label={`پایداری ${formatValue(fleetStats.sla, 1)} درصد`}>
            <svg viewBox="0 0 74 74">
              <circle className="db-donut__track" cx="37" cy="37" r={donutRadius} />
              <circle
                className="db-donut__arc"
                cx="37"
                cy="37"
                r={donutRadius}
                strokeDasharray={`${donutDash} ${donutCircum}`}
              />
            </svg>
            <div className="db-donut__center">
              <Ltr>{formatValue(fleetStats.sla, 1)}%</Ltr>
            </div>
          </div>
          <div className="db-mfleet__stats">
            <div className="db-mfleet__title">خلاصه ناوگان پایش</div>
            <div className="db-mfleet__sub">
              {faNum(fleetStats.online)} متصل از {faNum(fleetStats.total)} جایگاه تعریف‌شده
            </div>
          </div>
        </div>
        <div className="db-mfleet__grid">
          <div className="db-mstat">
            <span className="db-mstat__lbl">کل نقاط</span>
            <span className="db-mstat__val">{faNum(fleetStats.total)}</span>
          </div>
          <div className="db-mstat">
            <span className="db-mstat__lbl">متصل</span>
            <span className="db-mstat__val">{faNum(fleetStats.online)}</span>
          </div>
          <div className={fleetStats.activeAlerts > 0 ? 'db-mstat db-mstat--warn' : 'db-mstat'}>
            <span className="db-mstat__lbl">هشدار فعال</span>
            <span className="db-mstat__val">{faNum(fleetStats.activeAlerts)}</span>
          </div>
          <div className="db-mstat">
            <span className="db-mstat__lbl">قطع ارتباط</span>
            <span className="db-mstat__val">{faNum(fleetStats.los)}</span>
          </div>
          <div className="db-mstat">
            <span className="db-mstat__lbl">در انتظار نصب</span>
            <span className="db-mstat__val">{faNum(fleetStats.pending)}</span>
          </div>
          <div className="db-mstat">
            <span className="db-mstat__lbl">بی‌صدا</span>
            <span className="db-mstat__val">{faNum(fleetStats.mutedCount)}</span>
          </div>
        </div>
      </section>

      {/* Group Chips + Status Filter */}
      <div className="db-toolbar" data-tour="dashboard-filters">
        <div className="db-chips" role="tablist" aria-label="فیلتر بر اساس گروه">
          <button
            type="button"
            role="tab"
            aria-selected={selectedGroupId === 'all'}
            className={['db-chip', selectedGroupId === 'all' ? 'is-active' : ''].filter(Boolean).join(' ')}
            onClick={() => setSelectedGroupId('all')}
          >
            همه گروه‌ها
            <span className="db-chip__cnt">{faNum(slots.length)}</span>
          </button>
          {groups.map((g) => {
            const gId = idKey(g.id);
            const count = slots.filter((s) => sameId(s.group_id, g.id)).length;
            const active = sameId(selectedGroupId, g.id);
            return (
              <button
                key={gId}
                type="button"
                role="tab"
                aria-selected={active}
                className={['db-chip', active ? 'is-active' : ''].filter(Boolean).join(' ')}
                onClick={() => setSelectedGroupId(gId)}
              >
                {g.name}
                <span className="db-chip__cnt">{faNum(count)}</span>
              </button>
            );
          })}
          {ungroupedCount > 0 ? (
            <button
              type="button"
              role="tab"
              aria-selected={selectedGroupId === '__ungrouped__'}
              className={['db-chip', selectedGroupId === '__ungrouped__' ? 'is-active' : ''].filter(Boolean).join(' ')}
              onClick={() => setSelectedGroupId('__ungrouped__')}
            >
              مستقل
              <span className="db-chip__cnt">{faNum(ungroupedCount)}</span>
            </button>
          ) : null}
        </div>

        <div className="db-filters" role="group" aria-label="فیلتر وضعیت">
          {(
            [
              ['all', 'همه وضعیت‌ها'],
              ['alert', 'دارای هشدار'],
              ['offline', 'قطع و خطا'],
              ['ok', 'عادی'],
            ] as [StatusFilter, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={statusFilter === key}
              className={['db-filter-btn', statusFilter === key ? 'is-active' : ''].filter(Boolean).join(' ')}
              onClick={() => setStatusFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Focused Slot Hero Card */}
      <section className="db-hero" aria-label={`تمرکز زنده: ${focusedSlot.name}`} data-tour="dashboard-hero">
        <div className="db-hero__main">
          <div>
            <div className="db-hero__top">
              <div>
                <div className="db-hero__eyebrow">
                  <span>{focusedSlot.group_name ?? 'جایگاه مستقل'}</span>
                  <span>·</span>
                  <Ltr>{focusedSlot.code}</Ltr>
                  {focusedSlot.hardware_id ? (
                    <>
                      <span>·</span>
                      <Ltr>{focusedSlot.hardware_id}</Ltr>
                    </>
                  ) : null}
                </div>
                <h2 className="db-hero__title">{focusedSlot.name}</h2>
              </div>
              <Pill tone={focusedBadge.tone}>{focusedBadge.label}</Pill>
            </div>
            {focusedSlot.location_note ? (
              <p className="ps-hint" style={{ margin: '4px 0 0' }}>
                {focusedSlot.location_note}
              </p>
            ) : null}
          </div>

          <div className="db-hero__readings">
            <div className="db-reading">
              <span className="db-reading__lbl">
                <span>دمای محیط</span>
                <Icon name="thermo" size="sm" />
              </span>
              <span className="db-reading__val">
                {hasSensorError(focusedLatest, 'temp') ? (
                  'خطای سنسور'
                ) : (
                  <Num value={focusedLatest?.metrics?.temp ?? null} unit="°C" digits={1} />
                )}
              </span>
              <span className="db-reading__sub">
                {focusedThreshold?.max_value !== null && focusedThreshold?.max_value !== undefined ? (
                  <>
                    آستانه سقف: <Num value={focusedThreshold.max_value} unit="°C" digits={1} />
                  </>
                ) : (
                  'پایش مستمر'
                )}
              </span>
            </div>

            <div className="db-reading">
              <span className="db-reading__lbl">
                <span>رطوبت نسبی</span>
                <Icon name="drop" size="sm" />
              </span>
              <span className="db-reading__val">
                <Num value={focusedLatest?.metrics?.humidity ?? null} unit="%" digits={1} />
              </span>
              <span className="db-reading__sub">ارسال هر {faNum(focusedSlot.report_interval_sec)} ثانیه</span>
            </div>

            {hasMetric(focusedSlot, 'pressure') ? (
              <div className="db-reading">
                <span className="db-reading__lbl">
                  <span>فشار جو</span>
                  <Pill tone="accent">خودکار</Pill>
                </span>
                <span className="db-reading__val">
                  <Num value={focusedLatest?.metrics?.pressure ?? null} unit="hPa" digits={1} />
                </span>
                <span className="db-reading__sub">شناسایی خودکار سنسور</span>
              </div>
            ) : null}
          </div>
        </div>

        <div className="db-hero__chart">
          <div className="db-hero__chart-head">
            <span className="db-hero__chart-title">روند ۲۴ ساعت اخیر دما</span>
            <span>
              {focusedGapRanges.length > 0
                ? 'دارای بازه قطع داده (بدون اتصال خط)'
                : focusedRocRanges.length > 0
                  ? 'جهش سریع RoC در پنجره اخیر'
                  : 'به‌روزرسانی بلادرنگ'}
            </span>
          </div>
          {focusedChartPoints.length > 0 ? (
            <ThresholdChart
              inCard
              points={focusedChartPoints}
              threshold={
                focusedThreshold?.max_value !== null && focusedThreshold?.max_value !== undefined
                  ? { value: focusedThreshold.max_value, label: 'آستانه سقف' }
                  : undefined
              }
              gapRanges={focusedGapRanges}
              rocRanges={focusedRocRanges}
              unit="°C"
              digits={1}
              ariaLabel={`نمودار دمای ${focusedSlot.name}`}
            />
          ) : (
            <p className="ps-hint" style={{ margin: 'auto 0', textAlign: 'center' }}>
              سخت‌افزار این جایگاه هنوز نصب و راه‌اندازی نشده است.
            </p>
          )}
        </div>

        <aside className="db-cond" aria-label="وضعیت عملیاتی و اقدام سریع">
          <div className="db-cond__head">
            <span
              className={[
                'db-cond__badge',
                focusedAlert?.severity === 'CRITICAL' ? 'db-cond__badge--alert' : '',
              ]
                .filter(Boolean)
                .join(' ')}
            >
              <Icon name={focusedAlert ? 'alert' : 'shield'} size="sm" />
              {focusedAlert?.alert_type === 'ROC_SPIKE'
                ? 'جهش سریع دما'
                : focusedAlert
                  ? focusedBadge.label
                  : 'وضعیت پایدار'}
            </span>
            {focusedLatest?.jalali_ts ? <Ltr>{formatJalaliClock(focusedLatest.jalali_ts)}</Ltr> : null}
          </div>

          <div>
            <h3 className="db-cond__title">
              {focusedAlert
                ? focusedAlert.message
                : isSlotFault(focusedSlot.provisioning_status)
                  ? 'اختلال سنسور دما گزارش شده است'
                  : isSlotPending(focusedSlot.provisioning_status)
                    ? 'در انتظار نصب سخت‌افزار در محل'
                    : 'تمام پارامترها در محدوده مجاز'}
            </h3>
            <p className="db-cond__desc">
              {focusedAlert?.alert_type === 'ROC_SPIKE'
                ? 'پایش هوشمند سرعت تغییر با مهلت ۵۵ ثانیه جهت جلوگیری از هشدار کاذب و ثبت جهش حرارتی واقعی فعال است.'
                : isSlotOffline(focusedSlot.provisioning_status)
                  ? 'عدم دریافت بسته MQTT از سخت‌افزار؛ آخرین داده ثبت‌شده با خط‌چین حفظ شده و خط قطع هرگز بازسازی نمی‌شود.'
                  : 'تایید و پیگیری هشدار یا مشاهده گزارش لحظه‌ای جایگاه از دکمه‌های زیر در دسترس است.'}
            </p>
          </div>

          <div className="db-cond__facts">
            <div className="db-cond__fact">
              <span>مهلت تأیید جهش</span>
              <strong>{faNum(Number(focusedSlot.roc_config?.grace_sec ?? 55))} ثانیه</strong>
            </div>
            <div className="db-cond__fact">
              <span>تشدید هشدار</span>
              <strong>{focusedAlert?.escalated_tier2_at ? 'سطح ۲ فعال' : focusedAlert ? 'سطح ۱ فعال' : 'عادی'}</strong>
            </div>
          </div>

          <div className="db-cond__actions">
            {focusedAlert ? (
              <Button
                variant="on-fill"
                size="sm"
                loading={ackBusy}
                locked={!perms.canAckAlert}
                title={
                  perms.lockedBySupportSession
                    ? 'جلسه پشتیبانی در حالت فقط‌خواندنی است'
                    : !perms.canAckAlert
                      ? 'فقط اپراتور یا مالک مجاز است'
                      : undefined
                }
                onClick={handleAckFocused}
              >
                <Icon name="check" size="sm" />
                تأیید و پیگیری
              </Button>
            ) : null}
            <Link to={`/slots/${focusedSlot.id}`} style={{ textDecoration: 'none' }}>
              <Button variant="on-fill" size="sm">
                پرونده جایگاه
                <Icon name="back" size="sm" />
              </Button>
            </Link>
          </div>
        </aside>
      </section>

      {/* Group Facility Bands */}
      <div className="db-bands" data-tour="dashboard-slots">
        {bands.length === 0 ? (
          <div className="ps-notice ps-notice--info">
            هیچ جایگاهی با فیلتر فعلی یافت نشد؛ برای مشاهده ناوگان کامل فیلتر وضعیت را روی «همه وضعیت‌ها» قرار دهید.
          </div>
        ) : (
          bands.map((band) => (
            <section key={band.id} className="db-band" aria-label={band.title}>
              <div className="db-band__head">
                <div className="db-band__info">
                  <h2 className="db-band__title">
                    {band.title}
                    <Pill tone="neutral">{faNum(band.items.length)} جایگاه</Pill>
                  </h2>
                  {band.subtitle ? <p className="db-band__sub">{band.subtitle}</p> : null}
                </div>
                <div className="db-band__railwrap">
                  <StatusRail
                    segments={buildSegments(band.items, alertBySlot, mutedIds)}
                    ariaLabel={`نوار وضعیت ${band.title}`}
                  />
                </div>
              </div>

              <div className="db-slots">
                {band.items.map((slot) => {
                  const sKey = idKey(slot.id);
                  const pt = latestMap[sKey];
                  const al = alertBySlot.get(sKey);
                  const muted = mutedIds.has(sKey);
                  const badge = slotStatusBadge(slot, al, muted);
                  const railTone = slotVisualTone(slot, al, muted);
                  const isFocused = sameId(slot.id, focusedSlot.id);
                  const sparkVals = (seriesMap[sKey] ?? []).slice(-12).map((p) =>
                    typeof p.metrics?.temp === 'number' ? p.metrics.temp : null,
                  );

                  return (
                    <article
                      key={sKey}
                      className={['db-slot', isFocused ? 'is-focused' : ''].filter(Boolean).join(' ')}
                    >
                      <SlotEdgeRail tone={railTone} />
                      <div className="db-slot__top">
                        <button
                          type="button"
                          className="db-slot__namebtn"
                          onClick={() => setFocusedSlotId(sKey)}
                          aria-pressed={isFocused}
                        >
                          <span className="db-slot__name">{slot.name}</span>
                          <span className="db-slot__code">
                            <Ltr>{slot.code}</Ltr>
                            {slot.location_note ? ` · ${slot.location_note}` : ''}
                          </span>
                        </button>
                        <Pill tone={badge.tone}>{badge.label}</Pill>
                      </div>

                      <div className="db-slot__metrics">
                        <div className="db-slot__nums">
                          {isSlotPending(slot.provisioning_status) ? (
                            <span className="db-slot__sec">آماده نصب سخت‌افزار</span>
                          ) : (
                            <>
                              <span className="db-slot__temp">
                                {hasSensorError(pt, 'temp') ? (
                                  'خطای دما'
                                ) : (
                                  <Num value={pt?.metrics?.temp ?? null} unit="°C" digits={1} />
                                )}
                              </span>
                              <span className="db-slot__sec">
                                رطوبت: <Num value={pt?.metrics?.humidity ?? null} unit="%" digits={0} />
                              </span>
                              {hasMetric(slot, 'pressure') && pt?.metrics?.pressure != null ? (
                                <span className="db-slot__sec">
                                  <Num value={pt.metrics.pressure} unit="hPa" digits={0} />
                                </span>
                              ) : null}
                            </>
                          )}
                        </div>
                        {sparkVals.length > 1 ? <Sparkline values={sparkVals} /> : null}
                      </div>

                      <div className="db-slot__foot">
                        <span className="ps-hint">
                          {pt?.jalali_ts ? (
                            <>
                              به‌روزرسانی <Ltr>{formatJalaliClock(pt.jalali_ts)}</Ltr>
                            </>
                          ) : isSlotPending(slot.provisioning_status) ? (
                            'بدون سنسور متصل'
                          ) : (
                            '—'
                          )}
                        </span>
                        <Link to={`/slots/${slot.id}`} className="db-slot__link">
                          جزئیات
                          <Icon name="chevronLeft" size="sm" />
                        </Link>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          ))
        )}
      </div>
    </div>
  );

  if (session) {
    return (
      <div className="pf-support-layout">
        {dashboardNode}
        <SupportSessionPanel
          session={session}
          staffName={user?.username ?? 'نگار رستمی'}
          staffRole={user?.staff_role ?? 'support'}
        />
      </div>
    );
  }

  return dashboardNode;
}
