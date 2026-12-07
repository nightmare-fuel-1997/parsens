import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import type {
  AuditActorCategory,
  AuditLogItem,
  InstallationRequest,
  SensorGroup,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { usePermissions } from '../auth/permissions';
import { NewInstallRequestModal } from '../components/install/NewInstallRequestModal';
import { Button } from '../components/ui/Button';
import { Icon, type IconName } from '../components/ui/Icon';
import { Modal } from '../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../components/ui/primitives';
import { SlotEdgeRail, type RailTone } from '../components/ui/StatusRail';
import { Stepper, type StepItem } from '../components/ui/Stepper';
import { useToast } from '../components/ui/Toast';
import { api } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { useLive } from '../lib/LiveContext';

function statusMeta(req: InstallationRequest): { label: string; tone: PillTone; rail: RailTone } {
  switch (req.status) {
    case 'SCHEDULED':
      return {
        label: req.session_active ? 'جلسه نصاب فعال' : 'زمان‌بندی شده',
        tone: 'alert',
        rail: 'fill',
      };
    case 'APPROVED':
      return { label: 'تأیید شده', tone: 'accent', rail: 'accent' };
    case 'PENDING_REVIEW':
      return { label: 'در انتظار بررسی', tone: 'warn', rail: 'warn' };
    case 'COMPLETED':
      return { label: 'نصب و فعال', tone: 'neutral', rail: 'accent' };
    case 'CANCELLED':
      return { label: 'لغو شده', tone: 'line', rail: 'muted' };
    case 'REJECTED':
      return { label: 'رد شده', tone: 'ink', rail: 'ink' };
    default:
      return { label: String(req.status), tone: 'neutral', rail: 'muted' };
  }
}

function stepIndexFor(req: InstallationRequest): number {
  switch (req.status) {
    case 'PENDING_REVIEW':
      return 1;
    case 'APPROVED':
      return 2;
    case 'SCHEDULED':
      return req.session_active ? 3 : 2;
    case 'COMPLETED':
      return 6;
    default:
      return 0;
  }
}

function auditVisual(item: AuditLogItem): {
  category: AuditActorCategory;
  badge: string;
  pillTone: PillTone;
  icon: IconName;
} {
  const cat: AuditActorCategory =
    item.actor_category ??
    (item.action.includes('SESSION') ? 'staff' : item.actor_id == null ? 'system' : 'member');
  if (cat === 'staff') {
    return {
      category: 'staff',
      badge: 'کارکنان',
      pillTone: 'warn',
      icon: item.action.includes('SUPPORT') ? 'shield' : 'wrench',
    };
  }
  if (cat === 'system') {
    return {
      category: 'system',
      badge: 'سیستم',
      pillTone: 'neutral',
      icon: 'pulse',
    };
  }
  return {
    category: 'member',
    badge: 'عضو',
    pillTone: 'line',
    icon: item.action.includes('ALERT') ? 'check' : item.action.includes('MUTE') ? 'bell' : 'sliders',
  };
}

function formatCountdown(sec: number): string {
  const clamped = Math.max(0, sec);
  const m = Math.floor(clamped / 60);
  const s = clamped % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function InstallRequestsPage() {
  const { user } = useAuth();
  const perms = usePermissions();
  const { push } = useToast();
  const { refreshCounts } = useLive();

  const [requests, setRequests] = useState<InstallationRequest[]>([]);
  const [groups, setGroups] = useState<SensorGroup[]>([]);
  const [audits, setAudits] = useState<AuditLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [remainingSec, setRemainingSec] = useState<number>(0);
  const [auditCat, setAuditCat] = useState<'ALL' | AuditActorCategory>('ALL');

  const [newOpen, setNewOpen] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<InstallationRequest | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [detailAudit, setDetailAudit] = useState<AuditLogItem | null>(null);

  const lockHint = perms.lockedBySupportSession
    ? 'در حالت مشاهده پشتیبانی امکان ثبت یا لغو درخواست نصب وجود ندارد'
    : 'برای ثبت یا لغو درخواست نصب دسترسی اپراتور یا مالک لازم است';

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [reqs, grps, audList] = await Promise.all([
        api<InstallationRequest[]>('/provisioning/requests/'),
        api<SensorGroup[]>('/groups/'),
        api<AuditLogItem[]>('/audit-logs/').catch(() => [] as AuditLogItem[]),
      ]);
      setRequests(reqs);
      setGroups(grps);
      setAudits(audList);
      setSelectedId((prev) => {
        if (prev && reqs.some((r) => r.id === prev)) return prev;
        const active = reqs.find((r) => ['SCHEDULED', 'APPROVED', 'PENDING_REVIEW'].includes(r.status));
        return active?.id ?? reqs[0]?.id ?? null;
      });
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll, user?.org_id]);

  const selectedReq = useMemo(
    () => requests.find((r) => r.id === selectedId) ?? requests[0] ?? null,
    [requests, selectedId],
  );

  useEffect(() => {
    if (selectedReq?.session_active && selectedReq.session_remaining_sec != null) {
      setRemainingSec(selectedReq.session_remaining_sec);
    } else {
      setRemainingSec(0);
    }
  }, [selectedReq?.id, selectedReq?.session_active, selectedReq?.session_remaining_sec]);

  useEffect(() => {
    if (!selectedReq?.session_active || remainingSec <= 0) return;
    const id = window.setInterval(() => {
      setRemainingSec((s) => (s > 0 ? s - 1 : 0));
    }, 1000);
    return () => window.clearInterval(id);
  }, [selectedReq?.session_active, remainingSec]);

  const activeCount = useMemo(
    () => requests.filter((r) => ['PENDING_REVIEW', 'APPROVED', 'SCHEDULED'].includes(r.status)).length,
    [requests],
  );

  const filteredAudits = useMemo(() => {
    return audits
      .filter((a) => auditCat === 'ALL' || auditVisual(a).category === auditCat)
      .slice(0, 5);
  }, [audits, auditCat]);

  const stepperSteps: StepItem[] = useMemo(() => {
    const req = selectedReq;
    const unitCode = req?.scanned_unit_code ?? 'SP-260177';
    return [
      { id: 's1', title: 'ثبت درخواست', subtitle: req?.requested_by_label ?? req?.created_jalali ?? 'مالک' },
      { id: 's2', title: 'تأیید پشتیبانی', subtitle: 'بررسی و تخصیص' },
      { id: 's3', title: 'تخصیص نصاب', subtitle: req?.installer_name ?? 'در صف تخصیص' },
      {
        id: 's4',
        title: 'جلسه نصاب',
        subtitle: req?.session_active ? 'در حال انجام' : req?.status === 'COMPLETED' ? `اتصال ${unitCode}` : 'در انتظار',
      },
      { id: 's5', title: 'ارسال تنظیمات', subtitle: 'همگام‌سازی خودکار' },
      { id: 's6', title: 'فعال‌سازی', subtitle: 'نصب و فعال' },
    ];
  }, [selectedReq]);

  const canCancelSelected = Boolean(
    selectedReq && ['PENDING_REVIEW', 'APPROVED', 'SCHEDULED'].includes(selectedReq.status),
  );

  const confirmCancel = async () => {
    if (!cancelTarget || !perms.canRequestInstall) return;
    setCancelling(true);
    try {
      await api(`/provisioning/requests/${cancelTarget.id}/cancel/`, { method: 'POST' });
      push({
        title: 'درخواست نصب لغو شد',
        detail: cancelTarget.code ?? cancelTarget.id,
        tone: 'default',
      });
      setCancelTarget(null);
      await loadAll();
      await refreshCounts();
    } catch (err) {
      push({ title: 'خطا در لغو درخواست', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="ia-wrap">
      {/* Mobile Quick Tabs (<768px) */}
      <nav className="ia-subtabs" aria-label="بخش‌های نصب و ثبت وقایع">
        <Link to="/install-requests" className="ia-subtab ia-subtab--active">
          درخواست‌های نصب {activeCount > 0 ? <Num value={activeCount} digits={0} /> : null}
        </Link>
        <Link to="/audit" className="ia-subtab">
          ثبت وقایع
        </Link>
      </nav>

      {loadError ? (
        <Card>
          <div className="stack">
            <div className="ps-notice ps-notice--warn">{loadError}</div>
            <div>
              <Button variant="line" onClick={() => void loadAll()}>
                تلاش مجدد
              </Button>
            </div>
          </div>
        </Card>
      ) : null}

      {/* Hero Card: Active Request Pipeline + installer_session */}
      <Card className="ia-hero">
        {loading ? (
          <div className="stack">
            <Skeleton height={34} width="60%" />
            <Skeleton height={74} />
            <Skeleton height={160} />
          </div>
        ) : !selectedReq ? (
          <div className="ia-hero__top">
            <div>
              <div className="ia-eyebrow">درخواست نصب سخت‌افزار</div>
              <h1 className="ia-hero__title">هنوز درخواست نصبی ثبت نشده است</h1>
              <p className="ps-hint" style={{ marginTop: 4 }}>
                برای افزودن جایگاه جدید و هماهنگی اعزام نصاب، اولین درخواست نصب سازمان را ثبت کنید.
              </p>
            </div>
            <Button
              variant="primary"
              locked={!perms.canRequestInstall}
              title={!perms.canRequestInstall ? lockHint : undefined}
              onClick={() => setNewOpen(true)}
            >
              <Icon name="plus" size="sm" />
              درخواست نصب جدید
            </Button>
          </div>
        ) : (
          <>
            <div className="ia-hero__top">
              <div>
                <div className="ia-eyebrow">
                  {['PENDING_REVIEW', 'APPROVED', 'SCHEDULED'].includes(selectedReq.status)
                    ? 'درخواست نصب فعال'
                    : 'پرونده درخواست نصب'}
                </div>
                <div className="ia-hero__title-row">
                  <h1 className="ia-hero__title">
                    {selectedReq.title ?? selectedReq.notes ?? `درخواست ${selectedReq.code ?? selectedReq.id}`}
                  </h1>
                  <Pill tone="line">
                    <Ltr>{selectedReq.code ?? `IR-${selectedReq.id}`}</Ltr>
                  </Pill>
                </div>
              </div>

              <div className="ia-hero__actions">
                {canCancelSelected ? (
                  <Button
                    variant="line"
                    locked={!perms.canRequestInstall}
                    title={!perms.canRequestInstall ? lockHint : undefined}
                    onClick={() => setCancelTarget(selectedReq)}
                  >
                    لغو درخواست
                  </Button>
                ) : null}
                <Button
                  variant="primary"
                  locked={!perms.canRequestInstall}
                  title={!perms.canRequestInstall ? lockHint : undefined}
                  onClick={() => setNewOpen(true)}
                >
                  <Icon name="plus" size="sm" />
                  درخواست نصب جدید
                </Button>
              </div>
            </div>

            <Stepper
              steps={stepperSteps}
              current={stepIndexFor(selectedReq)}
              orientation="responsive"
              className="ia-stepper"
            />

            <div className="ia-hero__split">
              <div className="ia-kv-list">
                <div className="ia-kv">
                  <span className="ia-kv__k">جایگاه مقصد</span>
                  <span className="ia-kv__v">
                    {selectedReq.target_slot_name ?? `${selectedReq.requested_slot_count} جایگاه`}
                  </span>
                </div>
                <div className="ia-kv">
                  <span className="ia-kv__k">نصاب</span>
                  <span className="ia-kv__v">
                    <span>{selectedReq.installer_name ?? 'در صف تخصیص پشتیبانی'}</span>
                    {selectedReq.installer_name ? ' · کارشناس نصب' : null}
                  </span>
                </div>
                <div className="ia-kv">
                  <span className="ia-kv__k">سخت‌افزار اسکن‌شده</span>
                  <span className="ia-kv__v">
                    {selectedReq.scanned_unit_code ? (
                      <>
                        <Ltr>{selectedReq.scanned_unit_code}</Ltr> ·{' '}
                        {selectedReq.claim_code_ok ? 'کد اتصال تأیید شد' : 'در انتظار تأیید'}
                      </>
                    ) : (
                      'در انتظار اسکن در محل'
                    )}
                  </span>
                </div>
                <div className="ia-kv">
                  <span className="ia-kv__k">پروفایل آستانه</span>
                  <span className="ia-kv__v">
                    <span>{selectedReq.threshold_profile_name ?? 'پیش‌فرض'}</span>
                    {selectedReq.threshold_profile_temp != null ? (
                      <>
                        {' · '}
                        <Num value={selectedReq.threshold_profile_temp} unit="°C" />
                      </>
                    ) : null}
                  </span>
                </div>
              </div>

              {selectedReq.session_active ? (
                <div className="ia-session-box">
                  <div className="ia-session-top">
                    <span className="ia-session-badge">جلسه نصب فعال</span>
                    <span className="ia-session-scope">محدود به همین سازمان و همین کار</span>
                  </div>

                  <div className="ia-session-mid">
                    <span style={{ fontSize: 12.5, fontWeight: 600 }}>زمان باقیمانده جلسه</span>
                    <div className="ia-countdown">
                      <Ltr>{formatCountdown(remainingSec)}</Ltr>
                    </div>
                  </div>

                  <div className="stack" style={{ gap: 6 }}>
                    <div className="ia-progress" aria-hidden="true">
                      <div
                        className="ia-progress__bar"
                        style={{
                          width: `${Math.min(
                            100,
                            Math.max(
                              6,
                              Math.round((remainingSec / (selectedReq.session_duration_sec ?? 900)) * 100),
                            ),
                          )}%`,
                        }}
                      />
                    </div>
                    <div className="ia-session-foot">
                      شروع {selectedReq.session_start_clock ?? '۲۲:۵۸'} · پایان خودکار{' '}
                      {selectedReq.session_end_clock ?? '۲۳:۱۳'} (۱۵ دقیقه)
                    </div>
                  </div>
                </div>
              ) : (
                <div className="ia-status-box">
                  <div className="ia-session-top">
                    <Pill tone={statusMeta(selectedReq).tone}>{statusMeta(selectedReq).label}</Pill>
                    <span className="ps-hint">ثبت {selectedReq.created_jalali ?? 'اخیر'}</span>
                  </div>
                  <div className="stack" style={{ gap: 6 }}>
                    <strong>وضعیت فعلی پرونده</strong>
                    <p className="ps-hint" style={{ margin: 0 }}>
                      {selectedReq.notes ?? 'درخواست در حال پیگیری در چرخه‌ی تأمین و راه‌اندازی است.'}
                    </p>
                    {selectedReq.hardware_swap_label ? (
                      <div>
                        <Pill tone="line">
                          <Ltr>{selectedReq.hardware_swap_label}</Ltr>
                        </Pill>
                      </div>
                    ) : null}
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </Card>

      {/* Bottom 2-Column Split: Request History + Audit Trail Preview */}
      <div className="ia-bottom">
        <Card>
          <div className="ia-card-head">
            <h2 className="ia-card-head__title">سابقه درخواست‌ها</h2>
            <span className="ps-hint">
              <Num value={requests.length} digits={0} /> مورد اخیر
            </span>
          </div>

          {loading ? (
            <div className="stack">
              <Skeleton height={58} />
              <Skeleton height={58} />
            </div>
          ) : requests.length === 0 ? (
            <p className="ps-hint">موردی برای نمایش وجود ندارد.</p>
          ) : (
            <div className="ia-req-list">
              {requests.map((req) => {
                const meta = statusMeta(req);
                const selected = selectedReq?.id === req.id;
                return (
                  <button
                    key={req.id}
                    type="button"
                    className={['ia-req-item', selected ? 'ia-req-item--selected' : ''].filter(Boolean).join(' ')}
                    onClick={() => setSelectedId(req.id)}
                  >
                    <div className="ia-req-item__lead">
                      <SlotEdgeRail tone={meta.rail} />
                      <div className="ia-req-item__info">
                        <span className="ia-req-item__title">
                          <Ltr>{req.code ?? `IR-${req.id}`}</Ltr> · {req.title ?? `${req.requested_slot_count} جایگاه`}
                        </span>
                        <span className="ia-req-item__sub">
                          {req.hardware_swap_label ? <Ltr>{req.hardware_swap_label}</Ltr> : req.group_name ?? 'سازمان'}{' '}
                          · {req.created_jalali ?? 'اخیر'}
                        </span>
                      </div>
                    </div>
                    <Pill tone={meta.tone}>{meta.label}</Pill>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        <Card>
          <div className="ia-card-head">
            <div>
              <h2 className="ia-card-head__title">ثبت وقایع</h2>
              <span className="ps-hint">رویدادهای ثبت‌شده</span>
            </div>
            <Link to="/audit" className="ia-link-more">
              مشاهده کامل
            </Link>
          </div>

          {perms.isViewer ? (
            <p className="ps-hint">مشاهده ثبت وقایع کامل نیازمند نقش مالک یا اپراتور است.</p>
          ) : (
            <>
              <div className="ia-chips" style={{ marginBottom: 10 }}>
                {(
                  [
                    { key: 'ALL', label: 'همه' },
                    { key: 'staff', label: 'کارکنان پلتفرم' },
                    { key: 'member', label: 'اعضا' },
                    { key: 'system', label: 'سیستم' },
                  ] as const
                ).map((c) => (
                  <button
                    key={c.key}
                    type="button"
                    className={['ia-chip', auditCat === c.key ? 'ia-chip--active' : ''].filter(Boolean).join(' ')}
                    aria-pressed={auditCat === c.key}
                    onClick={() => setAuditCat(c.key)}
                  >
                    {c.label}
                  </button>
                ))}
              </div>

              {loading ? (
                <div className="stack">
                  <Skeleton height={48} />
                  <Skeleton height={48} />
                  <Skeleton height={48} />
                </div>
              ) : filteredAudits.length === 0 ? (
                <p className="ps-hint">رخدادی در این دسته ثبت نشده است.</p>
              ) : (
                <div className="ia-audit-list">
                  {filteredAudits.map((item) => {
                    const vis = auditVisual(item);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        className="ia-audit-row"
                        onClick={() => setDetailAudit(item)}
                      >
                        <div className="ia-audit-row__lead">
                          <span className={`ia-audit-icon ia-audit-icon--${vis.category}`} aria-hidden="true">
                            <Icon name={vis.icon} size="sm" />
                          </span>
                          <div className="ia-audit-row__body">
                            <span className="ia-audit-row__title">{item.action_title_fa ?? item.action}</span>
                            <span className="ia-audit-row__sub">
                              {item.summary_fa ?? item.actor_username ?? 'سیستم'}
                            </span>
                          </div>
                        </div>

                        <div className="ia-audit-row__meta">
                          <Pill tone={vis.pillTone}>{vis.badge}</Pill>
                          <span className="ps-hint">{item.jalali_timestamp}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </Card>
      </div>

      {/* New Request Modal */}
      <NewInstallRequestModal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        groups={groups}
        onCreated={(created) => {
          void loadAll().then(() => setSelectedId(created.id));
          void refreshCounts();
        }}
      />

      {/* Cancel Request Modal */}
      <Modal
        open={Boolean(cancelTarget)}
        onClose={() => setCancelTarget(null)}
        title="لغو درخواست نصب"
        size="sm"
      >
        <div className="stack">
          <p>
            آیا از لغو درخواست <strong>{cancelTarget?.code ?? cancelTarget?.id}</strong> مطمئن هستید؟
          </p>
          <p className="ps-hint">این عملیات در ثبت وقایع سازمان ذخیره می‌شود.</p>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setCancelTarget(null)}>
              بازگشت
            </Button>
            <Button variant="primary" loading={cancelling} onClick={() => void confirmCancel()}>
              تأیید و لغو درخواست
            </Button>
          </div>
        </div>
      </Modal>

      {/* Quick Audit Event Detail Modal */}
      <Modal
        open={Boolean(detailAudit)}
        onClose={() => setDetailAudit(null)}
        title={detailAudit?.action_title_fa ?? detailAudit?.action ?? 'جزئیات رخداد'}
        size="sm"
      >
        {detailAudit ? (
          <div className="stack">
            <div className="ia-kv">
              <span className="ia-kv__k">شناسه عملیات</span>
              <span className="ia-kv__v">
                <Ltr>{detailAudit.action}</Ltr>
              </span>
            </div>
            <div className="ia-kv">
              <span className="ia-kv__k">زمان شمسی</span>
              <span className="ia-kv__v">{detailAudit.jalali_timestamp}</span>
            </div>
            {detailAudit.ip_address ? (
              <div className="ia-kv">
                <span className="ia-kv__k">آدرس IP</span>
                <span className="ia-kv__v">
                  <Ltr>{detailAudit.ip_address}</Ltr>
                </span>
              </div>
            ) : null}
            {detailAudit.details ? (
              <pre className="ia-json-box" dir="ltr">
                {JSON.stringify(detailAudit.details, null, 2)}
              </pre>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
