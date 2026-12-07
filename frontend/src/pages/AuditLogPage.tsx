import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import type {
  AuditActorCategory,
  AuditLogItem,
  ReconciliationSummary,
  SensorSlot,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { usePermissions } from '../auth/permissions';
import { Button } from '../components/ui/Button';
import { DataTable, type Column } from '../components/ui/DataTable';
import { Icon, type IconName } from '../components/ui/Icon';
import { Modal } from '../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../components/ui/primitives';
import { useToast } from '../components/ui/Toast';
import { api } from '../lib/api';
import { errorMessage } from '../lib/errors';

function categoryMeta(item: AuditLogItem): {
  category: AuditActorCategory;
  badge: string;
  tone: PillTone;
  icon: IconName;
} {
  const cat: AuditActorCategory =
    item.actor_category ??
    (item.action.includes('SESSION') ? 'staff' : item.actor_id == null ? 'system' : 'member');
  if (cat === 'staff') {
    return {
      category: 'staff',
      badge: 'کارکنان پلتفرم',
      tone: 'warn',
      icon: item.action.includes('SUPPORT') ? 'shield' : 'wrench',
    };
  }
  if (cat === 'system') {
    return { category: 'system', badge: 'سیستم', tone: 'neutral', icon: 'pulse' };
  }
  return { category: 'member', badge: 'عضو', tone: 'line', icon: 'sliders' };
}

export function AuditLogPage() {
  const { user } = useAuth();
  const perms = usePermissions();
  const { push } = useToast();

  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [reconcile, setReconcile] = useState<ReconciliationSummary | null>(null);
  const [slots, setSlots] = useState<SensorSlot[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [category, setCategory] = useState<'ALL' | AuditActorCategory>('ALL');
  const [slotFilter, setSlotFilter] = useState('');
  const [search, setSearch] = useState('');
  const [selectedEvent, setSelectedEvent] = useState<AuditLogItem | null>(null);

  const loadData = useCallback(async () => {
    if (perms.isViewer) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setLoadError(null);
    try {
      const auditPath = slotFilter ? `/audit-logs/?slot_id=${encodeURIComponent(slotFilter)}` : '/audit-logs/';
      const [auditRes, recRes, slotRes] = await Promise.all([
        api<AuditLogItem[]>(auditPath),
        api<ReconciliationSummary>('/reconciliation/').catch(() => null),
        api<SensorSlot[]>('/slots/').catch(() => [] as SensorSlot[]),
      ]);
      setLogs(auditRes);
      setReconcile(recRes);
      setSlots(slotRes);
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [perms.isViewer, slotFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData, user?.org_id]);

  const filteredLogs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return logs.filter((row) => {
      if (category !== 'ALL' && categoryMeta(row).category !== category) return false;
      if (!q) return true;
      const hay = [
        row.action,
        row.action_title_fa ?? '',
        row.summary_fa ?? '',
        row.actor_display_name ?? '',
        row.actor_username ?? '',
        row.slot_name ?? '',
        row.ip_address ?? '',
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [logs, category, search]);

  const handleExportCsv = () => {
    const headers = ['id', 'jalali_timestamp', 'action', 'actor', 'slot_name', 'ip_address', 'summary'];
    const lines = [
      headers.join(','),
      ...filteredLogs.map((l) =>
        [
          l.id,
          `"${l.jalali_timestamp}"`,
          l.action,
          `"${l.actor_display_name ?? l.actor_username ?? 'system'}"`,
          `"${l.slot_name ?? ''}"`,
          l.ip_address ?? '',
          `"${(l.summary_fa ?? l.action_title_fa ?? '').replace(/"/g, '""')}"`,
        ].join(','),
      ),
    ];
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `parsense-audit-${reconcile?.day ?? 'export'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    push({ title: 'خروجی CSV ثبت وقایع آماده شد', detail: `${filteredLogs.length} رخداد`, tone: 'fill' });
  };

  if (perms.isViewer) {
    return (
      <div className="ia-wrap">
        <Card>
          <div className="stack">
            <h1 className="ia-hero__title">دسترسی محدود به ثبت وقایع</h1>
            <p className="ps-hint">
              مشاهده ثبت وقایع سازمان و آمار تطبیق روزانه فقط برای نقش مالک یا اپراتور فعال است.
            </p>
            <div>
              <Link to="/">
                <Button variant="primary">بازگشت به داشبورد</Button>
              </Link>
            </div>
          </div>
        </Card>
      </div>
    );
  }

  const columns: Column<AuditLogItem>[] = [
    {
      key: 'time',
      header: 'زمان شمسی',
      render: (r) => <span className="ps-hint">{r.jalali_timestamp}</span>,
    },
    {
      key: 'action',
      header: 'رخداد',
      render: (r) => {
        const vis = categoryMeta(r);
        return (
          <div className="ia-audit-row__lead">
            <span className={`ia-audit-icon ia-audit-icon--${vis.category}`} aria-hidden="true">
              <Icon name={vis.icon} size="sm" />
            </span>
            <div className="ia-audit-row__body">
              <span className="ia-audit-row__title">{r.action_title_fa ?? r.action}</span>
              <span className="ia-audit-row__sub">
                <Ltr>{r.action}</Ltr>
              </span>
            </div>
          </div>
        );
      },
    },
    {
      key: 'actor',
      header: 'عامل',
      render: (r) => {
        const vis = categoryMeta(r);
        return (
          <div className="row" style={{ gap: 6 }}>
            <Pill tone={vis.tone}>{vis.badge}</Pill>
            <span>{r.actor_display_name ?? r.actor_username ?? 'سیستم'}</span>
          </div>
        );
      },
    },
    {
      key: 'slot',
      header: 'جایگاه و توضیح',
      render: (r) => (
        <div className="stack" style={{ gap: 2 }}>
          <span>{r.slot_name ?? 'سطح سازمان'}</span>
          <span className="ps-hint">{r.summary_fa ?? '—'}</span>
        </div>
      ),
    },
    {
      key: 'ip',
      header: 'IP',
      render: (r) => (r.ip_address ? <Ltr>{r.ip_address}</Ltr> : <span className="ps-hint">—</span>),
    },
  ];

  return (
    <div className="ia-wrap">
      {/* Mobile Quick Tabs (<768px) */}
      <nav className="ia-subtabs" aria-label="بخش‌های نصب و ثبت وقایع">
        <Link to="/install-requests" className="ia-subtab">
          درخواست‌های نصب
        </Link>
        <Link to="/audit" className="ia-subtab ia-subtab--active">
          ثبت وقایع
        </Link>
      </nav>

      {/* Header & Controls */}
      <Card>
        <div className="ia-hero__top">
          <div>
            <div className="ia-eyebrow">
              تاریخچه تغییرناپذیر رویدادهای سازمان
            </div>
            <h1 className="ia-hero__title">ثبت وقایع و تطبیق روزانه</h1>
          </div>

          <div className="ia-toolbar">
            <Button variant="line" onClick={handleExportCsv}>
              <Icon name="download" size="sm" />
              خروجی CSV
            </Button>
          </div>
        </div>
      </Card>

      {/* Daily Reconciliation Summary */}
      {reconcile ? (
        <div className="ia-reconcile" role="region" aria-label="خلاصه تطبیق روزانه">
          <div className="ps-kpi">
            <span className="ps-kpi__label">جایگاه‌های فعال سازمان</span>
            <span className="ps-kpi__val">
              <Num value={reconcile.provisioned_slots} digits={0} />
            </span>
            <span className="ps-kpi__sub">تطبیق {reconcile.jalali_day ?? reconcile.day}</span>
          </div>
          <div className="ps-kpi">
            <span className="ps-kpi__label">رکوردهای تله‌متری امروز</span>
            <span className="ps-kpi__val">
              <Num value={reconcile.telemetry_rows} digits={0} />
            </span>
            <span className="ps-kpi__sub">ذخیره اتمیک از مسیر MQTT</span>
          </div>
          <div className="ps-kpi">
            <span className="ps-kpi__label">هشدارهای ثبت‌شده / باز</span>
            <span className="ps-kpi__val">
              <Num value={reconcile.alerts_triggered} digits={0} /> /{' '}
              <Num value={reconcile.open_alerts} digits={0} />
            </span>
            <span className="ps-kpi__sub">کنترل Escalation و Ack</span>
          </div>
          <div className="ps-kpi">
            <span className="ps-kpi__label">فرمان‌های ارسالی / منقضی</span>
            <span className="ps-kpi__val">
              <Num value={reconcile.commands_issued} digits={0} /> /{' '}
              <Num value={reconcile.commands_timed_out} digits={0} />
            </span>
            <span className="ps-kpi__sub">DIAG · REBOOT · REFRESH_CFG</span>
          </div>
        </div>
      ) : null}

      {loadError ? (
        <Card>
          <div className="ps-notice ps-notice--warn">{loadError}</div>
        </Card>
      ) : null}

      {/* Audit Filter Bar & Table */}
      <Card className="ia-audit-card">
        <div className="ia-toolbar">
          <label className="ia-search">
            <Icon name="search" size="sm" />
            <input
              className="ps-input"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="جستجو در رخداد..."
              aria-label="جستجو در ثبت وقایع"
            />
          </label>

          <select
            className="ps-input ia-slot-select"
            aria-label="فیلتر جایگاه"
            value={slotFilter}
            onChange={(e) => setSlotFilter(e.target.value)}
          >
            <option value="">همه جایگاه‌ها و عملیات سازمانی</option>
            {slots.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.code})
              </option>
            ))}
          </select>

          <div className="ia-chips">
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
                className={['ia-chip', category === c.key ? 'ia-chip--active' : ''].filter(Boolean).join(' ')}
                aria-pressed={category === c.key}
                onClick={() => setCategory(c.key)}
              >
                {c.label}
              </button>
            ))}
          </div>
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
            rows={filteredLogs}
            rowKey={(r) => r.id}
            selectedKey={selectedEvent?.id}
            onRowClick={(r) => setSelectedEvent(r)}
            caption="ثبت وقایع سازمان"
            empty={<p className="ps-hint">رخدادی مطابق فیلتر انتخاب‌شده یافت نشد.</p>}
            renderMobileCard={(r, selected) => {
              const vis = categoryMeta(r);
              return (
                <button
                  type="button"
                  className={['ia-req-item', selected ? 'ia-req-item--selected' : ''].filter(Boolean).join(' ')}
                >
                  <div className="ia-audit-row__lead">
                    <span className={`ia-audit-icon ia-audit-icon--${vis.category}`} aria-hidden="true">
                      <Icon name={vis.icon} size="sm" />
                    </span>
                    <div className="ia-audit-row__body">
                      <span className="ia-audit-row__title">{r.action_title_fa ?? r.action}</span>
                      <span className="ia-audit-row__sub">{r.summary_fa ?? r.actor_username ?? 'سیستم'}</span>
                      <span className="ps-hint">
                        {r.jalali_timestamp}
                        {r.ip_address ? (
                          <>
                            {' · '}
                            <Ltr>{r.ip_address}</Ltr>
                          </>
                        ) : null}
                      </span>
                    </div>
                  </div>
                  <Pill tone={vis.tone}>{vis.badge}</Pill>
                </button>
              );
            }}
          />
        )}
      </Card>

      {/* Audit Detail Modal */}
      <Modal
        open={Boolean(selectedEvent)}
        onClose={() => setSelectedEvent(null)}
        title={selectedEvent?.action_title_fa ?? selectedEvent?.action ?? 'جزئیات رخداد'}
        subtitle={selectedEvent?.jalali_timestamp}
        size="sm"
      >
        {selectedEvent ? (
          <div className="stack">
            <div className="ia-kv">
              <span className="ia-kv__k">شناسه عملیات</span>
              <span className="ia-kv__v">
                <Ltr>{selectedEvent.action}</Ltr>
              </span>
            </div>
            <div className="ia-kv">
              <span className="ia-kv__k">عامل</span>
              <span className="ia-kv__v">
                {selectedEvent.actor_display_name ?? selectedEvent.actor_username ?? 'سیستم'}
              </span>
            </div>
            <div className="ia-kv">
              <span className="ia-kv__k">محدوده / جایگاه</span>
              <span className="ia-kv__v">{selectedEvent.slot_name ?? 'سطح سازمان'}</span>
            </div>
            {selectedEvent.ip_address ? (
              <div className="ia-kv">
                <span className="ia-kv__k">آدرس IP</span>
                <span className="ia-kv__v">
                  <Ltr>{selectedEvent.ip_address}</Ltr>
                </span>
              </div>
            ) : null}
            {selectedEvent.details ? (
              <pre className="ia-json-box" dir="ltr">
                {JSON.stringify(selectedEvent.details, null, 2)}
              </pre>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
