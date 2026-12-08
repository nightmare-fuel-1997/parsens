import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router';
import type { InstallationRequest, PlatformOrgItem, SupportSessionRecord } from '../../api/types';
import { usePermissions } from '../../auth/permissions';
import { useSupportSession } from '../../auth/SupportSessionContext';
import { Button } from '../../components/ui/Button';
import { DataTable, type Column } from '../../components/ui/DataTable';
import { Icon } from '../../components/ui/Icon';
import { Modal } from '../../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton } from '../../components/ui/primitives';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import { useToast } from '../../components/ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { toLatinDigits } from '../../lib/format';
import { useLive } from '../../lib/LiveContext';

type StatusFilter = 'ALL' | 'ACTIVE' | 'INACTIVE';

export function StaffOrgsPage() {
  const perms = usePermissions();
  const { startSession } = useSupportSession();
  const { counts, refreshCounts } = useLive();
  const { push } = useToast();
  const navigate = useNavigate();

  const [orgs, setOrgs] = useState<PlatformOrgItem[]>([]);
  const [sessions, setSessions] = useState<SupportSessionRecord[]>([]);
  const [pendingReqs, setPendingReqs] = useState<InstallationRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('ALL');

  // Create Organization Form
  const [orgName, setOrgName] = useState('');
  const [nationalId, setNationalId] = useState('');
  const [contactMode, setContactMode] = useState<'phone' | 'email'>('phone');
  const [ownerContact, setOwnerContact] = useState('');
  const [ownerPassword, setOwnerPassword] = useState('');
  const [creating, setCreating] = useState(false);

  // Start support_session Modal
  const [sessionOrg, setSessionOrg] = useState<PlatformOrgItem | null>(null);
  const [incidentId, setIncidentId] = useState('تیکت ۴۸۲۱');
  const [reason, setReason] = useState('بررسی هشدار فعال و وضعیت اتصال سنسورها');
  const [startingSession, setStartingSession] = useState(false);

  const writeHint = 'ایجاد یا ویرایش سازمان فقط برای مدیر پلتفرم مجاز است';

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [orgList, reqList, sessList] = await Promise.all([
        api<PlatformOrgItem[]>('/platform/orgs/', { usePrimaryAuth: true }),
        api<InstallationRequest[]>('/provisioning/requests/?status=pending', { usePrimaryAuth: true }).catch(() => []),
        api<SupportSessionRecord[]>('/platform/support/sessions/', { usePrimaryAuth: true }).catch(() => []),
      ]);
      setOrgs(orgList);
      setPendingReqs(reqList);
      setSessions(sessList);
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
    const activeOrgs = orgs.filter((o) => o.is_active).length;
    const inactiveOrgs = orgs.length - activeOrgs;
    const totalSlots = orgs.reduce((acc, o) => acc + (o.slot_count ?? 0), 0);
    const totalOffline = orgs.reduce((acc, o) => acc + (o.offline_count ?? 0), 0);
    const openSess = sessions.find((s) => s.is_active) ?? null;
    return {
      activeOrgs,
      inactiveOrgs,
      totalSlots,
      totalOffline,
      pendingCount: Math.max(pendingReqs.length, counts.pendingInstalls),
      openSess,
    };
  }, [orgs, sessions, pendingReqs.length, counts.pendingInstalls]);

  const filteredOrgs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return orgs.filter((o) => {
      if (statusFilter === 'ACTIVE' && !o.is_active) return false;
      if (statusFilter === 'INACTIVE' && o.is_active) return false;
      if (!q) return true;
      const hay = `${o.name} ${o.contact_phone ?? ''} ${o.contact_email ?? ''} ${o.national_id ?? ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [orgs, statusFilter, search]);

  const handleCreateOrg = async (e: FormEvent) => {
    e.preventDefault();
    if (!perms.canWriteOrgs || !orgName.trim()) return;
    const normalizedNationalId = toLatinDigits(nationalId.trim()) || null;
    const normalizedContact = toLatinDigits(ownerContact.trim()) || null;
    setCreating(true);
    try {
      const created = await api<PlatformOrgItem>('/platform/orgs/', {
        method: 'POST',
        body: {
          name: orgName.trim(),
          national_id: normalizedNationalId,
          contact_phone: contactMode === 'phone' ? normalizedContact : null,
          contact_email: contactMode === 'email' ? normalizedContact : null,
          owner_phone_number: contactMode === 'phone' ? normalizedContact || undefined : undefined,
          owner_email: contactMode === 'email' ? normalizedContact || undefined : undefined,
          owner_password: ownerPassword.trim() || undefined,
        },
      });
      setOrgName('');
      setNationalId('');
      setOwnerContact('');
      setOwnerPassword('');
      push({ title: 'سازمان جدید ایجاد شد', detail: created.name, tone: 'fill' });
      await loadAll();
      await refreshCounts();
    } catch (err) {
      push({ title: 'خطا در ایجاد سازمان', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setCreating(false);
    }
  };

  const handleToggleOrgStatus = async (org: PlatformOrgItem) => {
    if (!perms.canWriteOrgs) return;
    try {
      await api<PlatformOrgItem>(`/platform/orgs/${org.org_id}/`, {
        method: 'PATCH',
        body: { is_active: !org.is_active },
      });
      push({
        title: org.is_active ? 'سازمان غیرفعال شد' : 'سازمان فعال شد',
        detail: org.name,
        tone: 'default',
      });
      await loadAll();
    } catch (err) {
      push({ title: 'خطا در تغییر وضعیت سازمان', detail: errorMessage(err), tone: 'warn' });
    }
  };

  const submitStartSession = async (e: FormEvent) => {
    e.preventDefault();
    if (!sessionOrg || !incidentId.trim()) return;
    setStartingSession(true);
    try {
      await startSession({
        orgId: sessionOrg.org_id,
        orgName: sessionOrg.name,
        incidentId: incidentId.trim(),
        reason: reason.trim(),
        mode: 'read_only',
      });
      push({
        title: 'جلسه پشتیبانی آغاز شد',
        detail: `${sessionOrg.name} · ${incidentId.trim()}`,
        tone: 'fill',
      });
      setSessionOrg(null);
      navigate('/');
    } catch (err) {
      push({ title: 'خطا در آغاز جلسه پشتیبانی', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setStartingSession(false);
    }
  };

  const columns: Column<PlatformOrgItem>[] = [
    {
      key: 'org',
      header: 'سازمان / مالک',
      render: (o) => (
        <div className="stack" style={{ gap: 2 }}>
          <strong style={{ color: 'var(--text-strong)' }}>{o.name}</strong>
          <span className="ps-hint">
            <Ltr>{o.owner_contact_masked ?? o.contact_phone ?? o.contact_email ?? '—'}</Ltr>
          </span>
        </div>
      ),
    },
    {
      key: 'groups',
      header: 'گروه',
      render: (o) => <Num value={o.group_count ?? 0} digits={0} />,
    },
    {
      key: 'slots',
      header: 'جایگاه',
      render: (o) => <Num value={o.slot_count ?? 0} digits={0} />,
    },
    {
      key: 'health',
      header: 'آنلاین / آفلاین',
      render: (o) =>
        o.is_active ? (
          <span className="pf-online">
            <span className="pf-dot pf-dot--on" aria-hidden="true" />
            <Num value={o.online_count ?? 0} digits={0} /> /{' '}
            {(o.offline_count ?? 0) > 0 ? (
              <Pill tone="warn">
                <Num value={o.offline_count ?? 0} digits={0} />
              </Pill>
            ) : (
              <Num value={0} digits={0} />
            )}
          </span>
        ) : (
          <span className="ps-hint">—</span>
        ),
    },
    {
      key: 'alerts',
      header: 'هشدار باز',
      render: (o) =>
        (o.open_alert_count ?? 0) > 0 ? (
          <Pill tone="warn">
            <Num value={o.open_alert_count ?? 0} digits={0} />
          </Pill>
        ) : (
          <span className="ps-hint">—</span>
        ),
    },
    {
      key: 'created',
      header: 'تاریخ ایجاد',
      render: (o) => <span className="ps-hint">{o.created_jalali ?? '—'}</span>,
    },
    {
      key: 'status',
      header: 'وضعیت',
      render: (o) => <Pill tone={o.is_active ? 'accent' : 'line'}>{o.is_active ? 'فعال' : 'غیرفعال'}</Pill>,
    },
    {
      key: 'action',
      header: 'عملیات',
      render: (o) => (
        <div className="row" style={{ gap: 6 }}>
          {o.has_open_support_session ? (
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setSessionOrg(o);
              }}
            >
              جلسه باز
            </Button>
          ) : (
            <Button
              variant="line"
              size="sm"
              disabled={!o.is_active}
              onClick={() => setSessionOrg(o)}
            >
              ورود پشتیبانی
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="pf-wrap">
      {/* Page Header & Search Toolbar */}
      <Card>
        <div className="pf-head">
          <div>
            <h1 className="pf-head__title">سازمان‌ها</h1>
            <p className="pf-head__sub">
              <Num value={orgs.length} digits={0} /> سازمان · <Num value={stats.activeOrgs} digits={0} /> فعال ·{' '}
              <Num value={stats.inactiveOrgs} digits={0} /> غیرفعال
            </p>
          </div>

          <div className="pf-actions">
            <label className="pf-search">
              <Icon name="search" size="sm" />
              <input
                className="ps-input"
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="جستجوی سازمان..."
                aria-label="جستجوی سازمان"
              />
            </label>
            <div className="pf-chips">
              {(
                [
                  { k: 'ALL', l: 'همه وضعیت‌ها' },
                  { k: 'ACTIVE', l: 'فعال' },
                  { k: 'INACTIVE', l: 'غیرفعال' },
                ] as const
              ).map((f) => (
                <button
                  key={f.k}
                  type="button"
                  className={['pf-chip', statusFilter === f.k ? 'pf-chip--active' : ''].filter(Boolean).join(' ')}
                  aria-pressed={statusFilter === f.k}
                  onClick={() => setStatusFilter(f.k)}
                >
                  {f.l}
                </button>
              ))}
            </div>
          </div>
        </div>
      </Card>

      {/* 4 KPI Strip */}
      <div className="pf-kpis" role="region" aria-label="شاخص‌های سازمان‌ها" data-tour="staff-orgs-kpis">
        <div className="ps-kpi">
          <span className="ps-kpi__label">سازمان‌های فعال</span>
          <span className="ps-kpi__val">
            <Num value={stats.activeOrgs} digits={0} />
          </span>
          <span className="ps-kpi__sub">
            <Num value={stats.inactiveOrgs} digits={0} /> سازمان غیرفعال
          </span>
        </div>
        <div className="ps-kpi">
          <span className="ps-kpi__label">سنسورپک‌های متصل</span>
          <span className="ps-kpi__val">
            <Num value={stats.totalSlots} digits={0} />
          </span>
          <span className="ps-kpi__sub">
            متصل · <Num value={stats.totalOffline} digits={0} /> آفلاین
          </span>
        </div>
        <div className="ps-kpi">
          <span className="ps-kpi__label">درخواست نصب در انتظار</span>
          <span className="ps-kpi__val">
            <Num value={stats.pendingCount} digits={0} />
          </span>
          <span className="ps-kpi__sub">منتظر تأیید پشتیبانی</span>
        </div>
        <div className="ps-kpi">
          <span className="ps-kpi__label">جلسه پشتیبانی باز</span>
          <span className="ps-kpi__val">
            <Num value={stats.openSess ? 1 : 0} digits={0} />
          </span>
          <span className="ps-kpi__sub">{stats.openSess?.org_name.split('—')[0] ?? 'جلسه فعالی باز نیست'}</span>
        </div>
      </div>

      {loadError ? (
        <Card>
          <div className="ps-notice ps-notice--warn">{loadError}</div>
        </Card>
      ) : null}

      <div className="pf-split">
        {/* Main Column: Organizations List */}
        <Card className="pf-main" data-tour="staff-orgs-table">
          <div className="pf-head">
            <h2 className="ia-card-head__title">فهرست سازمان‌ها</h2>
            <span className="ps-hint">به‌روزرسانی بلادرنگ</span>
          </div>

          {loading ? (
            <div className="stack">
              <Skeleton height={48} />
              <Skeleton height={48} />
              <Skeleton height={48} />
            </div>
          ) : (
            <DataTable
              columns={columns}
              rows={filteredOrgs}
              rowKey={(o) => o.org_id}
              caption="فهرست سازمان‌های پارسنس"
            empty={<p className="ps-hint">سازمانی مطابق جستجو یافت نشد.</p>}
            renderMobileCard={(o) => (
              <div className={['pf-mcard', o.has_open_support_session ? 'pf-mcard--selected' : ''].filter(Boolean).join(' ')}>
                <div className="pf-mcard__top">
                  <div className="stack" style={{ gap: 2, minWidth: 0 }}>
                    <span className="pf-mcard__title">{o.name}</span>
                    <span className="pf-mcard__sub">
                      <Ltr>{o.owner_contact_masked ?? o.contact_phone ?? o.contact_email ?? '—'}</Ltr>
                    </span>
                  </div>
                  <Pill tone={o.is_active ? 'accent' : 'line'}>{o.is_active ? 'فعال' : 'غیرفعال'}</Pill>
                </div>

                <div className="pf-mstats">
                  <div className="pf-mstat">
                    <span className="pf-mstat__k">گروه</span>
                    <span className="pf-mstat__v">
                      <Num value={o.group_count ?? 0} digits={0} />
                    </span>
                  </div>
                  <div className="pf-mstat">
                    <span className="pf-mstat__k">جایگاه</span>
                    <span className="pf-mstat__v">
                      <Num value={o.slot_count ?? 0} digits={0} />
                    </span>
                  </div>
                  <div className="pf-mstat">
                    <span className="pf-mstat__k">آنلاین/آفلاین</span>
                    <span className="pf-mstat__v">
                      <Num value={o.online_count ?? 0} digits={0} /> / <Num value={o.offline_count ?? 0} digits={0} />
                    </span>
                  </div>
                  <div className="pf-mstat">
                    <span className="pf-mstat__k">هشدار باز</span>
                    <span className="pf-mstat__v">
                      <Num value={o.open_alert_count ?? 0} digits={0} />
                    </span>
                  </div>
                </div>

                <div className="pf-mcard__top">
                  <span className="ps-hint">ایجاد: {o.created_jalali ?? '—'}</span>
                  <div className="row" style={{ gap: 6 }}>
                    {perms.canWriteOrgs ? (
                      <Button variant="ghost" size="sm" onClick={() => void handleToggleOrgStatus(o)}>
                        {o.is_active ? 'تعلیق' : 'فعال‌سازی'}
                      </Button>
                    ) : null}
                    <Button
                      variant={o.has_open_support_session ? 'primary' : 'line'}
                      size="sm"
                      disabled={!o.is_active}
                      onClick={() => setSessionOrg(o)}
                    >
                      {o.has_open_support_session ? 'جلسه باز' : 'ورود پشتیبانی'}
                    </Button>
                  </div>
                </div>
              </div>
            )}
            />
          )}
        </Card>

        {/* Side Column: Create Organization Form + Open Support Session Summary */}
        <div className="pf-side">
          <Card className="pf-card-grid pf-field" data-tour="staff-orgs-create">
            <div className="pf-head">
              <div>
                <h2 className="ia-card-head__title">ایجاد سازمان جدید</h2>
                <p className="ps-hint" style={{ marginTop: 2 }}>
                  ثبت توسط تیم پلتفرم
                </p>
              </div>
              <Icon name="building" />
            </div>

            <form className="pf-card-grid" onSubmit={handleCreateOrg}>
              <label className="ps-field">
                <span className="ps-field__label">نام سازمان</span>
                <input
                  className="ps-input"
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  placeholder="مثلاً سردخانه صنعتی بندر امیرآباد"
                  required
                />
              </label>

              <label className="ps-field">
                <span className="ps-field__label">شناسه ملی (۱۱ رقم · اختیاری)</span>
                <input
                  className="ps-input"
                  dir="ltr"
                  value={nationalId}
                  onChange={(e) => setNationalId(e.target.value)}
                  placeholder="14011239876"
                />
              </label>

              <div className="ps-field">
                <span className="ps-field__label">مالک: موبایل یا ایمیل (نقش مالک)</span>
                <SegmentedControl
                  label="روش تماس مالک سازمان"
                  options={[
                    { value: 'phone', label: 'موبایل' },
                    { value: 'email', label: 'ایمیل' },
                  ]}
                  value={contactMode}
                  onChange={(v) => setContactMode(v as 'phone' | 'email')}
                />
                <input
                  className="ps-input"
                  dir="ltr"
                  value={ownerContact}
                  onChange={(e) => setOwnerContact(e.target.value)}
                  placeholder={contactMode === 'phone' ? '+98 911 245 6602' : 'owner@company.ir'}
                />
              </div>

              <label className="ps-field">
                <span className="ps-field__label">رمز عبور اولیه مالک (اختیاری)</span>
                <input
                  className="ps-input"
                  type="password"
                  dir="ltr"
                  value={ownerPassword}
                  onChange={(e) => setOwnerPassword(e.target.value)}
                  placeholder="حداقل ۸ کاراکتر برای ورود مستقیم با رمز"
                />
              </label>

              <div className="pf-kv">
                <span className="pf-kv__k">منطقه زمانی</span>
                <span className="pf-kv__v">به وقت تهران · ثابت</span>
              </div>

              <div className="ps-notice ps-notice--info">
                سازمان‌ها فقط توسط تیم پلتفرم ایجاد می‌شوند و ثبت‌نام آزاد وجود ندارد. مالک پس از پذیرش دعوت، نقش
                مالک سازمان را می‌گیرد.
              </div>

              <Button
                type="submit"
                variant="primary"
                block
                locked={!perms.canWriteOrgs}
                title={!perms.canWriteOrgs ? writeHint : undefined}
                loading={creating}
              >
                <Icon name="plus" size="sm" />
                ایجاد و ارسال دعوت به مالک
              </Button>
            </form>
          </Card>

          {stats.openSess ? (
            <Card className="pf-card-grid">
              <div className="pf-head">
                <h2 className="ia-card-head__title">جلسه پشتیبانی باز</h2>
                <Pill tone="line">دسترسی ثبت‌شده</Pill>
              </div>
              <div className="pf-kv">
                <span className="pf-kv__k">سازمان</span>
                <span className="pf-kv__v">{stats.openSess.org_name}</span>
              </div>
              <div className="pf-kv">
                <span className="pf-kv__k">دلیل</span>
                <span className="pf-kv__v">{stats.openSess.reason}</span>
              </div>
              <div className="pf-kv">
                <span className="pf-kv__k">شروع</span>
                <span className="pf-kv__v">
                  <Ltr>{stats.openSess.started_clock}</Ltr> · {stats.openSess.staff_name}
                </span>
              </div>
              <div className="pf-cmd-row">
                <Button variant="primary" size="sm" onClick={() => setSessionOrg(orgs[0] ?? null)}>
                  ورود به داشبورد سازمان
                </Button>
                <Button variant="line" size="sm" onClick={() => navigate('/platform/support')}>
                  مدیریت جلسه‌ها
                </Button>
              </div>
            </Card>
          ) : null}
        </div>
      </div>

      {/* Start Audited support_session Modal */}
      <Modal
        open={Boolean(sessionOrg)}
        onClose={() => setSessionOrg(null)}
        title="شروع جلسه پشتیبانی سازمان"
        subtitle={sessionOrg?.name}
        size="sm"
      >
        <form className="stack pf-field" onSubmit={submitStartSession}>
          <div className="ps-notice ps-notice--warn">
            این جلسه با توکن موقت ۳۰ دقیقه‌ای در حالت فقط‌خواندنی آغاز شده و تمام اقدامات در ثبت وقایع سازمان
            ذخیره می‌شود.
          </div>
          <label className="ps-field">
            <span className="ps-field__label">شناسه تیکت / حادثه</span>
            <input
              className="ps-input"
              value={incidentId}
              onChange={(e) => setIncidentId(e.target.value)}
              placeholder="تیکت ۴۸۲۱"
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">علت ورود پشتیبانی</span>
            <input
              className="ps-input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="بررسی هشدار Tier 2 سالن انجماد ۲"
              required
            />
          </label>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setSessionOrg(null)}>
              انصراف
            </Button>
            <Button type="submit" loading={startingSession}>
              ورود ثبت‌شده به داشبورد سازمان
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
