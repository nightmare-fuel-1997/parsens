import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router';
import type { PlatformOrgItem, SupportSessionRecord } from '../../api/types';
import { staffRoleLabel } from '../../auth/permissions';
import { useSupportSession } from '../../auth/SupportSessionContext';
import { Button } from '../../components/ui/Button';
import { DataTable, type Column } from '../../components/ui/DataTable';
import { Icon } from '../../components/ui/Icon';
import { Modal } from '../../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton } from '../../components/ui/primitives';
import { useToast } from '../../components/ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';
import { mmss } from '../../lib/format';

export function StaffSupportPage() {
  const { session, startSession, endSession } = useSupportSession();
  const { push } = useToast();
  const navigate = useNavigate();

  const [sessions, setSessions] = useState<SupportSessionRecord[]>([]);
  const [orgs, setOrgs] = useState<PlatformOrgItem[]>([]);
  const [loading, setLoading] = useState(true);

  // Start Session Modal
  const [newOpen, setNewOpen] = useState(false);
  const [targetOrgId, setTargetOrgId] = useState('');
  const [incidentId, setIncidentId] = useState('تیکت ۴۸۲۲');
  const [reason, setReason] = useState('');
  const [starting, setStarting] = useState(false);

  // Maintenance Task Dispatch Form
  const [taskName, setTaskName] = useState<'rebuild_threshold_cache' | 'trigger_los_watchdog' | 'rebuild_slot_cache'>('rebuild_threshold_cache');
  const [taskSlotId, setTaskSlotId] = useState('');
  const [taskReason, setTaskReason] = useState('');
  const [dispatching, setDispatching] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [sList, oList] = await Promise.all([
        api<SupportSessionRecord[]>('/platform/support/sessions/', { usePrimaryAuth: true }),
        api<PlatformOrgItem[]>('/platform/orgs/', { usePrimaryAuth: true }),
      ]);
      setSessions(sList);
      const activeOrgs = oList.filter((o) => o.is_active);
      setOrgs(activeOrgs);
      setTargetOrgId((prev) => prev || activeOrgs[0]?.org_id || '');
    } catch (err) {
      push({ title: 'خطا در دریافت جلسه‌های پشتیبانی', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setLoading(false);
    }
  }, [push]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleStart = async (e: FormEvent) => {
    e.preventDefault();
    const org = orgs.find((o) => o.org_id === targetOrgId);
    if (!org || !incidentId.trim()) return;
    setStarting(true);
    try {
      await startSession({
        orgId: org.org_id,
        orgName: org.name,
        incidentId: incidentId.trim(),
        reason: reason.trim() || 'بررسی فنی درخواستی',
        mode: 'read_only',
      });
      push({ title: 'جلسه پشتیبانی باز شد', detail: org.name, tone: 'fill' });
      setNewOpen(false);
      navigate('/');
    } catch (err) {
      push({ title: 'خطا در ایجاد جلسه', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setStarting(false);
    }
  };

  const handleDispatchTask = async (e: FormEvent) => {
    e.preventDefault();
    if (!taskReason.trim()) {
      push({ title: 'دلیل اجرای عملیات الزامی است', tone: 'warn' });
      return;
    }
    setDispatching(true);
    try {
      const res = await api<{ task: string; dispatched: string }>('/platform/support/tasks/dispatch/', {
        method: 'POST',
        body: {
          task: taskName,
          slot_id: taskName === 'rebuild_slot_cache' && taskSlotId ? Number(taskSlotId) : null,
          reason: taskReason.trim(),
        },
      });
      push({ title: 'عملیات پشتیبانی صف‌بندی شد', detail: res.dispatched, tone: 'fill' });
      setTaskReason('');
    } catch (err) {
      push({ title: 'خطا در اجرای عملیات پشتیبانی', detail: errorMessage(err), tone: 'warn' });
    } finally {
      setDispatching(false);
    }
  };

  const columns: Column<SupportSessionRecord>[] = [
    {
      key: 'org',
      header: 'سازمان و تیکت',
      render: (s) => (
        <div className="stack" style={{ gap: 2 }}>
          <strong style={{ color: 'var(--text-strong)' }}>{s.org_name}</strong>
          <span className="ps-hint">
            {s.incident_id} · {s.reason}
          </span>
        </div>
      ),
    },
    {
      key: 'staff',
      header: 'کارشناس',
      render: (s) => (
        <span>
          {s.staff_name} ({staffRoleLabel(s.staff_role)})
        </span>
      ),
    },
    {
      key: 'mode',
      header: 'سطح دسترسی',
      render: (s) => (
        <Pill tone={s.mode === 'owner_approved' ? 'accent' : 'line'}>
          {s.mode === 'owner_approved' ? 'با اجازه مالک' : 'فقط خواندنی'}
        </Pill>
      ),
    },
    {
      key: 'status',
      header: 'وضعیت',
      render: (s) =>
        s.is_active ? (
          <Pill tone="alert">
            فعال · <Ltr>{mmss(s.remaining_sec)}</Ltr>
          </Pill>
        ) : (
          <Pill tone="neutral">پایان‌یافته</Pill>
        ),
    },
    {
      key: 'act',
      header: 'ورود',
      render: (s) => (
        <Button
          variant={s.is_active ? 'primary' : 'line'}
          size="sm"
          onClick={() => {
            const org = orgs.find((o) => o.org_id === s.org_id);
            if (!org) return;
            void startSession({
              orgId: org.org_id,
              orgName: org.name,
              incidentId: s.incident_id,
              reason: s.reason,
              mode: s.mode,
            }).then(() => navigate('/'));
          }}
        >
          مشاهده سازمان
        </Button>
      ),
    },
  ];

  return (
    <div className="pf-wrap">
      <Card>
        <div className="pf-head">
          <div>
            <h1 className="pf-head__title">جلسه‌های پشتیبانی</h1>
            <p className="pf-head__sub">
              مدیریت ورودهای ثبت‌شده با دسترسی محدود ۳۰ دقیقه‌ای و عملیات مجاز پشتیبانی
            </p>
          </div>
          <div className="pf-actions">
            {session ? (
              <Button variant="line" onClick={() => endSession()}>
                پایان جلسه فعلی
              </Button>
            ) : null}
            <Button variant="primary" onClick={() => setNewOpen(true)}>
              <Icon name="plus" size="sm" />
              شروع جلسه پشتیبانی
            </Button>
          </div>
        </div>
      </Card>

      <div className="pf-split">
        <Card className="pf-main">
          <div className="pf-head">
            <h2 className="ia-card-head__title">فهرست جلسه‌های ثبت‌شده</h2>
            <span className="ps-hint">
              <Num value={sessions.length} digits={0} /> جلسه
            </span>
          </div>

          {loading ? (
            <div className="stack">
              <Skeleton height={48} />
              <Skeleton height={48} />
            </div>
          ) : (
            <DataTable
              columns={columns}
              rows={sessions}
              rowKey={(s) => s.id}
              caption="جلسه‌های پشتیبانی"
              renderMobileCard={(s) => (
                <div className={['pf-mcard', s.is_active ? 'pf-mcard--selected' : ''].filter(Boolean).join(' ')}>
                  <div className="pf-mcard__top">
                    <span className="pf-mcard__title">{s.org_name}</span>
                    <Pill tone={s.is_active ? 'alert' : 'neutral'}>
                      {s.is_active ? `فعال · ${mmss(s.remaining_sec)}` : 'پایان‌یافته'}
                    </Pill>
                  </div>
                  <div className="pf-mcard__sub">
                    {s.incident_id} · {s.reason}
                  </div>
                  <div className="pf-mcard__top">
                    <span className="ps-hint">{s.staff_name}</span>
                    <Button
                      variant={s.is_active ? 'primary' : 'line'}
                      size="sm"
                      onClick={() => navigate('/')}
                    >
                      مشاهده
                    </Button>
                  </div>
                </div>
              )}
            />
          )}
        </Card>

        <Card className="pf-side pf-field">
          <div className="pf-head">
            <h2 className="ia-card-head__title">عملیات پشتیبانی مجاز</h2>
            <Icon name="headset" />
          </div>
          <p className="ps-hint" style={{ margin: 0 }}>
            فقط عملیات‌های مجاز پشتیبانی با ثبت علت در ثبت وقایع سازمان قابل اجرا هستند.
          </p>

          <form className="pf-card-grid" onSubmit={handleDispatchTask}>
            <label className="ps-field">
              <span className="ps-field__label">نوع عملیات</span>
              <select
                className="ps-input"
                value={taskName}
                onChange={(e) => setTaskName(e.target.value as typeof taskName)}
              >
                <option value="rebuild_threshold_cache">بازسازی حافظه نهان آستانه‌ها</option>
                <option value="trigger_los_watchdog">بررسی فوری وضعیت اتصال دستگاه‌ها</option>
                <option value="rebuild_slot_cache">به‌روزرسانی حافظه نهان یک جایگاه</option>
              </select>
            </label>

            {taskName === 'rebuild_slot_cache' ? (
              <label className="ps-field">
                <span className="ps-field__label">شماره جایگاه</span>
                <input
                  className="ps-input"
                  dir="ltr"
                  value={taskSlotId}
                  onChange={(e) => setTaskSlotId(e.target.value)}
                  placeholder="101"
                />
              </label>
            ) : null}

            <label className="ps-field">
              <span className="ps-field__label">دلیل اجرا (ثبت وقایع)</span>
              <input
                className="ps-input"
                value={taskReason}
                onChange={(e) => setTaskReason(e.target.value)}
                placeholder="هماهنگی با تیکت ۴۸۲۱ پس از تغییر آستانه"
                required
              />
            </label>

            <Button type="submit" variant="primary" block loading={dispatching}>
              اجرای عملیات پشتیبانی
            </Button>
          </form>
        </Card>
      </div>

      {/* New Support Session Modal */}
      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="شروع جلسه پشتیبانی ثبت‌شده"
        size="sm"
      >
        <form className="stack pf-field" onSubmit={handleStart}>
          <label className="ps-field">
            <span className="ps-field__label">انتخاب سازمان</span>
            <select
              className="ps-input"
              value={targetOrgId}
              onChange={(e) => setTargetOrgId(e.target.value)}
            >
              {orgs.map((o) => (
                <option key={o.org_id} value={o.org_id}>
                  {o.name}
                </option>
              ))}
            </select>
          </label>
          <label className="ps-field">
            <span className="ps-field__label">شناسه تیکت / حادثه</span>
            <input
              className="ps-input"
              value={incidentId}
              onChange={(e) => setIncidentId(e.target.value)}
              required
            />
          </label>
          <label className="ps-field">
            <span className="ps-field__label">توضیح و علت</span>
            <input
              className="ps-input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="بررسی وضعیت سنسورپک و هشدارها"
            />
          </label>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <Button variant="ghost" onClick={() => setNewOpen(false)}>
              انصراف
            </Button>
            <Button type="submit" loading={starting}>
              شروع جلسه و ورود به سازمان
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
