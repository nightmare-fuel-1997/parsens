import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import type {
  RecentExportItem,
  ReportMetric,
  ReportPreset,
  ReportSummaryResponse,
  SensorGroup,
  SensorSlot,
  SlotReportRow,
} from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useSupportSession } from '../auth/SupportSessionContext';
import { DailyRangeChart } from '../components/charts/DailyRangeChart';
import { Button } from '../components/ui/Button';
import { DataTable, type Column } from '../components/ui/DataTable';
import { Icon } from '../components/ui/Icon';
import { Ltr, Num, Pill, Skeleton } from '../components/ui/primitives';
import { useToast } from '../components/ui/Toast';
import { api, apiDownload } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { faNum, formatValue } from '../lib/format';
import { idKey, sameId } from '../lib/slotStatus';

type Granularity = 'daily' | 'hourly' | 'raw';
type ExportFormat = 'xlsx' | 'csv';
type ExportColKey = 'jalali' | 'tehran' | 'utc' | 'alerts' | 'drift';

const REPORT_PRESET_LABELS: Record<ReportPreset, string> = {
  today: 'امروز',
  '7d': '۷ روز اخیر',
  '30d': '۳۰ روز اخیر',
};

const EXPORT_COLUMN_OPTIONS: { key: ExportColKey; label: string; defaultOn: boolean }[] = [
  { key: 'jalali', label: 'تاریخ شمسی (جلالی)', defaultOn: true },
  { key: 'tehran', label: 'زمان محلی تهران', defaultOn: true },
  { key: 'utc', label: 'زمان جهانی (UTC)', defaultOn: true },
  { key: 'alerts', label: 'رخدادهای هشدار', defaultOn: true },
  { key: 'drift', label: 'اختلاف ساعت دستگاه', defaultOn: false },
];

