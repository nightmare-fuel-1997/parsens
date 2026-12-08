import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import type {
  AlertItem,
  AlertSubscription,
  MaintenanceMute,
  SensorGroup,
  SensorSlot,
  ThresholdProfile,
} from '../api/types';
import { usePermissions } from '../auth/permissions';
import {
  ApplyProfileModal,
  MuteCreateModal,
  SubscriptionsModal,
} from '../components/alerts/AlertModals';
import { StackedBars } from '../components/charts/StackedBars';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';
import { Ltr, Num, Pill, Skeleton, type PillTone } from '../components/ui/primitives';
import { SlotEdgeRail, type RailTone } from '../components/ui/StatusRail';
import { useToast } from '../components/ui/Toast';
import { api, apiDownload } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { faNum } from '../lib/format';
import { useLive } from '../lib/LiveContext';
import {
  formatMuteEnd,
  idKey,
  isAlertActive,
  isCriticalOrEmergency,
  isOfflineAlert,
  isVelocityAlert,
  sameId,
} from '../lib/slotStatus';

const TEHRAN_DAY_KEY = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Tehran',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

const JALALI_SHORT_FMT = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
  timeZone: 'Asia/Tehran',
  month: 'short',
  day: 'numeric',
});

type StatusTab = 'ALL' | 'ACTIVE' | 'ACKNOWLEDGED' | 'RESOLVED';
type SevFilter = 'ALL' | 'CRITICAL' | 'WARNING';

function alertTypeBadge(alert: AlertItem): { label: string; tone: PillTone; rail: RailTone } {
  if (alert.status === 'RESOLVED') {
    return { label: 'رفع‌شده', tone: 'neutral', rail: 'muted' };
  }
  if (alert.status === 'ACKNOWLEDGED') {
    return { label: 'تأییدشده', tone: 'warn', rail: 'accent' };
  }
  if (isOfflineAlert(alert.alert_type)) {
    return { label: 'قطع ارتباط دستگاه', tone: 'ink', rail: 'ink' };
  }
  if (isVelocityAlert(alert.alert_type)) {
    return { label: 'جهش سریع', tone: 'alert', rail: 'fill' };
  }
  if (alert.alert_type === 'LIVE_LOCKOUT') {
    return { label: 'نوسان پیوسته (بلاک Live)', tone: 'warn', rail: 'warn' };
  }
  if (alert.alert_type === 'SENSOR_FAULT' || alert.severity === 'WARNING') {
    return { label: 'خطای سنسور', tone: 'warn', rail: 'warn' };
  }
  if (alert.escalated_tier3_at) {
    return { label: 'هشدار سطح ۳', tone: 'alert', rail: 'fill' };
  }
  if (alert.escalated_tier2_at) {
    return { label: 'هشدار سطح ۲', tone: 'alert', rail: 'fill' };
  }
  return { label: 'هشدار سطح ۱', tone: 'alert', rail: 'fill' };
}

