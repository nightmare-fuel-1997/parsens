import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import type { InstallationJobItem, InstallationRequest } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { usePermissions } from '../../auth/permissions';
import { Button } from '../../components/ui/Button';
import { DataTable, type Column } from '../../components/ui/DataTable';
import { Icon } from '../../components/ui/Icon';
import { Modal } from '../../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../../components/ui/primitives';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { useToast } from '../../components/ui/Toast';
import { api, tokens } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { useLive } from '../../lib/LiveContext';
import { isPendingInstallStatus } from '../../lib/slotStatus';

type TabMode = 'requests' | 'jobs';

function reqPill(status: string): { label: string; tone: PillTone } {
  switch (status) {
    case 'PENDING':
    case 'PENDING_REVIEW':
      return { label: 'در انتظار بررسی', tone: 'warn' };
    case 'APPROVED':
      return { label: 'تأیید شده', tone: 'accent' };
    case 'SCHEDULED':
      return { label: 'زمان‌بندی شده', tone: 'alert' };
    case 'COMPLETED':
      return { label: 'نصب و فعال', tone: 'neutral' };
    case 'REJECTED':
      return { label: 'رد شده', tone: 'ink' };
    case 'CANCELLED':
      return { label: 'لغو شده', tone: 'line' };
    default:
      return { label: status, tone: 'neutral' };
  }
}

