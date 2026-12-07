import { useState } from 'react';
import { DailyRangeChart, type DailyRangePoint } from '../components/charts/DailyRangeChart';
import { Sparkline } from '../components/charts/Sparkline';
import { StackedBars, type StackedDay } from '../components/charts/StackedBars';
import { ThresholdChart, type ChartPoint } from '../components/charts/ThresholdChart';
import { SessionBar } from '../components/session/SessionBar';
import { ConnectionBanner } from '../components/states/ConnectionBanner';
import { EmptyState } from '../components/states/EmptyState';
import { Button } from '../components/ui/Button';
import { DataTable, type Column } from '../components/ui/DataTable';
import { KpiStat } from '../components/ui/KpiStat';
import { Modal } from '../components/ui/Modal';
import { Card, Ltr, Num, Pill } from '../components/ui/primitives';
import { SlotEdgeRail, StatusRail } from '../components/ui/StatusRail';
import { Stepper } from '../components/ui/Stepper';
import { useToast } from '../components/ui/Toast';
import { faNum } from '../lib/format';
import { useLive } from '../lib/LiveContext';

interface DemoSlot {
  id: number;
  name: string;
  group: string;
  hwId: string;
  temp: number | null;
  status: string;
  rail: 'fill' | 'accent2' | 'ink' | 'warn' | 'dashed';
}

const DEMO_SLOTS: DemoSlot[] = [
  { id: 1, name: 'سالن انجماد ۲', group: 'سردخانه مرکزی تهران', hwId: 'SP-260108', temp: -14.2, status: 'TIER 2', rail: 'fill' },
  { id: 2, name: 'موتورخانه شماره ۴', group: 'ایستگاه ساری', hwId: 'SP-260042', temp: 26.8, status: 'Auto-RoC', rail: 'accent2' },
  { id: 3, name: 'تأسیسات بویلر شرق', group: 'ایستگاه ساری', hwId: 'SP-260055', temp: null, status: 'LOS', rail: 'ink' },
  { id: 4, name: 'پست فشارشکن غربی', group: 'ایستگاه ساری', hwId: 'SP-260088', temp: 18.4, status: 'FAULT', rail: 'warn' },
];

const CHART_POINTS: ChartPoint[] = [
  { label: '18:00', value: 23.4 },
  { label: '19:00', value: 23.8 },
  { label: '20:00', value: 24.1 },
  { label: '21:00', value: 25.0 },
  { label: '21:47', value: 26.8 },
  { label: '22:15', value: null },
  { label: '22:45', value: null },
  { label: '23:05', value: null },
];

const STACKED_DAYS: StackedDay[] = [
  { label: '۲۷ آبان', tier1: 2, tier23: 1, rocLos: 0 },
  { label: '۲۸ آبان', tier1: 1, tier23: 0, rocLos: 1 },
  { label: '۲۹ آبان', tier1: 3, tier23: 1, rocLos: 1 },
  { label: '۳۰ آبان', tier1: 2, tier23: 0, rocLos: 0 },
  { label: '۱ آذر', tier1: 1, tier23: 1, rocLos: 1 },
  { label: '۲ آذر', tier1: 2, tier23: 0, rocLos: 1 },
  { label: '۳ آذر', tier1: 3, tier23: 1, rocLos: 1 },
];

const DAILY_POINTS: DailyRangePoint[] = [
  { label: '۲۹ آبان', min: 20.1, avg: 22.8, max: 25.6, alerts: 0 },
  { label: '۳۰ آبان', min: 21.0, avg: 23.4, max: 26.2, alerts: 1 },
  { label: '۱ آذر', min: 21.4, avg: 24.1, max: 27.9, alerts: 1 },
  { label: '۲ آذر', min: 22.0, avg: 25.2, max: 28.8, alerts: 2 },
  { label: '۳ آذر', min: 23.1, avg: 25.9, max: 29.1, alerts: 1 },
];