export function AlertsPage() {
  const perms = usePermissions();
  const { refreshCounts, subscribeAlerts } = useLive();
  const { push } = useToast();

  const [loading, setLoading] = useState(true);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [slots, setSlots] = useState<SensorSlot[]>([]);
  const [groups, setGroups] = useState<SensorGroup[]>([]);
  const [mutes, setMutes] = useState<MaintenanceMute[]>([]);
  const [profiles, setProfiles] = useState<ThresholdProfile[]>([]);
  const [subscriptions, setSubscriptions] = useState<AlertSubscription[]>([]);

  const [statusTab, setStatusTab] = useState<StatusTab>('ALL');
  const [sevFilter, setSevFilter] = useState<SevFilter>('ALL');
  const [busyAlertId, setBusyAlertId] = useState<string | null>(null);
  const [exportBusy, setExportBusy] = useState(false);

  const [muteModalOpen, setMuteModalOpen] = useState(false);
  const [profileModalOpen, setProfileModalOpen] = useState(false);
  const [subsModalOpen, setSubsModalOpen] = useState(false);

  const loadAll = useCallback(async (signal?: AbortSignal) => {
    const [aRes, sRes, gRes, mRes, pRes, subRes] = await Promise.allSettled([
      api<AlertItem[]>('/alerts/', { signal }),
      api<SensorSlot[]>('/slots/', { signal }),
      api<SensorGroup[]>('/groups/', { signal }),
      api<MaintenanceMute[]>('/mutes/', { signal }),
      api<ThresholdProfile[]>('/threshold-profiles/', { signal }),
      api<AlertSubscription[]>('/alert-subscriptions/', { signal }),
    ]);
    if (signal?.aborted) return;

    if (aRes.status === 'fulfilled' && Array.isArray(aRes.value)) setAlerts(aRes.value);
    if (sRes.status === 'fulfilled' && Array.isArray(sRes.value)) setSlots(sRes.value);
    if (gRes.status === 'fulfilled' && Array.isArray(gRes.value)) setGroups(gRes.value);
    if (mRes.status === 'fulfilled' && Array.isArray(mRes.value)) setMutes(mRes.value);
    if (pRes.status === 'fulfilled' && Array.isArray(pRes.value)) setProfiles(pRes.value);
    if (subRes.status === 'fulfilled' && Array.isArray(subRes.value)) setSubscriptions(subRes.value);
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    setLoading(true);
    void loadAll(ac.signal).finally(() => {
      if (!ac.signal.aborted) setLoading(false);
    });
    return () => ac.abort();
  }, [loadAll]);

  useEffect(() => {
    return subscribeAlerts(() => {
      api<AlertItem[]>('/alerts/')
        .then((list) => Array.isArray(list) && setAlerts(list))
        .catch(() => {});
    });
  }, [subscribeAlerts]);

  const slotMap = useMemo(() => {
    const map = new Map<string, SensorSlot>();
    slots.forEach((s) => map.set(idKey(s.id), s));
    return map;
  }, [slots]);

  const counts = useMemo(() => {
    const active = alerts.filter((a) => isAlertActive(a.status));
    const acked = alerts.filter((a) => a.status === 'ACKNOWLEDGED');
    const resolved = alerts.filter((a) => a.status === 'RESOLVED');
    const tier3 = active.filter((a) => Boolean(a.escalated_tier3_at)).length;
    const tier2 = active.filter((a) => !a.escalated_tier3_at && Boolean(a.escalated_tier2_at)).length;
    const tier1 = active.length - tier2 - tier3;
    return {
      all: alerts.length,
      active: active.length,
      acknowledged: acked.length,
      resolved: resolved.length,
      tier1,
      tier2,
      tier3,
    };
  }, [alerts]);

  const filteredAlerts = useMemo(() => {
    return alerts.filter((a) => {
      if (statusTab !== 'ALL') {
        if (statusTab === 'ACTIVE' ? !isAlertActive(a.status) : a.status !== statusTab) return false;
      }
      if (sevFilter === 'CRITICAL' && !isCriticalOrEmergency(a.severity)) return false;
      if (sevFilter === 'WARNING' && a.severity !== 'WARNING') return false;
      return true;
    });
  }, [alerts, statusTab, sevFilter]);

  const groupedSections = useMemo(() => {
    const byGroup = new Map<string, { id: string; title: string; items: AlertItem[] }>();
    filteredAlerts.forEach((al) => {
      const slot = slotMap.get(idKey(al.slot_id));
      const gid = idKey(al.group_id ?? slot?.group_id) || '__ungrouped__';
      const gname =
        al.group_name ??
        slot?.group_name ??
        groups.find((g) => sameId(g.id, gid))?.name ??
        'سایر جایگاه‌ها';
      const bucket = byGroup.get(gid) ?? { id: gid, title: gname, items: [] };
      bucket.items.push(al);
      byGroup.set(gid, bucket);
    });
    return Array.from(byGroup.values());
  }, [filteredAlerts, slotMap, groups]);

  const handleAck = async (alert: AlertItem) => {
    if (!perms.canAckAlert) return;
    setBusyAlertId(alert.alert_id);
    try {
      const updated = await api<AlertItem>(`/alerts/${alert.alert_id}/acknowledge/`, { method: 'POST', body: {} });
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      await refreshCounts();
      push({ title: 'هشدار تأیید شد', detail: `${alert.slot_name} به لیست پیگیری منتقل شد.`, tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در تأیید هشدار', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setBusyAlertId(null);
    }
  };

  const handleResolve = async (alert: AlertItem) => {
    if (!perms.canAckAlert) return;
    setBusyAlertId(alert.alert_id);
    try {
      const updated = await api<AlertItem>(`/alerts/${alert.alert_id}/resolve/`, {
        method: 'POST',
        body: { reason: 'بستن دستی رخداد از مرکز هشدارها' },
      });
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      await refreshCounts();
      push({ title: 'رخداد بسته شد', detail: `${alert.slot_name} با موفقیت مختومه شد.`, tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در بستن رخداد', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setBusyAlertId(null);
    }
  };

  const handleDeleteMute = async (id: string) => {
    if (!perms.canManageThresholds) return;
    try {
      await api(`/mutes/${id}/`, { method: 'DELETE' });
      setMutes((prev) => prev.filter((m) => m.id !== id));
      push({ title: 'پنجره سکوت لغو شد', tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در لغو سکوت', detail: errorMessage(e), tone: 'warn' });
    }
  };

  const handleExport = async () => {
    setExportBusy(true);
    try {
      await apiDownload('/alerts/export/?export_format=csv', 'parsense-alerts.csv');
      push({ title: 'فایل خروجی هشدارها آماده شد', tone: 'fill' });
    } catch (e) {
      push({ title: 'خطا در دریافت خروجی', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setExportBusy(false);
    }
  };

  const alert7d = useMemo(() => {
    const days: { key: string; label: string; tier1: number; tier23: number; rocLos: number }[] = [];
    const byKey = new Map<string, { key: string; label: string; tier1: number; tier23: number; rocLos: number }>();
    const now = Date.now();
    for (let offset = 6; offset >= 0; offset -= 1) {
      const dt = new Date(now - offset * 86_400_000);
      const key = TEHRAN_DAY_KEY.format(dt);
      const bucket = { key, label: JALALI_SHORT_FMT.format(dt), tier1: 0, tier23: 0, rocLos: 0 };
      days.push(bucket);
      byKey.set(key, bucket);
    }
    alerts.forEach((a) => {
      const dt = new Date(a.triggered_at);
      if (Number.isNaN(dt.getTime())) return;
      const bucket = byKey.get(TEHRAN_DAY_KEY.format(dt));
      if (!bucket) return;
      if (a.alert_type === 'VELOCITY_SPIKE' || a.alert_type === 'ROC_SPIKE' || a.alert_type === 'DEVICE_OFFLINE' || a.alert_type === 'LIVE_LOCKOUT') {
        bucket.rocLos += 1;
      } else if (a.escalated_tier2_at || a.escalated_tier3_at || a.status === 'ACTIVE_TIER_2' || a.status === 'ACTIVE_TIER_3') {
        bucket.tier23 += 1;
      } else {
        bucket.tier1 += 1;
      }
    });
    const total = days.reduce((sum, d) => sum + d.tier1 + d.tier23 + d.rocLos, 0);
    const rangeLabel = days.length >= 2 ? `${days[0].label} تا ${days[days.length - 1].label}` : '';
    return { days, total, rangeLabel };
  }, [alerts]);

  if (loading) {
    return (
      <div className="al-wrap" aria-busy="true">
        <div className="al-head">
          <div className="stack">
            <Skeleton width={260} height={26} />
            <Skeleton width={190} height={14} />
          </div>
          <div className="al-head__actions">
            <Skeleton width={130} height={38} radius={12} />
            <Skeleton width={145} height={38} radius={12} />
          </div>
        </div>
        <Skeleton height={54} radius={18} />
        <Skeleton height={160} radius={18} />
        <Skeleton height={180} radius={18} />
        <div className="al-bottom">
          <Skeleton height={210} radius={18} />
          <Skeleton height={210} radius={18} />
          <Skeleton height={210} radius={18} />
        </div>
      </div>
    );
  }

  return (
    <div className="al-wrap">
      <header className="al-head">
        <div>
          <h1 className="al-head__title">مرکز هشدارها، پنجره‌های سکوت و آستانه‌ها</h1>
          <p className="al-head__sub">
            ارتقای پلکانی و ارسال پیامک فعال · {faNum(counts.active)} هشدار باز و {faNum(mutes.length)} سکوت نگهداری
          </p>
        </div>
        <div className="al-head__actions">
          <Button variant="line" size="sm" onClick={() => setSubsModalOpen(true)}>
            <Icon name="bell" size="sm" />
            اشتراک اعلان‌ها ({faNum(subscriptions.length)})
          </Button>
          <Button size="sm" loading={exportBusy} onClick={handleExport}>
            <Icon name="download" size="sm" />
            خروجی CSV شمسی
          </Button>
        </div>
      </header>

      {/* Desktop Escalation Summary Ribbon */}
      <section className="al-ribbon" aria-label="خلاصه سطوح ارتقای هشدار">
        <span className="al-ribbon__seg">
          <span>دقیقه <Ltr>0m</Ltr> (سطح ۱):</span>
          <strong>{faNum(counts.tier1)} فعال</strong>
        </span>
        <span className="al-ribbon__sep" aria-hidden="true" />
        <span className="al-ribbon__seg">
          <span>دقیقه <Ltr>15m</Ltr> (سطح ۲):</span>
          <Pill tone="alert">{faNum(counts.tier2)} فعال · پیگیری فوری</Pill>
        </span>
        <span className="al-ribbon__sep" aria-hidden="true" />
        <span className="al-ribbon__seg">
          <span>دقیقه <Ltr>30m</Ltr> (سطح ۳):</span>
          <strong>{faNum(counts.tier3)}</strong>
        </span>
        <span className="al-ribbon__sep" aria-hidden="true" />
        <span className="al-ribbon__seg">
          <span>توقف تایمر:</span>
          <span>توقف خودکار پیام‌رسانی</span>
        </span>
        <span className="al-ribbon__sep" aria-hidden="true" />
        <span className="al-ribbon__seg">کانال‌ها: درون‌برنامه‌ای + پیامک (<Ltr>SMS</Ltr>)</span>
      </section>

      {/* Mobile Tier Summary Card */}
      <section className="al-mtiers" aria-label="خلاصه سطوح هشدار موبایل">
        <div className="al-mtiers__grid">
          <div className="al-mtile">
            <span className="al-mtile__lbl">دقیقه <Ltr>0m</Ltr></span>
            <span className="al-mtile__val">{faNum(counts.tier1)}</span>
            <span className="al-mtile__sub">سطح ۱ فعال</span>
          </div>
          <div className="al-mtile al-mtile--hot">
            <span className="al-mtile__lbl">دقیقه <Ltr>15m</Ltr></span>
            <span className="al-mtile__val">{faNum(counts.tier2)}</span>
            <span className="al-mtile__sub">سطح ۲ فعال</span>
          </div>
          <div className="al-mtile">
            <span className="al-mtile__lbl">دقیقه <Ltr>30m</Ltr></span>
            <span className="al-mtile__val">{faNum(counts.tier3)}</span>
            <span className="al-mtile__sub">سطح ۳</span>
          </div>
        </div>
        <div className="al-mtiers__bar">
          <div className="al-mtiers__meta">
            <span>توقف تایمر با تأیید اپراتور</span>
            <span>توقف خودکار پیام‌رسانی</span>
          </div>
          <div className="sd-bar">
            <div className="sd-bar__fill" style={{ width: '68%' }} />
          </div>
        </div>
      </section>

      {/* Filters Toolbar */}
      <div className="al-toolbar">
        <div className="al-tabs" role="tablist" aria-label="فیلتر وضعیت هشدارها">
          {(
            [
              ['ALL', 'همه', counts.all],
              ['ACTIVE', 'فعال', counts.active],
              ['ACKNOWLEDGED', 'تأییدشده', counts.acknowledged],
              ['RESOLVED', 'بسته‌شده', counts.resolved],
            ] as [StatusTab, string, number][]
          ).map(([key, label, cnt]) => {
            const active = statusTab === key;
            return (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={active}
                className={['al-tab', active ? 'is-active' : ''].filter(Boolean).join(' ')}
                onClick={() => setStatusTab(key)}
              >
                {label}
                <span className="al-tab__cnt">{faNum(cnt)}</span>
              </button>
            );
          })}
        </div>

        <div className="al-sev" role="group" aria-label="فیلتر شدت">
          {(
            [
              ['ALL', 'همه سطوح'],
              ['CRITICAL', 'بحرانی'],
              ['WARNING', 'هشدار'],
            ] as [SevFilter, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={sevFilter === key}
              className={['al-sev-btn', sevFilter === key ? 'is-active' : ''].filter(Boolean).join(' ')}
              onClick={() => setSevFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Group-Organized Alerts Feed */}
      <div className="al-groups">
        {groupedSections.length === 0 ? (
          <div className="ps-notice ps-notice--info">
            در این فیلتر هشداری وجود ندارد.
          </div>
        ) : (
          groupedSections.map((group) => (
            <section key={group.id} className="al-group" aria-label={group.title}>
              <div className="al-group__head">
                <h2 className="al-group__title">{group.title}</h2>
                <Pill tone={group.items.some((i) => isAlertActive(i.status)) ? 'warn' : 'neutral'}>
                  {faNum(group.items.length)} رخداد
                </Pill>
              </div>

              <div className="al-rows">
                {group.items.map((alert) => {
                  const slot = slotMap.get(idKey(alert.slot_id));
                  const badge = alertTypeBadge(alert);
                  const isBusy = busyAlertId === alert.alert_id;
                  const unit =
                    alert.metric_code === 'humidity' ? '%' : alert.metric_code === 'pressure' ? 'hPa' : '°C';

                  return (
                    <article key={alert.alert_id} className="al-row">
                      <SlotEdgeRail tone={badge.rail} />

                      <div className="al-row__slot">
                        <Link to={`/slots/${alert.slot_id}`} className="al-row__slotlink">
                          {alert.slot_name}
                        </Link>
                        <span className="al-row__code">
                          <Ltr>{alert.slot_code ?? slot?.code ?? alert.slot_id}</Ltr>
                        </span>
                      </div>

                      <div>
                        <Pill tone={badge.tone}>
                          {badge.label}
                        </Pill>
                      </div>

                      <div className="al-row__detail">
                        {alert.trigger_value !== null ? (
                          <span className="al-row__val">
                            <Num value={alert.trigger_value} unit={unit} digits={1} />
                          </span>
                        ) : null}
                        {alert.threshold_value !== null ? (
                          <span>
                            {' · آستانه: '}
                            <Num value={alert.threshold_value} unit={unit} digits={1} />
                          </span>
                        ) : null}
                        <div>{alert.message}</div>
                      </div>

                      <div className="al-row__meta">
                        <span>
                          ثبت: <Ltr>{alert.jalali_triggered_at}</Ltr>
                        </span>
                        <span>
                          {alert.escalated_tier3_at
                            ? 'ارتقا یافته به سطح ۳'
                            : alert.escalated_tier2_at
                              ? 'ارتقا یافته به سطح ۲'
                              : alert.status === 'ACKNOWLEDGED'
                                ? `تأیید: ${alert.acknowledged_by ?? 'اپراتور'}`
                                : alert.status === 'RESOLVED'
                                  ? 'مختومه شده'
                                  : 'سطح ۱ · در انتظار پیگیری'}
                        </span>
                      </div>

                      <div className="al-row__actions">
                        {isAlertActive(alert.status) ? (
                          <Button
                            size="sm"
                            loading={isBusy}
                            locked={!perms.canAckAlert}
                            title={perms.lockedBySupportSession ? 'جلسه پشتیبانی در حالت فقط‌خواندنی است' : undefined}
                            onClick={() => void handleAck(alert)}
                          >
                            <Icon name="check" size="sm" />
                            تأیید
                          </Button>
                        ) : null}
                        {alert.status === 'ACKNOWLEDGED' ? (
                          <Button
                            size="sm"
                            variant="line"
                            loading={isBusy}
                            locked={!perms.canAckAlert}
                            onClick={() => void handleResolve(alert)}
                          >
                            بستن رخداد
                          </Button>
                        ) : null}
                        {alert.status === 'RESOLVED' ? <Pill tone="accent">بسته شد</Pill> : null}
                      </div>

                      {alert.ack_note ? (
                        <div className="al-ack-note">
                          توضیح اپراتور: «{alert.ack_note}»
                        </div>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            </section>
          ))
        )}
      </div>

      {/* Bottom 3 Panels: Mutes+TestGuard, ThresholdProfiles, 7-day Distribution */}
      <section className="al-bottom" aria-label="تنظیمات سکوت، پروفیل‌ها و آمار ۷ روزه">
        {/* Panel 1: Maintenance Mutes + Test Guard */}
        <article className="al-panel">
          <div>
            <div className="al-panel__head">
              <h2>سکوت تعمیرات و گارد تست</h2>
              <Button
                size="sm"
                variant="line"
                locked={!perms.canManageThresholds}
                onClick={() => setMuteModalOpen(true)}
              >
                <Icon name="plus" size="sm" />
                ثبت سکوت
              </Button>
            </div>

            <div className="al-list" style={{ marginTop: 10 }}>
              {mutes.map((m) => {
                const targetSlot = slots.find((s) => sameId(s.id, m.slot_id));
                const targetGrp = groups.find((g) => sameId(g.id, m.group_id));
                return (
                  <div key={m.id} className="al-item">
                    <div>
                      <div className="al-item__title">
                        {targetSlot?.name ?? targetGrp?.name ?? 'محدوده سازمانی'}
                      </div>
                      <div className="al-item__sub">{m.reason}</div>
                    </div>
                    <div className="row" style={{ gap: 6 }}>
                      <Pill tone="line">تا <Ltr>{formatMuteEnd(m)}</Ltr></Pill>
                      <Button
                        size="sm"
                        variant="ghost"
                        locked={!perms.canManageThresholds}
                        onClick={() => void handleDeleteMute(m.id)}
                      >
                        لغو
                      </Button>
                    </div>
                  </div>
                );
              })}

              <div className="al-item">
                <div>
                  <div className="al-item__title">جلوگیری از هشدار کاذب</div>
                  <div className="al-item__sub">گارد هوشمند تست شعله و نوسان کاذب</div>
                </div>
                <Pill tone="alert">گارد ۵۵ ث</Pill>
              </div>
            </div>
          </div>
          <p className="ps-hint" style={{ margin: 0 }}>
            سکوت موقت مانع ارسال پیامک تعمیرات می‌شود اما ثبت داده تله‌متری ادامه دارد.
          </p>
        </article>

        {/* Panel 2: Threshold Profiles */}
        <article className="al-panel">
          <div>
            <div className="al-panel__head">
              <h2>پروفیل‌های آستانه</h2>
              <Button
                size="sm"
                variant="line"
                locked={!perms.canManageThresholds}
                onClick={() => setProfileModalOpen(true)}
              >
                اعمال به جایگاه
              </Button>
            </div>
            <div className="al-list" style={{ marginTop: 10 }}>
              {profiles.map((prof) => (
                <div key={prof.id} className="al-item">
                  <div>
                    <div className="al-item__title">{prof.name}</div>
                    {prof.description ? <div className="al-item__sub">{prof.description}</div> : null}
                  </div>
                  <Pill tone="neutral">
                    <Ltr>{prof.summary ?? 'قالب استاندارد'}</Ltr>
                  </Pill>
                </div>
              ))}
            </div>
          </div>
          <p className="ps-hint" style={{ margin: 0 }}>
            اعمال سریع آستانه‌های استاندارد زنجیره سرد روی یک یا چند جایگاه.
          </p>
        </article>

        {/* Panel 3: 7-Day Event Distribution */}
        <article className="al-panel">
          <div>
            <div className="al-panel__head">
              <h2>توزیع ۷ روزه ({faNum(alert7d.total)} رخداد)</h2>
              <span className="ps-hint">{alert7d.rangeLabel}</span>
            </div>
            <div style={{ marginTop: 10 }}>
              <StackedBars days={alert7d.days} ariaLabel="توزیع ۷ روزه رخدادهای هشدار بر اساس سطح" />
            </div>
          </div>
        </article>
      </section>

      <MuteCreateModal
        open={muteModalOpen}
        onClose={() => setMuteModalOpen(false)}
        slots={slots}
        groups={groups}
        onCreated={(m) => setMutes((prev) => [m, ...prev])}
      />

      <ApplyProfileModal
        open={profileModalOpen}
        onClose={() => setProfileModalOpen(false)}
        profiles={profiles}
        slots={slots}
      />

      <SubscriptionsModal
        open={subsModalOpen}
        onClose={() => setSubsModalOpen(false)}
        subscriptions={subscriptions}
        groups={groups}
        canEdit={perms.canAckAlert}
        onChanged={setSubscriptions}
      />
    </div>
  );
}
