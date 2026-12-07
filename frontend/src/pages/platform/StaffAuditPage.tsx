import { useCallback, useEffect, useMemo, useState } from 'react';
import type { PlatformAuditLogItem } from '../../api/types';
import { staffRoleLabel } from '../../auth/permissions';
import { Button } from '../../components/ui/Button';
import { DataTable, type Column } from '../../components/ui/DataTable';
import { Icon } from '../../components/ui/Icon';
import { Modal } from '../../components/ui/Modal';
import { Card, Ltr, Num, Pill, Skeleton, type PillTone } from '../../components/ui/primitives';
import { useToast } from '../../components/ui/Toast';
import { api } from '../../lib/api';
import { errorMessage } from '../../lib/errors';

const TARGET_LABELS: Record<string, { label: string; tone: PillTone }> = {
  organization: { label: 'سازمان', tone: 'accent' },
  device_unit: { label: 'سخت‌افزار', tone: 'line' },
  support_session: { label: 'جلسه پشتیبانی', tone: 'warn' },
  installation_job: { label: 'نصب', tone: 'neutral' },
};

export function StaffAuditPage() {
  const { push } = useToast();
  const [logs, setLogs] = useState<PlatformAuditLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [targetFilter, setTargetFilter] = useState('ALL');
  const [search, setSearch] = useState('');
  const [detailEvent, setDetailEvent] = useState<PlatformAuditLogItem | null>(null);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await api<PlatformAuditLogItem[]>('/platform/audit-logs/');
      setLogs(data);
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return logs.filter((r) => {
      if (targetFilter !== 'ALL' && r.target_type !== targetFilter) return false;
      if (!q) return true;
      const hay = `${r.action} ${r.action_title_fa ?? ''} ${r.summary_fa ?? ''} ${r.actor_display_name ?? ''} ${r.target_id ?? ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [logs, targetFilter, search]);

  const handleExport = () => {
    const cols = ['id', 'jalali_timestamp', 'actor', 'action', 'target_type', 'target_id', 'summary'];
    const lines = [
      cols.join(','),
      ...filtered.map((r) =>
        [
          r.id,
          `"${r.jalali_timestamp}"`,
          `"${r.actor_display_name ?? r.actor_username ?? ''}"`,
          r.action,
          r.target_type,
          r.target_id ?? '',
          `"${(r.summary_fa ?? '').replace(/"/g, '""')}"`,
        ].join(','),
      ),
    ];
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'parsense-platform-audit.csv';
    a.click();
    URL.revokeObjectURL(url);
    push({ title: 'خروجی CSV ثبت وقایع پلتفرم آماده شد', detail: `${filtered.length} رویداد`, tone: 'fill' });
  };

  const columns: Column<PlatformAuditLogItem>[] = [
    {
      key: 'time',
      header: 'زمان شمسی',
      render: (r) => <span className="ps-hint">{r.jalali_timestamp}</span>,
    },
    {
      key: 'action',
      header: 'رخداد',
      render: (r) => (
        <div className="stack" style={{ gap: 2 }}>
          <strong style={{ color: 'var(--text-strong)' }}>{r.action_title_fa ?? r.action}</strong>
          <span className="ps-hint">
            <Ltr>{r.action}</Ltr>
          </span>
        </div>
      ),
    },
    {
      key: 'target',
      header: 'هدف',
      render: (r) => {
        const meta = TARGET_LABELS[r.target_type] ?? { label: r.target_type, tone: 'neutral' as PillTone };
        return (
          <div className="row" style={{ gap: 6 }}>
            <Pill tone={meta.tone}>{meta.label}</Pill>
            {r.target_id ? <Ltr>{r.target_id}</Ltr> : null}
          </div>
        );
      },
    },
    {
      key: 'actor',
      header: 'کارشناس',
      render: (r) => (
        <span>
          {r.actor_display_name ?? r.actor_username ?? 'سیستم'}
          {r.actor_role ? (
            <>
              {' · '}
              {staffRoleLabel(r.actor_role)}
            </>
          ) : null}
        </span>
      ),
    },
    {
      key: 'summary',
      header: 'توضیح و IP',
      render: (r) => (
        <div className="stack" style={{ gap: 2 }}>
          <span className="ps-hint">{r.summary_fa ?? '—'}</span>
          {r.ip_address ? (
            <span className="ps-hint">
              <Ltr>{r.ip_address}</Ltr>
            </span>
          ) : null}
        </div>
      ),
    },
  ];

  return (
    <div className="pf-wrap">
      <Card>
        <div className="pf-head">
          <div>
            <div className="ia-eyebrow">ثبت وقایع سراسری پلتفرم</div>
            <h1 className="pf-head__title">ثبت وقایع پلتفرم</h1>
            <p className="pf-head__sub">
              ثبت تمام رویدادهای ایجاد سازمان، سخت‌افزار کارخانه، کارهای نصب و ورودهای پشتیبانی (<Num value={logs.length} digits={0} /> رخداد)
            </p>
          </div>
          <Button variant="line" onClick={handleExport}>
            <Icon name="download" size="sm" />
            خروجی CSV
          </Button>
        </div>
      </Card>

      {loadError ? (
        <Card>
          <div className="ps-notice ps-notice--warn">{loadError}</div>
        </Card>
      ) : null}

      <Card className="pf-card-grid">
        <div className="pf-toolbar">
          <label className="pf-search">
            <Icon name="search" size="sm" />
            <input
              className="ps-input"
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="جستجو در رویداد یا کارشناس..."
              aria-label="جستجو در ثبت وقایع پلتفرم"
            />
          </label>
          <div className="pf-chips">
            {[
              { k: 'ALL', l: 'همه' },
              { k: 'organization', l: 'سازمان‌ها' },
              { k: 'device_unit', l: 'سخت‌افزار' },
              { k: 'support_session', l: 'جلسه پشتیبانی' },
              { k: 'installation_job', l: 'نصب' },
            ].map((c) => (
              <button
                key={c.k}
                type="button"
                className={['pf-chip', targetFilter === c.k ? 'pf-chip--active' : ''].filter(Boolean).join(' ')}
                aria-pressed={targetFilter === c.k}
                onClick={() => setTargetFilter(c.k)}
              >
                {c.l}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="stack">
            <Skeleton height={48} />
            <Skeleton height={48} />
          </div>
        ) : (
          <DataTable
            columns={columns}
            rows={filtered}
            rowKey={(r) => r.id}
            selectedKey={detailEvent?.id}
            onRowClick={(r) => setDetailEvent(r)}
            caption="ثبت وقایع پلتفرم"
            empty={<p className="ps-hint">رویدادی مطابق فیلتر یافت نشد.</p>}
            renderMobileCard={(r, selected) => {
              const meta = TARGET_LABELS[r.target_type] ?? { label: r.target_type, tone: 'neutral' as PillTone };
              return (
                <button
                  type="button"
                  className={['pf-mcard', selected ? 'pf-mcard--selected' : ''].filter(Boolean).join(' ')}
                >
                  <div className="pf-mcard__top">
                    <span className="pf-mcard__title">{r.action_title_fa ?? r.action}</span>
                    <Pill tone={meta.tone}>{meta.label}</Pill>
                  </div>
                  <div className="pf-mcard__sub">{r.summary_fa ?? r.action}</div>
                  <div className="pf-mcard__top">
                    <span className="ps-hint">{r.actor_display_name ?? r.actor_username}</span>
                    <span className="ps-hint">{r.jalali_timestamp}</span>
                  </div>
                </button>
              );
            }}
          />
        )}
      </Card>

      <Modal
        open={Boolean(detailEvent)}
        onClose={() => setDetailEvent(null)}
        title={detailEvent?.action_title_fa ?? detailEvent?.action ?? 'جزئیات رخداد'}
        subtitle={detailEvent?.jalali_timestamp}
        size="sm"
      >
        {detailEvent ? (
          <div className="stack">
            <div className="pf-kv">
              <span className="pf-kv__k">شناسه رویداد</span>
              <span className="pf-kv__v">
                <Ltr>{detailEvent.action}</Ltr>
              </span>
            </div>
            <div className="pf-kv">
              <span className="pf-kv__k">هدف</span>
              <span className="pf-kv__v">
                <Ltr>
                  {detailEvent.target_type} · {detailEvent.target_id ?? '—'}
                </Ltr>
              </span>
            </div>
            {detailEvent.details ? (
              <pre className="pf-json-box" dir="ltr">
                {JSON.stringify(detailEvent.details, null, 2)}
              </pre>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