export function StaffInstallationsPage() {
  const { user } = useAuth();
  const perms = usePermissions();
  const { refreshCounts } = useLive();
  const { push } = useToast();

  const [tab, setTab] = useState<TabMode>('requests');
  const [requests, setRequests] = useState<(InstallationRequest & { org_name?: string })[]>([]);
  const [jobs, setJobs] = useState<InstallationJobItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Review Modal
  const [reviewTarget, setReviewTarget] = useState<(InstallationRequest & { org_name?: string }) | null>(null);
  const [decision, setDecision] = useState<'approve' | 'reject'>('approve');
  const [reviewNote, setReviewNote] = useState('');
  const [reviewing, setReviewing] = useState(false);

  // Bind Hardware Modal (for Installer Jobs)
  const [bindJob, setBindJob] = useState<InstallationJobItem | null>(null);
  const [bindUnitId, setBindUnitId] = useState('SP-260150');
  const [bindClaimCode, setBindClaimCode] = useState('CLM-8812');
  const [bindSlotName, setBindSlotName] = useState('خروجی بارگیری درب ۲');
  const [bindNote, setBindNote] = useState('');
  const [binding, setBinding] = useState(false);
  const [activeJobSessionIds, setActiveJobSessionIds] = useState<Set<string>>(() => new Set());
  const openedInstallerTokenRef = useRef(false);

  const installerHint = 'اقدامات کارهای نصب فقط برای نصاب یا مدیر پلتفرم مجاز است';
  const reviewHint = 'بررسی درخواست نصب فقط برای پشتیبانی یا مدیر پلتفرم مجاز است';

  useEffect(() => {
    return () => {
      if (openedInstallerTokenRef.current) {
        tokens.setScopedAccess(null);
        openedInstallerTokenRef.current = false;
      }
    };
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [reqs, jobList] = await Promise.all([
        api<(InstallationRequest & { org_name?: string })[]>('/provisioning/requests/', { usePrimaryAuth: true }),
        api<InstallationJobItem[]>('/provisioning/jobs/', { usePrimaryAuth: true }),
      ]);
      setRequests(reqs);
      setJobs(jobList);
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const stats = useMemo(() => {
    const pendingReqs = requests.filter((r) => r.status === 'PENDING' || r.status === 'PENDING_REVIEW').length;
    const activeJobs = jobs.filter((j) => j.status !== 'COMPLETED').length;
    const completedJobs = jobs.filter((j) => j.status === 'COMPLETED').length;
    return { pendingReqs, activeJobs, completedJobs };
  }, [requests, jobs]);

  const handleReviewSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!reviewTarget || !perms.canReviewInstallRequests) return;
    setReviewing(true);
    try {
      await api(`/provisioning/requests/${reviewTarget.id}/review/`, {
        method: 'POST',
        body: {
          decision,
          installer_id: decision === 'approve' ? (user?.id ?? null) : null,
          notes: reviewNote.trim(),
          reason: reviewNote.trim(),
        },
      });
      push({
        title: decision === 'approve' ? 'درخواست تأیید و کار نصب ایجاد شد' : 'درخواست رد شد',
        detail: reviewTarget.code ?? String(reviewTarget.id),
        tone: decision === 'approve' ? 'fill' : 'default',
      });
      setReviewTarget(null);
      setReviewNote('');
      await loadAll();
      await refreshCounts();
    } catch (err) {
      push({ title: 'خطا در بررسی درخواست', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setReviewing(false);
    }
  };

  const handleOpenJobSession = async (job: InstallationJobItem) => {
    if (!perms.canManageInstallations) return;
    try {
      const res = await api<{ access_token?: string }>(`/provisioning/jobs/${job.id}/session/`, {
        method: 'POST',
      });
      if (res?.access_token) {
        tokens.setScopedAccess(res.access_token);
        openedInstallerTokenRef.current = true;
      }
      setActiveJobSessionIds((prev) => new Set(prev).add(String(job.id)));
      push({
        title: 'جلسه نصاب (۱۵ دقیقه) باز شد',
        detail: `${job.org_name ?? ''} · ${job.request_code ?? ''}`,
        tone: 'fill',
      });
      await loadAll();
    } catch (err) {
      push({ title: 'خطا در شروع جلسه نصاب', detail: errorMessage(err), tone: 'warn' });
    }
  };

  const handleBindSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!bindJob || !perms.canManageInstallations) return;
    setBinding(true);
    try {
      await api(`/provisioning/jobs/${bindJob.id}/bind/`, {
        method: 'POST',
        body: {
          unit_id: bindUnitId.trim(),
          claim_code: bindClaimCode.trim(),
          slot_name: bindSlotName.trim(),
          location_note: bindNote.trim(),
        },
      });
      push({
        title: 'سخت‌افزار به جایگاه متصل شد',
        detail: `${bindUnitId.trim()} → ${bindSlotName.trim()}`,
        tone: 'fill',
      });
      setBindJob(null);
      await loadAll();
    } catch (err) {
      push({ title: 'خطا در الحاق سخت‌افزار', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setBinding(false);
    }
  };

  const handleSubmitJob = async (job: InstallationJobItem) => {
    if (!perms.canManageInstallations) return;
    try {
      await api(`/provisioning/jobs/${job.id}/submit/`, {
        method: 'POST',
        body: { notes: 'تکمیل نصب و بررسی ارسال اولین تله‌متری' },
      });
      if (openedInstallerTokenRef.current) {
        tokens.setScopedAccess(null);
        openedInstallerTokenRef.current = false;
      }
      setActiveJobSessionIds((prev) => {
        const next = new Set(prev);
        next.delete(String(job.id));
        return next;
      });
      push({ title: 'کار نصب تکمیل شد', detail: job.request_code ?? String(job.id), tone: 'fill' });
      await loadAll();
      await refreshCounts();
    } catch (err) {
      push({ title: 'خطا در تکمیل کار نصب', detail: errorMessage(err), tone: 'warn' });
    }
  };

  const reqColumns: Column<InstallationRequest & { org_name?: string }>[] = [
    {
      key: 'code',
      header: 'کد و سازمان',
      render: (r) => (
        <div className="stack" style={{ gap: 2 }}>
          <strong style={{ color: 'var(--text-strong)' }}>
            <Ltr>{r.code ?? `IR-${r.id}`}</Ltr> · {r.org_name ?? 'سازمان پارسنس'}
          </strong>
          <span className="ps-hint">{r.notes ?? r.title ?? '—'}</span>
        </div>
      ),
    },
    {
      key: 'count',
      header: 'تعداد جایگاه',
      render: (r) => <Num value={r.requested_slot_count} digits={0} />,
    },
    {
      key: 'date',
      header: 'تاریخ ثبت',
      render: (r) => <span className="ps-hint">{r.created_jalali ?? '—'}</span>,
    },
    {
      key: 'status',
      header: 'وضعیت',
      render: (r) => {
        const p = reqPill(r.status);
        return <Pill tone={p.tone}>{p.label}</Pill>;
      },
    },
    {
      key: 'act',
      header: 'بررسی',
      render: (r) =>
        r.status === 'PENDING' || r.status === 'PENDING_REVIEW' ? (
          <Button
            variant="primary"
            size="sm"
            locked={!perms.canReviewInstallRequests}
            title={!perms.canReviewInstallRequests ? reviewHint : undefined}
            onClick={() => {
              setDecision('approve');
              setReviewTarget(r);
            }}
          >
            بررسی و تخصیص
          </Button>
        ) : (
          <span className="ps-hint">{r.installer_name ?? '—'}</span>
        ),
    },
  ];

  const jobColumns: Column<InstallationJobItem>[] = [
    {
      key: 'code',
      header: 'پرونده و سازمان',
      render: (j) => (
        <div className="stack" style={{ gap: 2 }}>
          <strong style={{ color: 'var(--text-strong)' }}>
            <Ltr>{j.request_code ?? `JOB-${j.id}`}</Ltr> · {j.org_name ?? 'سازمان'}
          </strong>
          <span className="ps-hint">{j.notes ?? '—'}</span>
        </div>
      ),
    },
    {
      key: 'installer',
      header: 'نصاب مسئول',
      render: (j) => <span>{j.installer_name ?? `#${j.assigned_installer_id}`}</span>,
    },
    {
      key: 'bound',
      header: 'جایگاه متصل',
      render: (j) => (
        <Num value={j.slots_bound_count} digits={0} />
      ),
    },
    {
      key: 'status',
      header: 'وضعیت',
      render: (j) => (
        <Pill tone={j.status === 'COMPLETED' ? 'neutral' : 'alert'}>
          {j.status === 'COMPLETED' ? 'تکمیل‌شده' : 'در حال انجام'}
        </Pill>
      ),
    },
    {
      key: 'actions',
      header: 'اقدامات نصاب',
      render: (j) =>
        j.status === 'COMPLETED' ? (
          <span className="ps-hint">{j.created_jalali}</span>
        ) : (
          <div className="row" style={{ gap: 6 }}>
            <Button
              variant="line"
              size="sm"
              locked={!perms.canManageInstallations}
              title={!perms.canManageInstallations ? installerHint : undefined}
              onClick={() => void handleOpenJobSession(j)}
            >
              {activeJobSessionIds.has(String(j.id)) ? 'جلسه فعال' : 'شروع جلسه'}
            </Button>
            <Button
              variant="primary"
              size="sm"
              locked={!perms.canManageInstallations}
              title={!perms.canManageInstallations ? installerHint : undefined}
              onClick={() => setBindJob(j)}
            >
              اتصال سخت‌افزار
            </Button>
            <Button
              variant="ghost"
              size="sm"
              locked={!perms.canManageInstallations}
              title={!perms.canManageInstallations ? installerHint : undefined}
              onClick={() => void handleSubmitJob(j)}
            >
              تکمیل
            </Button>
          </div>
        ),
    },
  ];

  return (
    <div className="pf-wrap">
      <Card>
        <div className="pf-head">
          <div>
            <h1 className="pf-head__title">درخواست‌ها و کارهای نصب</h1>
            <p className="pf-head__sub">
              بررسی صف درخواست‌ها، تخصیص نصاب مجاز و اتصال فیزیکی سنسورپک با کد اتصال
            </p>
          </div>
          <div style={{ minWidth: 260 }} data-tour="staff-install-tabs">
            <SegmentedControl
              label="نمای نصب"
              options={[
                { value: 'requests', label: 'درخواست‌های نصب' },
                { value: 'jobs', label: 'کارهای نصاب' },
              ]}
              value={tab}
              onChange={(v) => setTab(v as TabMode)}
            />
          </div>
        </div>
      </Card>

      <div className="pf-kpis">
        <div className="ps-kpi">
          <span className="ps-kpi__label">در انتظار تأیید</span>
          <span className="ps-kpi__val">
            <Num value={stats.pendingReqs} digits={0} />
          </span>
          <span className="ps-kpi__sub">نیازمند بررسی پشتیبانی</span>
        </div>
        <div className="ps-kpi">
          <span className="ps-kpi__label">کارهای در حال اجرا</span>
          <span className="ps-kpi__val">
            <Num value={stats.activeJobs} digits={0} />
          </span>
          <span className="ps-kpi__sub">جلسه نصب فعال</span>
        </div>
        <div className="ps-kpi">
          <span className="ps-kpi__label">نصب‌های تکمیل‌شده</span>
          <span className="ps-kpi__val">
            <Num value={stats.completedJobs} digits={0} />
          </span>
          <span className="ps-kpi__sub">متصل به جایگاه سازمان</span>
        </div>
        <div className="ps-kpi">
          <span className="ps-kpi__label">کل پرونده‌ها</span>
          <span className="ps-kpi__val">
            <Num value={requests.length} digits={0} />
          </span>
          <span className="ps-kpi__sub">ثبت‌شده در پلتفرم</span>
        </div>
      </div>

      {loadError ? (
        <Card>
          <div className="ps-notice ps-notice--warn">{loadError}</div>
        </Card>
      ) : null}

      <Card className="pf-card-grid" data-tour="staff-install-list">
        {loading ? (
          <div className="stack">
            <Skeleton height={50} />
            <Skeleton height={50} />
            <Skeleton height={50} />
          </div>
        ) : tab === 'requests' ? (
          <DataTable
            columns={reqColumns}
            rows={requests}
            rowKey={(r) => r.id}
            caption="درخواست‌های نصب سازمان‌ها"
            empty={<p className="ps-hint">درخواستی ثبت نشده است.</p>}
            renderMobileCard={(r) => {
              const p = reqPill(r.status);
              return (
                <div className="pf-mcard">
                  <div className="pf-mcard__top">
                    <span className="pf-mcard__title">
                      <Ltr>{r.code ?? `IR-${r.id}`}</Ltr> · {r.org_name ?? 'سازمان'}
                    </span>
                    <Pill tone={p.tone}>{p.label}</Pill>
                  </div>
                  <div className="pf-mcard__sub">{r.notes ?? r.title}</div>
                  <div className="pf-mcard__top">
                    <span className="ps-hint">
                      تعداد: <Num value={r.requested_slot_count} digits={0} /> جایگاه · {r.created_jalali}
                    </span>
                    {isPendingInstallStatus(r.status) ? (
                      <Button
                        variant="primary"
                        size="sm"
                        locked={!perms.canReviewInstallRequests}
                        onClick={() => {
                          setDecision('approve');
                          setReviewTarget(r);
                        }}
                      >
                        بررسی و تخصیص
                      </Button>
                    ) : null}
                  </div>
                </div>
              );
            }}
          />
        ) : (
          <DataTable
            columns={jobColumns}
            rows={jobs}
            rowKey={(j) => j.id}
            caption="کارهای نصاب پلتفرم"
            empty={<p className="ps-hint">کار نصبی ثبت نشده است.</p>}
            renderMobileCard={(j) => (
              <div className="pf-mcard">
                <div className="pf-mcard__top">
                  <span className="pf-mcard__title">
                    <Ltr>{j.request_code ?? `JOB-${j.id}`}</Ltr> · {j.org_name ?? 'سازمان'}
                  </span>
                  <Pill tone={j.status === 'COMPLETED' ? 'neutral' : 'alert'}>
                    {j.status === 'COMPLETED' ? 'تکمیل‌شده' : 'در حال انجام'}
                  </Pill>
                </div>
                <div className="pf-mcard__sub">
                  نصاب: {j.installer_name ?? `#${j.assigned_installer_id}`} · {j.notes ?? '—'}
                </div>
                {j.status !== 'COMPLETED' ? (
                  <div className="pf-cmd-row">
                    <Button
                      variant="line"
                      size="sm"
                      locked={!perms.canManageInstallations}
                      onClick={() => void handleOpenJobSession(j)}
                    >
                      شروع جلسه
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      locked={!perms.canManageInstallations}
                      onClick={() => setBindJob(j)}
                    >
                      اتصال سخت‌افزار
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      locked={!perms.canManageInstallations}
                      onClick={() => void handleSubmitJob(j)}
                    >
                      تکمیل
                    </Button>
                  </div>
                ) : null}
              </div>
            )}
          />
        )}
      </Card>

      {/* Review Modal */}
      <Modal
        open={Boolean(reviewTarget)}
        onClose={() => setReviewTarget(null)}
        title={`بررسی درخواست ${reviewTarget?.code ?? ''}`}
        subtitle={reviewTarget?.org_name}
        size="sm"
      >
        <form className="stack pf-field" onSubmit={handleReviewSubmit}>
          <SegmentedControl
            label="تصمیم بررسی"
            options={[
              { value: 'approve', label: 'تأیید و تخصیص نصاب' },
              { value: 'reject', label: 'رد درخواست' },
            ]}
            value={decision}
            onChange={(v) => setDecision(v as 'approve' | 'reject')}
          />
          <label className="ps-field">
            <span className="ps-field__label">
              {decision === 'approve' ? 'یادداشت برای نصاب' : 'دلیل رد درخواست'}
            </span>
            <input
              className="ps-input"
              value={reviewNote}
              onChange={(e) => setReviewNote(e.target.value)}
              placeholder={decision === 'approve' ? 'تخصیص به امیر حسینی' : 'توضیح عدم امکان نصب'}
            />
          </label>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setReviewTarget(null)}>
              انصراف
            </Button>
            <Button type="submit" loading={reviewing}>
              ثبت تصمیم
            </Button>
          </div>
        </form>
      </Modal>

      {/* Bind Hardware Modal */}
      <Modal
        open={Boolean(bindJob)}
        onClose={() => setBindJob(null)}
        title="اتصال سخت‌افزار به جایگاه سازمان"
        subtitle={bindJob ? `${bindJob.request_code ?? ''} · ${bindJob.org_name ?? ''}` : undefined}
        size="sm"
      >
        <form className="stack pf-field" onSubmit={handleBindSubmit}>
          <label className="ps-field">
            <span className="ps-field__label">شناسه دستگاه</span>
            <input
              className="ps-input"
              dir="ltr"
              value={bindUnitId}
              onChange={(e) => setBindUnitId(e.target.value)}
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">کد اتصال</span>
            <input
              className="ps-input"
              dir="ltr"
              value={bindClaimCode}
              onChange={(e) => setBindClaimCode(e.target.value)}
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">نام جایگاه پایش</span>
            <input
              className="ps-input"
              value={bindSlotName}
              onChange={(e) => setBindSlotName(e.target.value)}
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">موقعیت دقیق (اختیاری)</span>
            <input
              className="ps-input"
              value={bindNote}
              onChange={(e) => setBindNote(e.target.value)}
              placeholder="دیوار شرقی بالای اواپراتور"
            />
          </label>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setBindJob(null)}>
              انصراف
            </Button>
            <Button type="submit" loading={binding}>
              <Icon name="check" size="sm" />
              اتصال و انتشار تنظیمات
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