const INSTALL_STEPS = [
  { id: '1', title: 'ثبت درخواست', subtitle: 'تأیید مالک' },
  { id: '2', title: 'بررسی پلتفرم', subtitle: 'ارجاع به نصاب' },
  { id: '3', title: 'نشست ۱۵ دقیقه‌ای', subtitle: 'installer_session' },
  { id: '4', title: 'نصب و اتصال', subtitle: 'DeviceUnit' },
  { id: '5', title: 'آزمون ۴۰۴/بوق', subtitle: 'گارد ۵۵ ثانیه' },
  { id: '6', title: 'تحویل نهایی', subtitle: 'PROVISIONED' },
];

/** Internal component & contrast verification surface (mounted in DEV only). */
export function DevKitPage() {
  const { push } = useToast();
  const { simulateDisconnect } = useLive();
  const [modalOpen, setModalOpen] = useState(false);
  const [selectedId, setSelectedId] = useState<number>(1);
  const [sessEndsAt] = useState(() => new Date(Date.now() + 18 * 60 * 1000).toISOString());
  const [sessStartedAt] = useState(() => new Date(Date.now() - 12 * 60 * 1000).toISOString());

  const cols: Column<DemoSlot>[] = [
    {
      key: 'name',
      header: 'جایگاه',
      render: (r) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <SlotEdgeRail tone={r.rail} />
          <div>
            <strong>{r.name}</strong>
            <div className="ps-hint">{r.group}</div>
          </div>
        </div>
      ),
    },
    { key: 'hw', header: 'سخت‌افزار', render: (r) => <Ltr>{r.hwId}</Ltr> },
    {
      key: 'temp',
      header: 'دما',
      render: (r) => <Num value={r.temp} unit="°C" />,
    },
    {
      key: 'trend',
      header: 'روند',
      hideOnMobileCard: true,
      render: () => <Sparkline values={[22.1, 22.8, 23.2, null, 25.4, 26.8]} />,
    },
    {
      key: 'status',
      header: 'وضعیت',
      render: (r) => (
        <Pill tone={r.status === 'LOS' ? 'line' : r.status === 'FAULT' ? 'warn' : 'alert'}>
          <Ltr>{r.status}</Ltr>
        </Pill>
      ),
    },
  ];

  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className="page-head">
        <div>
          <h1>کیت کامپوننت‌های مشترک (فاز ۰)</h1>
          <p className="ps-hint">آزمون یکپارچه‌ی توکن‌های روشن/شب، چیدمان موبایل، نمودار با فاصله‌ی بی‌داده و SessionBar</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <Button size="sm" variant="line" onClick={() => simulateDisconnect()}>
            شبیه‌سازی قطع WS
          </Button>
          <Button size="sm" variant="ghost" onClick={() => push({ title: 'اعلان نمونه', detail: 'ثبت رویداد در کارکرد فاز ۰' })}>
            نمایش Toast
          </Button>
          <Button size="sm" onClick={() => setModalOpen(true)}>
            باز کردن Modal
          </Button>
        </div>
      </div>

      <Card style={{ padding: 0, overflow: 'hidden' }}>
        <SessionBar
          staffName="نگار رستمی"
          role="support"
          ticket="تیکت ۴۸۲۱"
          reason="بررسی هشدار Tier 2 سالن انجماد ۲"
          startedAt={sessStartedAt}
          endsAt={sessEndsAt}
          mode="read_only"
          pendingOwnerApproval
          onEnd={() => push({ title: 'پایان جلسه (نمونه)', tone: 'warn' })}
        />
      </Card>

      <ConnectionBanner variant="ws" reconnectInSec={8} lastUpdatedAt={Date.now() - 120_000} onRetry={() => push({ title: 'تلاش دوباره برای اتصال' })} />
      <ConnectionBanner variant="session" onRelogin={() => push({ title: 'هدایت به صفحه ورود', tone: 'fill' })} />

      <div className="dash-grid">
        <KpiStat label="کل جایگاه‌ها" value={faNum(13)} sub="۳ گروه تأسیسات" />
        <KpiStat label="آنلاین" value={faNum(11)} sub={<Ltr>84.6%</Ltr>} />
        <KpiStat label="هشدار فعال" value={faNum(4)} sub="۱ مورد Tier 2" hot />
        <KpiStat label="قطع (LOS)" value={faNum(1)} sub="موتورخانه ۴" />
      </div>

      <Card className="stack">
        <div className="page-head">
          <h2>نمودار با فاصله‌ی بی‌داده (<Ltr>ThresholdChart + GapBand</Ltr>)</h2>
          <Button locked size="sm">
            تغییر آستانه (فقط خواندنی)
          </Button>
        </div>
        <ThresholdChart
          points={CHART_POINTS}
          threshold={{ value: 28.0, label: 'حد هشدار' }}
          rocRanges={[{ startIdx: 3, endIdx: 4 }]}
          gapRanges={[{ startIdx: 4, endIdx: 7 }]}
          ariaLabel="نمودار نمونه با قطع ارتباط واقعی"
        />
      </Card>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 14 }}>
        <Card className="stack">
          <h3>روند ۷ روزه (<Ltr>StackedBars</Ltr>)</h3>
          <StackedBars days={STACKED_DAYS} ariaLabel="توزیع ۷ روزه رخدادها" />
        </Card>
        <Card className="stack">
          <h3>بازه روزانه (<Ltr>DailyRangeChart</Ltr>)</h3>
          <DailyRangeChart days={DAILY_POINTS} threshold={{ value: 28.0, label: 'حد بالا' }} ariaLabel="نمودار بازه روزانه" />
        </Card>
      </div>

      <Card className="stack">
        <h3>مراحل نصب (<Ltr>Stepper</Ltr>) و نوار ترکیب (<Ltr>StatusRail</Ltr>)</h3>
        <StatusRail
          ariaLabel="ترکیب وضعیت جایگاه‌ها"
          segments={[
            { tone: 'accent', count: 8, label: 'عادی' },
            { tone: 'fill', count: 2, label: 'هشدار' },
            { tone: 'ink', count: 1, label: 'LOS' },
            { tone: 'dashed', count: 1, label: 'در انتظار نصب' },
          ]}
        />
        <Stepper steps={INSTALL_STEPS} current={2} />
      </Card>

      <Card className="stack">
        <h3>جدول جایگاه‌ها (<Ltr>DataTable</Ltr>)</h3>
        <DataTable
          columns={cols}
          rows={DEMO_SLOTS}
          rowKey={(r) => r.id}
          selectedKey={selectedId}
          onRowClick={(r) => setSelectedId(r.id)}
          caption="فهرست جایگاه‌های نمونه"
        />
      </Card>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
        <EmptyState
          size="page"
          title="هنوز سنسورپکی به این سازمان متصل نشده"
          description="پس از ثبت درخواست نصب و اتمام کار نصاب، داده‌های زنده اینجا ظاهر می‌شوند."
          primary={{ label: 'ثبت درخواست نصب', onClick: () => push({ title: 'فرم درخواست نصب' }) }}
          secondary={{ label: 'دعوت از اعضا', onClick: () => push({ title: 'فرم دعوت عضو' }) }}
        />
        <Card className="stack">
          <h3>حالت خالی ویجت</h3>
          <EmptyState size="widget" title="هشدارهای باز: هیچ هشداری نیست" />
        </Card>
      </div>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="مودال / شیت موبایل نمونه"
        subtitle="در موبایل به صورت خودکار به BottomSheet تبدیل می‌شود"
        footer={
          <>
            <Button variant="line" size="sm" onClick={() => setModalOpen(false)}>
              بستن
            </Button>
            <Button size="sm" onClick={() => setModalOpen(false)}>
              تأیید
            </Button>
          </>
        }
      >
        <p>این پنجره بر پایه‌ی توکن‌های دو تم کتان/آبی کاشی و شیشه‌دودی مریم‌گلی ساخته شده است.</p>
      </Modal>
    </div>
  );
}
