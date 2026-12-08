import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import type {
  AlertItem,
  SensorGroup,
  SensorSlot,
  SlotsTelemetrySummaryResponse,
  SlotThreshold,
  TelemetryPoint,
  ThresholdProfile,
} from '../api/types';
import { usePermissions } from '../auth/permissions';
import { GroupModal, ReplaceUnitModal, SlotModal } from '../components/groups/GroupModals';
import { Button } from '../components/ui/Button';
import { DataTable, type Column } from '../components/ui/DataTable';
import { Icon } from '../components/ui/Icon';
import { Ltr, Num, Pill, Skeleton, type PillTone } from '../components/ui/primitives';
import { SlotEdgeRail, StatusRail, type RailSegment, type RailTone } from '../components/ui/StatusRail';
import { useToast } from '../components/ui/Toast';
import { api } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { faNum } from '../lib/format';
import { useLive } from '../lib/LiveContext';
import {
  hasMetric,
  hasSensorError,
  idKey,
  isAlertActive,
  isSlotFault,
  isSlotOffline,
  isSlotOnline,
  isSlotPending,
  isSlotSuspended,
  isVelocityAlert,
  sameId,
} from '../lib/slotStatus';

function slotStatusMeta(
  slot: SensorSlot,
  alert?: AlertItem,
): { label: string; tone: PillTone; rail: RailTone; hwSub: string } {
  if (isSlotSuspended(slot.provisioning_status)) {
    return { label: 'تعلیق‌شده', tone: 'neutral', rail: 'muted', hwSub: 'تعلیق‌شده' };
  }
  if (isSlotPending(slot.provisioning_status)) {
    return { label: 'در انتظار نصب', tone: 'line', rail: 'dashed', hwSub: 'در انتظار نصب' };
  }
  if (isSlotOffline(slot.provisioning_status)) {
    return { label: 'قطع ارتباط', tone: 'ink', rail: 'ink', hwSub: 'متصل · قطع ارتباط' };
  }
  if (isSlotFault(slot.provisioning_status)) {
    return { label: 'خطای سنسور', tone: 'warn', rail: 'warn', hwSub: 'متصل · خطای سنسور' };
  }
  if (isVelocityAlert(alert?.alert_type)) {
    return { label: 'جهش سریع', tone: 'alert', rail: 'fill', hwSub: 'متصل و فعال' };
  }
  if (alert) {
    return { label: 'هشدار فعال', tone: 'warn', rail: 'warn', hwSub: 'متصل و فعال' };
  }
  return { label: 'عادی', tone: 'accent', rail: 'accent', hwSub: 'متصل و فعال' };
}

function buildGroupSegments(slots: SensorSlot[], alerts: AlertItem[]): RailSegment[] {
  const alertSlotIds = new Set(alerts.map((a) => idKey(a.slot_id)));
  let ok = 0;
  let warn = 0;
  let los = 0;
  let pending = 0;
  slots.forEach((s) => {
    if (isSlotOffline(s.provisioning_status)) los++;
    else if (isSlotPending(s.provisioning_status)) pending++;
    else if (isSlotFault(s.provisioning_status) || alertSlotIds.has(idKey(s.id))) warn++;
    else ok++;
  });
  return [
    { tone: 'fill', count: ok },
    { tone: 'warn', count: warn },
    { tone: 'ink', count: los },
    { tone: 'dashed', count: pending },
  ];
}

function resolveSlotProfile(
  slot: SensorSlot,
  profiles: ThresholdProfile[],
  thresholds: SlotThreshold[],
): { name: string; summary: string } {
  const slotThresholds = thresholds.filter((t) => sameId(t.slot_id, slot.id) && t.is_enabled);
  const tempRule = slotThresholds.find((t) => t.metric_code === 'temp') ?? slotThresholds[0];
  const matchedProfile = tempRule?.profile_id
    ? profiles.find((p) => sameId(p.id, tempRule.profile_id))
    : undefined;
  const summary =
    tempRule && (tempRule.min_value !== null || tempRule.max_value !== null)
      ? `${tempRule.min_value ?? '—'} تا ${tempRule.max_value ?? '—'}${tempRule.metric_code === 'temp' ? ' °C' : ''}`
      : matchedProfile?.summary ?? 'تنظیم‌نشده';
  return {
    name: matchedProfile?.name ?? (tempRule ? 'سفارشی' : 'بدون آستانه'),
    summary,
  };
}