export function ReportsPage() {
  const { user } = useAuth();
  const { session } = useSupportSession();
  const { push } = useToast();

  const [loading, setLoading] = useState(true);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [groups, setGroups] = useState<SensorGroup[]>([]);
  const [slots, setSlots] = useState<SensorSlot[]>([]);
  const [preset, setPreset] = useState<ReportPreset>('7d');
  const [scope, setScope] = useState<string>('all');
  const [metric, setMetric] = useState<ReportMetric>('temp');
  const [granularity, setGranularity] = useState<Granularity>('daily');
  const [summary, setSummary] = useState<ReportSummaryResponse | null>(null);

  const [exportFmt, setExportFmt] = useState<ExportFormat>('xlsx');
  const [cols, setCols] = useState<Record<ExportColKey, boolean>>({
    jalali: true,
    tehran: true,
    utc: true,
    alerts: true,
    drift: false,
  });
  const [exportBusy, setExportBusy] = useState(false);
  const [recentExports, setRecentExports] = useState<RecentExportItem[]>([]);

  const orgName = session?.orgName ?? user?.org_name ?? 'سازمان پارسنس';

  const loadMeta = useCallback(async (signal?: AbortSignal) => {
    const [gRes, sRes] = await Promise.allSettled([
      api<SensorGroup[]>('/groups/', { signal }),
      api<SensorSlot[]>('/slots/', { signal }),
    ]);
    if (signal?.aborted) return;
    const gList = gRes.status === 'fulfilled' && Array.isArray(gRes.value) ? gRes.value : [];
    const sList = sRes.status === 'fulfilled' && Array.isArray(sRes.value) ? sRes.value : [];
    setGroups(gList);
    setSlots(sList);
    setScope((prev) => {
      if (prev === 'all') return prev;
      if (gList.some((g) => sameId(g.id, prev)) || sList.some((s) => sameId(s.id, prev))) return prev;
      return 'all';
    });
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    setLoading(true);
    void loadMeta(ac.signal).finally(() => {
      if (!ac.signal.aborted) setLoading(false);
    });
    return () => ac.abort();
  }, [loadMeta]);

  const isGroupScope = useMemo(() => groups.some((g) => sameId(g.id, scope)), [groups, scope]);

  const scopedSlots = useMemo(() => {
    if (scope === 'all') return slots;
    if (isGroupScope) return slots.filter((s) => sameId(s.group_id, scope));
    return slots.filter((s) => sameId(s.id, scope));
  }, [slots, isGroupScope, scope]);

  useEffect(() => {
    const ac = new AbortController();
    const params = new URLSearchParams({
      preset,
      metric,
      granularity,
    });
    if (scope !== 'all') {
      if (isGroupScope) params.set('group_id', scope);
      else params.set('slot_id', scope);
    }
    setSummaryLoading(true);
    api<ReportSummaryResponse>(`/telemetry/report-summary/?${params.toString()}`, { signal: ac.signal })
      .then((res) => {
        if (!ac.signal.aborted) setSummary(res);
      })
      .catch(() => {
        if (!ac.signal.aborted) setSummary(null);
      })
      .finally(() => {
        if (!ac.signal.aborted) setSummaryLoading(false);
      });
    return () => ac.abort();
  }, [preset, metric, granularity, scope, isGroupScope]);

  const unit = metric === 'humidity' ? '%' : metric === 'pressure' ? 'hPa' : '°C';
  const metricTitle = metric === 'humidity' ? 'رطوبت نسبی' : metric === 'pressure' ? 'فشار محیط' : 'دما';
  const spanLabel = summary?.span_label ?? REPORT_PRESET_LABELS[preset];
  const dailyDays = summary?.days ?? [];
  const slotRows = summary?.slots ?? [];
  const summaryKpis = summary?.kpis ?? { avg: null, min: null, max: null, alerts: 0 };

  const toggleCol = (key: ExportColKey) => {
    setCols((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleDownload = async () => {
    const targetSlot = scopedSlots[0] ?? slots[0];
    if (!targetSlot) return;
    setExportBusy(true);
    try {
      const ext = exportFmt === 'xlsx' ? 'xlsx' : 'csv';
      const fallbackStart = new Date(
        Date.now() - (preset === 'today' ? 1 : preset === '7d' ? 7 : 30) * 86_400_000,
      ).toISOString();
      const startIso = encodeURIComponent(summary?.start_iso ?? fallbackStart);
      await apiDownload(
        `/slots/${targetSlot.id}/telemetry/export/?export_format=${exportFmt}&start=${startIso}`,
        `parsense-report-${targetSlot.code ?? targetSlot.id}-${preset}.${ext}`,
      );
      const grp = groups.find((g) => sameId(g.id, scope));
      const scopeName = grp ? grp.name : targetSlot.name;
      setRecentExports((prev) => [
        {
          id: `exp-${Date.now()}`,
          format: exportFmt.toUpperCase() as 'XLSX' | 'CSV',
          scope_label: `${scopeName} · اکنون`,
          created_jalali: 'اکنون',
        },
        ...prev.slice(0, 4),
      ]);
      push({
        title: `فایل ${exportFmt.toUpperCase()} آماده شد`,
        detail: `گزارش شمسی ${scopeName} دانلود شد.`,
        tone: 'fill',
      });
    } catch (e) {
      push({ title: 'خطا در تهیه خروجی', detail: errorMessage(e), tone: 'warn' });
    } finally {
      setExportBusy(false);
    }
  };

  const columns: Column<SlotReportRow>[] = [
    {
      key: 'slot',
      header: 'جایگاه',
      render: (r) => (
        <Link to={`/slots/${r.slot_id}`} className="rp-slot-link">
          {r.slot_name}
        </Link>
      ),
    },
    {
      key: 'avg',
      header: 'میانگین',
      render: (r) => <Num value={r.avg} unit={unit} digits={1} />,
    },
    {
      key: 'min',
      header: 'کمینه',
      render: (r) => <Num value={r.min} unit={unit} digits={1} />,
    },
    {
      key: 'max',
      header: 'بیشینه',
      render: (r) => <Num value={r.max} unit={unit} digits={1} />,
    },
    {
      key: 'breach',
      header: 'زمان خارج از حد',
      render: (r) => `${faNum(r.out_of_range_min)} دقیقه`,
    },
    {
      key: 'alerts',
      header: 'رخداد',
      render: (r) => <Pill tone={r.alert_count > 0 ? 'alert' : 'neutral'}>{faNum(r.alert_count)}</Pill>,
    },
    {
      key: 'completeness',
      header: 'داده',
      render: (r) => (
        <Pill tone={r.completeness_pct < 98 ? 'warn' : 'accent'}>
          <Ltr>{formatValue(r.completeness_pct, 1)}%</Ltr>
        </Pill>
      ),
    },
  ];

  if (loading) {
    return (
      <div className="rp-wrap" aria-busy="true">
        <div className="rp-head">
          <Skeleton width={240} height={28} />
          <Skeleton width={110} height={30} radius={99} />
        </div>
        <Skeleton height={116} radius={18} />
        <div className="rp-grid">
          <div className="rp-main-col">
            <Skeleton height={340} radius={18} />
            <Skeleton height={240} radius={18} />
          </div>
          <div className="rp-side-col">
            <Skeleton height={360} radius={18} />
            <Skeleton height={210} radius={18} />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="rp-wrap">
      <header className="rp-head">
        <div>
          <h1 className="rp-head__title">گزارش‌ها و خروجی شمسی</h1>
          <p className="rp-head__sub">
            {orgName} · تجمیع ساعتی و روزانه (به وقت تهران)
          </p>
        </div>
        <Pill tone="line">نگهداری داده خام: ۱۸۰ روز</Pill>
      </header>

      {/* Filter Card */}
      <section className="rp-filter-card" aria-label="فیلترهای گزارش‌گیری">
        <div className="rp-filter-row">
          <div className="rp-field">
            <span className="rp-field__lbl">بازه تاریخ شمسی</span>
            <div className="rp-span-box">
              <Icon name="clock" size="sm" />
              <span>{spanLabel}</span>
            </div>
          </div>

          <label className="rp-field">
            <span className="rp-field__lbl">دامنه</span>
            <select className="ps-input" value={scope} onChange={(e) => setScope(e.target.value)}>
              <option value="all">همه جایگاه‌ها ({faNum(slots.length)} جایگاه)</option>
              <optgroup label="گروه‌ها">
                {groups.map((g) => (
                  <option key={idKey(g.id)} value={idKey(g.id)}>
                    {g.name} ({faNum(slots.filter((s) => sameId(s.group_id, g.id)).length)} جایگاه)
                  </option>
                ))}
              </optgroup>
              <optgroup label="جایگاه‌ها">
                {slots.map((s) => (
                  <option key={idKey(s.id)} value={idKey(s.id)}>
                    {s.name} ({s.code})
                  </option>
                ))}
              </optgroup>
            </select>
          </label>

          <div className="rp-field" style={{ flex: '0 1 auto' }}>
            <span className="rp-field__lbl">کمیت</span>
            <div className="rp-pills-group" role="group" aria-label="انتخاب کمیت">
              {(
                [
                  ['temp', 'دما'],
                  ['humidity', 'رطوبت'],
                  ['pressure', 'فشار'],
                ] as [ReportMetric, string][]
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  aria-pressed={metric === k}
                  className={['rp-pill-btn', metric === k ? 'is-active' : ''].filter(Boolean).join(' ')}
                  onClick={() => setMetric(k)}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          <div className="rp-field" style={{ flex: '0 1 auto' }}>
            <span className="rp-field__lbl">تفکیک</span>
            <div className="rp-pills-group" role="group" aria-label="تفکیک زمانی">
              {(
                [
                  ['daily', 'روزانه'],
                  ['hourly', 'ساعتی'],
                  ['raw', 'خام'],
                ] as [Granularity, string][]
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  aria-pressed={granularity === k}
                  className={['rp-pill-btn', granularity === k ? 'is-active' : ''].filter(Boolean).join(' ')}
                  onClick={() => setGranularity(k)}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="rp-presets" role="group" aria-label="بازه‌های سریع شمسی">
          <span className="ps-hint" style={{ marginInlineEnd: 4 }}>بازه‌های سریع:</span>
          {(Object.keys(REPORT_PRESET_LABELS) as ReportPreset[]).map((key) => (
            <button
              key={key}
              type="button"
              aria-pressed={preset === key}
              className={['rp-preset-btn', preset === key ? 'is-active' : ''].filter(Boolean).join(' ')}
              onClick={() => setPreset(key)}
            >
              {REPORT_PRESET_LABELS[key]}
            </button>
          ))}
        </div>
      </section>

      {/* Main Content Grid */}
      <div className="rp-grid">
        <div className="rp-main-col">
          {/* Daily Range Chart + 4 KPIs */}
          <section className="rp-card" aria-label="نمودار میانگین، کمینه و بیشینه">
            <div className="rp-card__head">
              <h2>میانگین، کمینه و بیشینه روزانه {metricTitle}</h2>
              <span className="ps-hint">
                {granularity === 'raw' ? 'داده‌های خام' : granularity === 'hourly' ? 'تجمیع ساعتی' : 'تجمیع روزانه'}
              </span>
            </div>

            <div className="rp-kpis">
              <div className="rp-kpi">
                <span className="rp-kpi__lbl">میانگین بازه</span>
                <span className="rp-kpi__val">
                  <Num value={summaryKpis.avg} unit={unit} digits={1} />
                </span>
              </div>
              <div className="rp-kpi">
                <span className="rp-kpi__lbl">بیشینه</span>
                <span className="rp-kpi__val">
                  <Num value={summaryKpis.max} unit={unit} digits={1} />
                </span>
              </div>
              <div className="rp-kpi">
                <span className="rp-kpi__lbl">کمینه</span>
                <span className="rp-kpi__val">
                  <Num value={summaryKpis.min} unit={unit} digits={1} />
                </span>
              </div>
              <div className="rp-kpi rp-kpi--hot">
                <span className="rp-kpi__lbl">رخداد هشدار</span>
                <span className="rp-kpi__val">{faNum(summaryKpis.alerts)}</span>
              </div>
            </div>

            <DailyRangeChart
              days={dailyDays}
              threshold={
                summary?.threshold_value !== null && summary?.threshold_value !== undefined
                  ? { value: summary.threshold_value, label: 'آستانه هشدار' }
                  : undefined
              }
              unit={unit}
              ariaLabel={`میانگین و بازه ${metricTitle} در ${REPORT_PRESET_LABELS[preset]}`}
            />
            {summaryLoading ? <span className="ps-hint">در حال به‌روزرسانی داده‌ها…</span> : null}
          </section>

          {/* Slot Summary Table */}
          <section className="rp-card" aria-label="خلاصه جایگاه‌ها در بازه">
            <div className="rp-card__head">
              <h2>خلاصه جایگاه‌ها در بازه</h2>
              <span className="ps-hint">{spanLabel}</span>
            </div>

            <DataTable
              columns={columns}
              rows={slotRows}
              rowKey={(r) => r.slot_id}
              caption="خلاصه آماری جایگاه‌ها در بازه منتخب"
              empty={<div className="ps-notice ps-notice--info">جایگاهی با متریک انتخاب‌شده در این دامنه نیست.</div>}
              renderMobileCard={(r) => (
                <article className="rp-mcard">
                  <div className="rp-mcard__right">
                    <Link to={`/slots/${r.slot_id}`} className="rp-slot-link">
                      {r.slot_name}
                    </Link>
                    <span className="ps-hint">
                      بازه <Num value={r.min} digits={1} /> تا <Num value={r.max} unit={unit} digits={1} /> · داده{' '}
                      <Ltr>{formatValue(r.completeness_pct, 1)}%</Ltr>
                    </span>
                    <span className="ps-hint">{faNum(r.out_of_range_min)} دقیقه خارج از حد</span>
                  </div>
                  <div className="rp-mcard__left">
                    <strong style={{ fontSize: 16, color: 'var(--text-strong)' }}>
                      <Num value={r.avg} unit={unit} digits={1} />
                    </strong>
                    <Pill tone={r.alert_count > 0 ? 'alert' : 'neutral'}>{faNum(r.alert_count)} رخداد</Pill>
                  </div>
                </article>
              )}
            />
          </section>
        </div>

        {/* Side Column: Export & Retention Policy */}
        <aside className="rp-side-col" aria-label="تنظیمات خروجی و نگهداری داده">
          <section className="rp-card">
            <div className="rp-card__head">
              <h2>خروجی گزارش</h2>
              <Pill tone="line">{exportFmt.toUpperCase()}</Pill>
            </div>

            <div className="rp-formats" role="radiogroup" aria-label="قالب خروجی">
              <button
                type="button"
                role="radio"
                aria-checked={exportFmt === 'xlsx'}
                className={['rp-fmt-btn', exportFmt === 'xlsx' ? 'is-active' : ''].filter(Boolean).join(' ')}
                onClick={() => setExportFmt('xlsx')}
              >
                <strong><Ltr>XLSX</Ltr></strong>
                <span>Excel با برگه جداگانه هشدارها</span>
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={exportFmt === 'csv'}
                className={['rp-fmt-btn', exportFmt === 'csv' ? 'is-active' : ''].filter(Boolean).join(' ')}
                onClick={() => setExportFmt('csv')}
              >
                <strong><Ltr>CSV</Ltr></strong>
                <span>UTF-8 BOM برای پردازش خودکار</span>
              </button>
            </div>

            <div className="rp-opt-list">
              {EXPORT_COLUMN_OPTIONS.map((opt) => {
                const checked = cols[opt.key];
                return (
                  <button
                    key={opt.key}
                    type="button"
                    aria-pressed={checked}
                    className={['rp-opt', checked ? 'is-checked' : ''].filter(Boolean).join(' ')}
                    onClick={() => toggleCol(opt.key)}
                  >
                    <span>{opt.label}</span>
                    <span className="rp-opt__box" aria-hidden="true">
                      {checked ? <Icon name="check" size="sm" /> : null}
                    </span>
                  </button>
                );
              })}
            </div>

            <Button block loading={exportBusy} onClick={handleDownload}>
              <Icon name="download" size="sm" />
              دریافت فایل <Ltr>{exportFmt.toUpperCase()}</Ltr>
            </Button>

            <p className="ps-hint" style={{ margin: 0, lineHeight: 1.6 }}>
              <Icon name="info" size="sm" /> خروجی فقط شامل جایگاه‌هایی است که دسترسی شما به آن‌ها مجاز است.
            </p>
          </section>

          <section className="rp-card">
            <div className="rp-card__head">
              <h2>نگهداری داده</h2>
              <Pill tone="neutral">TimescaleDB</Pill>
            </div>

            <div className="rp-ret-list">
              <div className="rp-ret-item">
                <span className="rp-ret-item__ico" aria-hidden="true">
                  <Icon name="pulse" size="sm" />
                </span>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '13px', color: 'var(--text-strong)' }}>داده خام دقیقه‌ای</div>
                  <div className="ps-hint">فشرده‌سازی پس از ۹۰ روز · حذف پس از ۱۸۰ روز</div>
                </div>
              </div>
              <div className="rp-ret-item">
                <span className="rp-ret-item__ico" aria-hidden="true">
                  <Icon name="chart" size="sm" />
                </span>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '13px', color: 'var(--text-strong)' }}>تجمیع ساعتی و روزانه</div>
                  <div className="ps-hint">نگهداری دائمی با شاخص واریانس بالا</div>
                </div>
              </div>
            </div>

            <div className="rp-exports">
              {recentExports.length === 0 ? (
                <span className="ps-hint">هنوز خروجی در این نشست دریافت نشده است.</span>
              ) : (
                recentExports.map((exp) => (
                  <div key={exp.id} className="rp-export-row">
                    <Ltr>{exp.format}</Ltr>
                    <span>{exp.scope_label}</span>
                  </div>
                ))
              )}
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