export function GroupsPage() {
  const perms = usePermissions();
  const { refreshCounts } = useLive();
  const { push } = useToast();

  const [loading, setLoading] = useState(true);
  const [groups, setGroups] = useState<SensorGroup[]>([]);
  const [slots, setSlots] = useState<SensorSlot[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [profiles, setProfiles] = useState<ThresholdProfile[]>([]);
  const [thresholds, setThresholds] = useState<SlotThreshold[]>([]);
  const [latestMap, setLatestMap] = useState<Record<string, TelemetryPoint>>({});

  const [selectedGroupId, setSelectedGroupId] = useState<string>('');
  const [query, setQuery] = useState('');

  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [editingGroup, setEditingGroup] = useState<SensorGroup | null>(null);
  const [slotModalOpen, setSlotModalOpen] = useState(false);
  const [editingSlot, setEditingSlot] = useState<SensorSlot | null>(null);
  const [replaceModalOpen, setReplaceModalOpen] = useState(false);
  const [replaceSlotId, setReplaceSlotId] = useState('');

  const loadAll = useCallback(async (signal?: AbortSignal) => {
    const [gRes, sRes, aRes, pRes, tRes, sumRes] = await Promise.allSettled([
      api<SensorGroup[]>('/groups/', { signal }),
      api<SensorSlot[]>('/slots/', { signal }),
      api<AlertItem[]>('/alerts/?status=active', { signal }),
      api<ThresholdProfile[]>('/threshold-profiles/', { signal }),
      api<SlotThreshold[]>('/thresholds/', { signal }),
      api<SlotsTelemetrySummaryResponse>('/slots/telemetry/summary/?limit=0', { signal }),
    ]);
    if (signal?.aborted) return;

    const nextGroups = gRes.status === 'fulfilled' && Array.isArray(gRes.value) ? gRes.value : [];
    const nextSlots = sRes.status === 'fulfilled' && Array.isArray(sRes.value) ? sRes.value : [];
    if (aRes.status === 'fulfilled' && Array.isArray(aRes.value)) setAlerts(aRes.value);
    if (pRes.status === 'fulfilled' && Array.isArray(pRes.value)) setProfiles(pRes.value);
    if (tRes.status === 'fulfilled' && Array.isArray(tRes.value)) setThresholds(tRes.value);
    setGroups(nextGroups);
    setSlots(nextSlots);
    setSelectedGroupId((prev) => prev || idKey(nextGroups[0]?.id) || '__ungrouped__');

    const map: Record<string, TelemetryPoint> = {};
    if (sumRes.status === 'fulfilled' && sumRes.value?.items) {
      Object.entries(sumRes.value.items).forEach(([id, entry]) => {
        if (entry?.latest) map[id] = entry.latest;
      });
    }
    setLatestMap(map);
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    setLoading(true);
    void loadAll(ac.signal).finally(() => {
      if (!ac.signal.aborted) setLoading(false);
    });
    return () => ac.abort();
  }, [loadAll]);

  const alertBySlot = useMemo(() => {
    const map = new Map<string, AlertItem>();
    alerts.forEach((a) => {
      const k = idKey(a.slot_id);
      if (isAlertActive(a.status) && k && !map.has(k)) map.set(k, a);
    });
    return map;
  }, [alerts]);

  const q = query.trim().toLowerCase();

  const filteredGroups = useMemo(() => {
    if (!q) return groups;
    return groups.filter((g) => {
      if (g.name.toLowerCase().includes(q)) return true;
      return slots.some(
        (s) => sameId(s.group_id, g.id) && (s.name.toLowerCase().includes(q) || s.code.toLowerCase().includes(q)),
      );
    });
  }, [groups, slots, q]);

  const ungroupedSlots = useMemo(() => slots.filter((s) => s.group_id === null), [slots]);

  const activeGroup = groups.find((g) => sameId(g.id, selectedGroupId)) ?? null;
  const stageSlots = useMemo(() => {
    const base =
      selectedGroupId === '__ungrouped__'
        ? slots.filter((s) => s.group_id === null)
        : slots.filter((s) => sameId(s.group_id, selectedGroupId));
    if (!q) return base;
    if (activeGroup?.name.toLowerCase().includes(q)) return base;
    return base.filter((s) => s.name.toLowerCase().includes(q) || s.code.toLowerCase().includes(q));
  }, [slots, selectedGroupId, q, activeGroup]);

  const stageStats = useMemo(() => {
    const total = stageSlots.length;
    const online = stageSlots.filter((s) => isSlotOnline(s.provisioning_status)).length;
    const activeAlerts = stageSlots.filter((s) => alertBySlot.has(idKey(s.id))).length;
    const pressureCount = stageSlots.filter((s) => hasMetric(s, 'pressure')).length;
    return { total, online, activeAlerts, pressureCount };
  }, [stageSlots, alertBySlot]);

  const handleToggleSuspend = async (slot: SensorSlot) => {
    if (!perms.canManageGroups) return;
    const suspending = !isSlotSuspended(slot.provisioning_status);
    try {
      const updated = await api<
        Partial<SensorSlot> & { slot_id?: number | string; provisioning_status?: string }
      >(`/slots/${slot.id}/${suspending ? 'suspend' : 'resume'}/`, {
        method: 'POST',
        body: {},
      });
      const targetId = updated.id ?? updated.slot_id ?? slot.id;
      const nextStatus =
        updated.provisioning_status ?? (suspending ? 'SUSPENDED' : 'PROVISIONED');
      setSlots((prev) =>
        prev.map((s) =>
          sameId(s.id, targetId)
            ? { ...s, ...updated, provisioning_status: nextStatus }
            : s,
        ),
      );
      await refreshCounts();
      push({
        title: suspending ? 'جایگاه تعلیق شد' : 'جایگاه مجدداً فعال شد',
        detail: updated.name ?? slot.name,
        tone: 'fill',
      });
    } catch (e) {
      push({ title: 'خطا در تغییر وضعیت جایگاه', detail: errorMessage(e), tone: 'warn' });
    }
  };

  const columns: Column<SensorSlot>[] = [
    {
      key: 'name',
      header: 'جایگاه',
      render: (slot) => {
        const meta = slotStatusMeta(slot, alertBySlot.get(idKey(slot.id)));
        return (
          <div className="gp-cell-stack">
            <Link to={`/slots/${slot.id}`} className="gp-slot-link">
              {slot.name}
            </Link>
            <div>
              <Pill tone={meta.tone}>{meta.label}</Pill>
            </div>
          </div>
        );
      },
    },
    {
      key: 'hardware',
      header: 'سخت‌افزار متصل',
      render: (slot) => {
        const meta = slotStatusMeta(slot, alertBySlot.get(idKey(slot.id)));
        return (
          <div className="gp-cell-stack">
            <strong style={{ color: 'var(--text-strong)' }}>
              <Ltr>{slot.code}</Ltr>
            </strong>
            <span className="ps-hint">{meta.hwSub}</span>
          </div>
        );
      },
    },
    {
      key: 'profile',
      header: 'پروفیل آستانه',
      render: (slot) => {
        const prof = resolveSlotProfile(slot, profiles, thresholds);
        return (
          <div className="gp-cell-stack">
            <span>{prof.name}</span>
            <span className="ps-hint">
              <Ltr>{prof.summary}</Ltr>
            </span>
          </div>
        );
      },
    },
    {
      key: 'sync',
      header: 'همگام‌سازی تنظیمات',
      render: (slot) => {
        const synced = isSlotOnline(slot.provisioning_status);
        return (
          <div className="row" style={{ gap: 8 }}>
            <span>{synced ? 'همگام' : 'در انتظار'}</span>
            <div className="sd-bar" style={{ width: 64 }}>
              <div
                className={['sd-bar__fill', !synced ? 'sd-bar__fill--warn' : ''].filter(Boolean).join(' ')}
                style={{ width: synced ? '100%' : '45%' }}
              />
            </div>
          </div>
        );
      },
    },
    {
      key: 'latest',
      header: 'آخرین خوانش',
      render: (slot) => {
        const pt = latestMap[idKey(slot.id)];
        return (
          <div className="gp-cell-stack">
            {isSlotPending(slot.provisioning_status) ? (
              <span className="ps-hint">منتظر نصب</span>
            ) : hasSensorError(pt, 'temp') ? (
              <strong style={{ color: 'var(--text-strong)' }}>خطای سنسور دما</strong>
            ) : (
              <strong style={{ color: 'var(--text-strong)' }}>
                <Num value={pt?.metrics?.temp ?? null} unit="°C" digits={1} />
              </strong>
            )}
            <span className="ps-hint">
              {isSlotOffline(slot.provisioning_status) ? (
                'قطع ارتباط'
              ) : pt?.metrics?.humidity != null ? (
                <>
                  رطوبت <Num value={pt.metrics.humidity} unit="%" digits={0} />
                  {pt.metrics.pressure != null ? (
                    <>
                      {' · '}
                      <Num value={pt.metrics.pressure} unit="hPa" digits={0} />
                    </>
                  ) : null}
                </>
              ) : (
                '—'
              )}
            </span>
          </div>
        );
      },
    },
    {
      key: 'actions',
      header: 'عملیات',
      align: 'end',
      render: (slot) => (
        <div className="gp-row-actions">
          <Button
            size="icon"
            variant="ghost"
            locked={!perms.canManageGroups}
            aria-label={`تعویض یا ویرایش ${slot.name}`}
            title={isSlotOffline(slot.provisioning_status) ? 'تعویض سخت‌افزار' : 'ویرایش جایگاه'}
            onClick={() => {
              if (isSlotOffline(slot.provisioning_status)) {
                setReplaceSlotId(idKey(slot.id));
                setReplaceModalOpen(true);
              } else {
                setEditingSlot(slot);
                setSlotModalOpen(true);
              }
            }}
          >
            <Icon name={isSlotOffline(slot.provisioning_status) ? 'swap' : 'sliders'} size="sm" />
          </Button>
          <Link to={`/slots/${slot.id}`}>
            <Button size="icon" variant="line" aria-label={`مشاهده پرونده ${slot.name}`}>
              <Icon name="chevronLeft" size="sm" />
            </Button>
          </Link>
        </div>
      ),
    },
  ];

  if (loading) {
    return (
      <div className="gp-wrap" aria-busy="true">
        <div className="gp-head">
          <Skeleton width={230} height={28} />
          <Skeleton width={130} height={38} radius={12} />
        </div>
        <div className="gp-layout">
          <Skeleton height={340} radius={18} />
          <Skeleton height={380} radius={18} />
        </div>
      </div>
    );
  }

  return (
    <div className="gp-wrap">
      <header className="gp-head">
        <div>
          <h1 className="gp-head__title">گروه‌ها و جایگاه‌های پایش</h1>
          <p className="gp-head__sub">
            {faNum(groups.length)} گروه فعال · {faNum(slots.length)} جایگاه منطقی با شناسه سازمان ثابت (<Ltr>org_id</Ltr>)
          </p>
        </div>
        <Button
          size="sm"
          locked={!perms.canManageGroups}
          title={perms.lockedBySupportSession ? 'جلسه پشتیبانی فقط‌خواندنی است' : undefined}
          onClick={() => {
            setEditingGroup(null);
            setGroupModalOpen(true);
          }}
        >
          <Icon name="plus" size="sm" />
          گروه جدید
        </Button>
      </header>

      <div className="gp-layout">
        {/* Sidebar: Groups Search & Selection Cards */}
        <aside className="gp-sidebar" aria-label="فهرست گروه‌های پایش">
          <div className="gp-sidebar__head">
            <h2>گروه‌ها</h2>
            <span className="ps-hint">
              {faNum(groups.length)} گروه · {faNum(slots.length)} جایگاه
            </span>
          </div>

          <label className="gp-search">
            <span className="visually-hidden">جستجوی گروه یا جایگاه</span>
            <Icon name="search" size="sm" />
            <input
              className="ps-input"
              placeholder="جستجوی گروه یا جایگاه"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>

          <div className="gp-glist" role="listbox" aria-label="انتخاب گروه">
            {filteredGroups.map((grp) => {
              const gId = idKey(grp.id);
              const gSlots = slots.filter((s) => sameId(s.group_id, grp.id));
              const gAlerts = gSlots.filter((s) => alertBySlot.has(idKey(s.id))).length;
              const selected = sameId(selectedGroupId, grp.id);
              return (
                <button
                  key={gId}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  className={['gp-gcard', selected ? 'is-active' : ''].filter(Boolean).join(' ')}
                  onClick={() => setSelectedGroupId(gId)}
                >
                  <div className="gp-gcard__top">
                    <div>
                      <div className="gp-gcard__name">{grp.name}</div>
                      <div className="gp-gcard__sub">{faNum(gSlots.length)} جایگاه</div>
                    </div>
                    <span className="gp-gcard__pill">
                      {gAlerts > 0 ? `${faNum(gAlerts)} هشدار` : 'پایدار'}
                    </span>
                  </div>
                  <StatusRail segments={buildGroupSegments(gSlots, alerts)} />
                </button>
              );
            })}

            {ungroupedSlots.length > 0 ? (
              <button
                type="button"
                role="option"
                aria-selected={selectedGroupId === '__ungrouped__'}
                className={['gp-gcard', selectedGroupId === '__ungrouped__' ? 'is-active' : ''].filter(Boolean).join(' ')}
                onClick={() => setSelectedGroupId('__ungrouped__')}
              >
                <div className="gp-gcard__top">
                  <div>
                    <div className="gp-gcard__name">بدون گروه</div>
                    <div className="gp-gcard__sub">{ungroupedSlots[0]?.name}</div>
                  </div>
                  <span className="gp-gcard__pill">{faNum(ungroupedSlots.length)}</span>
                </div>
              </button>
            ) : null}
          </div>
        </aside>

        {/* Main Stage: Selected Group KPIs + Slots DataTable */}
        <section className="gp-stage" aria-label="جایگاه‌های گروه منتخب">
          <div className="gp-stage__head">
            <div>
              <div className="gp-stage__crumb">گروه‌ها و جایگاه‌های پایش</div>
              <h2 className="gp-stage__title">
                {activeGroup ? activeGroup.name : 'جایگاه‌های بدون گروه'}
              </h2>
            </div>

            <div className="gp-stage__actions">
              {activeGroup ? (
                <Button
                  size="sm"
                  variant="line"
                  locked={!perms.canManageGroups}
                  onClick={() => {
                    setEditingGroup(activeGroup);
                    setGroupModalOpen(true);
                  }}
                >
                  ویرایش گروه
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="ghost"
                locked={!perms.canManageGroups}
                onClick={() => {
                  setEditingSlot(null);
                  setSlotModalOpen(true);
                }}
              >
                <Icon name="plus" size="sm" />
                جایگاه جدید
              </Button>
              <Link to="/install-requests">
                <Button size="sm" locked={!perms.canRequestInstall}>
                  <Icon name="wrench" size="sm" />
                  ثبت درخواست نصب
                </Button>
              </Link>
            </div>
          </div>

          <div className="gp-kpis">
            <div className="gp-kpi">
              <span className="gp-kpi__val">{faNum(stageStats.total)}</span>
              <span className="gp-kpi__lbl">جایگاه منطقی</span>
            </div>
            <div className="gp-kpi">
              <span className="gp-kpi__val">{faNum(stageStats.online)}</span>
              <span className="gp-kpi__lbl">آنلاین</span>
            </div>
            <div className="gp-kpi">
              <span className="gp-kpi__val">{faNum(stageStats.activeAlerts)}</span>
              <span className="gp-kpi__lbl">رخداد فعال</span>
            </div>
            <div className="gp-kpi">
              <span className="gp-kpi__val">{faNum(stageStats.pressureCount)}</span>
              <span className="gp-kpi__lbl">سنسور فشار</span>
            </div>
          </div>

          <DataTable
            columns={columns}
            rows={stageSlots}
            rowKey={(s) => s.id}
            caption="فهرست جایگاه‌های سنسورپک"
            empty={
              <div className="ps-notice ps-notice--info">
                هیچ جایگاهی با عبارت جست‌وجوشده در این گروه یافت نشد.
              </div>
            }
            renderMobileCard={(slot) => {
              const sKey = idKey(slot.id);
              const meta = slotStatusMeta(slot, alertBySlot.get(sKey));
              const prof = resolveSlotProfile(slot, profiles, thresholds);
              const pt = latestMap[sKey];
              return (
                <article className="gp-mcard">
                  <SlotEdgeRail tone={meta.rail} />
                  <div className="gp-mcard__head">
                    <Link to={`/slots/${slot.id}`} className="gp-slot-link">
                      {slot.name}
                    </Link>
                    <Pill tone={meta.tone}>{meta.label}</Pill>
                  </div>

                  <div className="gp-mcard__grid">
                    <div className="gp-mcard__box">
                      <span className="gp-mcard__k">سخت‌افزار</span>
                      <span className="gp-mcard__v">
                        <Ltr>{slot.code}</Ltr>
                      </span>
                    </div>
                    <div className="gp-mcard__box">
                      <span className="gp-mcard__k">همگام‌سازی</span>
                      <span className="gp-mcard__v">تنظیمات همگام</span>
                    </div>
                    <div className="gp-mcard__box">
                      <span className="gp-mcard__k">پروفیل</span>
                      <span className="gp-mcard__v">{prof?.name ?? 'استاندارد'}</span>
                    </div>
                    <div className="gp-mcard__box">
                      <span className="gp-mcard__k">آخرین خوانش</span>
                      <span className="gp-mcard__v">
                        {hasSensorError(pt, 'temp') ? (
                          'خطای دما'
                        ) : (
                          <Num value={pt?.metrics?.temp ?? null} unit="°C" digits={1} />
                        )}
                      </span>
                    </div>
                  </div>

                  <div className="gp-mcard__foot">
                    <div className="row" style={{ gap: 6 }}>
                      <Button
                        size="sm"
                        variant="ghost"
                        locked={!perms.canManageGroups}
                        onClick={() => void handleToggleSuspend(slot)}
                      >
                        {isSlotSuspended(slot.provisioning_status) ? 'فعال‌سازی' : 'تعلیق'}
                      </Button>
                      <Button
                        size="sm"
                        variant="line"
                        locked={!perms.canManageGroups}
                        onClick={() => {
                          setReplaceSlotId(sKey);
                          setReplaceModalOpen(true);
                        }}
                      >
                        تعویض قطعه
                      </Button>
                    </div>
                    <Link to={`/slots/${slot.id}`}>
                      <Button size="sm">
                        پرونده
                        <Icon name="chevronLeft" size="sm" />
                      </Button>
                    </Link>
                  </div>
                </article>
              );
            }}
          />
        </section>
      </div>

      {/* Bottom Row: Threshold Profiles & Replace Unit Flow */}
      <section className="gp-bottom" aria-label="پروفیل‌های آستانه و فرآیند تعویض سخت‌افزار">
        <article className="gp-panel">
          <div className="gp-panel__head">
            <h2>پروفیل‌های آستانه</h2>
            <Link to="/alerts">
              <Button size="sm" variant="line">مدیریت و اعمال</Button>
            </Link>
          </div>
          <div className="gp-profiles">
            {profiles.map((prof) => {
              const stageSlotIds = new Set(stageSlots.map((s) => idKey(s.id)));
              const usedInStage = thresholds.some(
                (t) => t.is_enabled && stageSlotIds.has(idKey(t.slot_id)) && sameId(t.profile_id, prof.id),
              );
              return (
                <div
                  key={prof.id}
                  className={['gp-prof-card', usedInStage ? 'gp-prof-card--active' : ''].filter(Boolean).join(' ')}
                >
                  <div style={{ fontWeight: 700, fontSize: '13px', color: 'var(--text-strong)' }}>{prof.name}</div>
                  <div style={{ fontWeight: 800, fontSize: '15px', color: 'var(--text-strong)' }}>
                    <Ltr>{prof.summary ?? ''}</Ltr>
                  </div>
                  <div className="ps-hint">{prof.description ?? ''}</div>
                </div>
              );
            })}
          </div>
        </article>

        <article className="gp-panel">
          <div className="gp-panel__head">
            <h2>تعویض سخت‌افزار</h2>
            <Button
              size="sm"
              variant="line"
              locked={!perms.canManageGroups}
              onClick={() => {
                setReplaceSlotId(idKey(stageSlots[0]?.id ?? slots[0]?.id));
                setReplaceModalOpen(true);
              }}
            >
              <Icon name="swap" size="sm" />
              شروع تعویض
            </Button>
          </div>

          <div className="gp-swap-flow">
            <div className="gp-swap-box">
              <strong style={{ color: 'var(--text-strong)' }}><Ltr>SP-250814</Ltr></strong>
              <span className="ps-hint">۱۴۰۴/۱۱/۰۲ تا ۱۴۰۵/۰۷/۱۸</span>
              <Pill tone="neutral">بازنشسته</Pill>
            </div>
            <Icon name="back" />
            <div className="gp-swap-box gp-swap-box--new">
              <strong style={{ color: 'var(--text-strong)' }}><Ltr>SP-260042</Ltr></strong>
              <span className="ps-hint">از ۱۴۰۵/۰۷/۱۸ · موتورخانه شماره ۴</span>
              <Pill tone="alert">متصل</Pill>
            </div>
          </div>

          <div className="row" style={{ gap: 6 }}>
            <Pill tone="line">اسکن شناسه و کد اتصال</Pill>
            <Pill tone="line">ارسال خودکار تنظیمات</Pill>
            <Pill tone="accent">تأیید و فعال‌سازی</Pill>
          </div>
        </article>
      </section>

      <GroupModal
        open={groupModalOpen}
        onClose={() => setGroupModalOpen(false)}
        editing={editingGroup}
        onSaved={(saved, isEdit) => {
          setGroups((prev) => (isEdit ? prev.map((g) => (sameId(g.id, saved.id) ? saved : g)) : [...prev, saved]));
          if (!isEdit) setSelectedGroupId(idKey(saved.id));
        }}
      />

      <SlotModal
        open={slotModalOpen}
        onClose={() => setSlotModalOpen(false)}
        editing={editingSlot}
        groups={groups}
        defaultGroupId={selectedGroupId === '__ungrouped__' ? null : selectedGroupId}
        onSaved={(saved, isEdit) => {
          setSlots((prev) => (isEdit ? prev.map((s) => (sameId(s.id, saved.id) ? saved : s)) : [...prev, saved]));
          void refreshCounts();
        }}
      />

      <ReplaceUnitModal
        open={replaceModalOpen}
        onClose={() => setReplaceModalOpen(false)}
        slots={slots}
        initialSlotId={replaceSlotId}
        onReplaced={(id, newUnit) => {
          setSlots((prev) =>
            prev.map((s) =>
              sameId(s.id, id)
                ? { ...s, hardware_id: newUnit, active_unit_id: newUnit, code: newUnit, provisioning_status: 'INSTALLED_ACTIVE' }
                : s,
            ),
          );
        }}
      />
    </div>
  );
}
