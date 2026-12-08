import { Link } from 'react-router';
import type { InstallationRequest } from '../../api/types';
import { faNum } from '../../lib/format';
import { isPendingInstallStatus } from '../../lib/slotStatus';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { Card, Ltr, Pill } from '../ui/primitives';

interface EmptyOrgStateProps {
  orgName: string;
  requests: InstallationRequest[];
  canRequestInstall: boolean;
}

/** Concept 5 Screen 14: New / empty organization dashboard with sensor pack illustration, 3-step onboarding, and pending request card. */
export function EmptyOrgState({ orgName, requests, canRequestInstall }: EmptyOrgStateProps) {
  const latestReq = requests[0] ?? null;

  return (
    <div className="db-empty">
      <div className="db-head">
        <div>
          <h1 className="db-head__title">راه‌اندازی پایش محیطی</h1>
          <p className="db-head__sub">{orgName} · هنوز جایگاه فعالی متصل نشده است</p>
        </div>
        <Pill tone="accent">سازمان جدید</Pill>
      </div>

      <section className="db-empty__hero" aria-labelledby="empty-hero-title" data-tour="dashboard-empty">
        <div className="db-empty__lead">
          <Pill tone="line">گام نخست پایش</Pill>
          <h2 id="empty-hero-title" className="db-empty__title">
            سازمان شما آماده اتصال اولین سنسورهاست
          </h2>
          <p className="db-empty__desc">
            در پارسنس، ابتدا نقاط پایش یا درخواست نصب ثبت می‌شوند و پس از استقرار سخت‌افزار ۴G/MQTT توسط کارشناس نصب،
            خوانش زنده دما، رطوبت و متریک‌های خودکار به‌صورت بلادرنگ روی این صفحه فعال خواهد شد.
          </p>
          <div className="db-empty__cta">
            <Link to="/install-requests" style={{ display: 'inline-flex', textDecoration: 'none' }}>
              <Button disabled={!canRequestInstall} title={!canRequestInstall ? 'نیازمند دسترسی اپراتور یا مالک' : undefined}>
                <Icon name="wrench" size="sm" />
                درخواست نصب سخت‌افزار جدید
              </Button>
            </Link>
            <Link to="/groups" style={{ display: 'inline-flex', textDecoration: 'none' }}>
              <Button variant="line">
                <Icon name="groups" size="sm" />
                تعریف گروه‌ها و نقاط
              </Button>
            </Link>
          </div>
        </div>

        <div className="db-empty__art" aria-hidden="true">
          <svg width="210" height="148" viewBox="0 0 210 148" fill="none">
            <rect x="18" y="34" width="118" height="92" rx="14" stroke="currentColor" strokeWidth="2" opacity="0.7" />
            <rect x="30" y="48" width="66" height="22" rx="6" fill="var(--accent-soft)" stroke="var(--accent-2)" strokeWidth="1.5" />
            <circle cx="114" cy="59" r="5" fill="var(--fill)" />
            <path d="M56 34V18M56 18C63 14 70 14 77 18M49 23C60 17 73 17 84 23" stroke="var(--accent-2)" strokeWidth="2" strokeLinecap="round" />
            <rect x="30" y="80" width="92" height="32" rx="8" stroke="currentColor" strokeOpacity="0.24" strokeDasharray="4 4" />
            <circle cx="46" cy="96" r="4" fill="var(--accent-2)" />
            <path d="M58 92H106M58 100H88" stroke="currentColor" strokeOpacity="0.45" strokeWidth="2" strokeLinecap="round" />
            <rect x="148" y="54" width="46" height="58" rx="10" fill="var(--surface-card)" stroke="var(--fill)" strokeWidth="2" />
            <rect x="157" y="64" width="10" height="10" rx="2" fill="var(--fill)" />
            <rect x="174" y="64" width="10" height="10" rx="2" fill="var(--fill)" />
            <rect x="157" y="81" width="10" height="10" rx="2" fill="var(--fill)" />
            <rect x="172" y="81" width="12" height="12" rx="2" fill="var(--accent-2)" />
            <path d="M157 101H184" stroke="currentColor" strokeOpacity="0.55" strokeWidth="2" strokeLinecap="round" />
          </svg>
        </div>
      </section>

      <section className="db-empty__steps" aria-label="مراحل راه‌اندازی">
        <article className="db-empty__step">
          <span className="db-empty__stepno">{faNum(1)}</span>
          <h3 style={{ margin: 0, fontSize: '14px', color: 'var(--text-strong)' }}>ثبت درخواست و تعریف گروه‌ها</h3>
          <p className="ps-hint" style={{ margin: 0 }}>
            تعداد سنسورهای مورد نیاز و نام سالن‌ها یا سردخانه‌ها را ثبت کنید تا پرونده نصب ایجاد شود.
          </p>
        </article>
        <article className="db-empty__step">
          <span className="db-empty__stepno">{faNum(2)}</span>
          <h3 style={{ margin: 0, fontSize: '14px', color: 'var(--text-strong)' }}>اعزام نصاب و اتصال <Ltr>MQTT</Ltr></h3>
          <p className="ps-hint" style={{ margin: 0 }}>
            تکنسین با شناسه سخت‌افزار و کد جایگاه دستگاه را روی شبکه پایدار <Ltr>4G</Ltr> متصل و آزمایش می‌کند.
          </p>
        </article>
        <article className="db-empty__step">
          <span className="db-empty__stepno">{faNum(3)}</span>
          <h3 style={{ margin: 0, fontSize: '14px', color: 'var(--text-strong)' }}>پایش زنده و تشخیص جهش سریع</h3>
          <p className="ps-hint" style={{ margin: 0 }}>
            بلافاصله آستانه‌های دما/رطوبت و شتاب تغییر سریع جهت پیشگیری از خطای سردخانه فعال می‌شوند.
          </p>
        </article>
      </section>

      <div className="db-empty__cols">
        {latestReq ? (
          <section className="db-req-card" aria-label="وضعیت درخواست نصب جاری">
            <div className="db-req-card__top">
              <strong>
                درخواست نصب <Ltr>{latestReq.code ?? latestReq.id}</Ltr>
              </strong>
              <span className="db-req-card__pill">
                {isPendingInstallStatus(latestReq.status) ? 'در انتظار بررسی' : latestReq.status}
              </span>
            </div>
            <p style={{ margin: 0, fontSize: '13px', lineHeight: 1.6 }}>
              تعداد درخواستی: <strong>{faNum(latestReq.requested_slot_count)}</strong> جایگاه · ثبت‌شده در{' '}
              {latestReq.created_jalali ?? 'امروز'}
            </p>
            {latestReq.notes ? (
              <p style={{ margin: 0, fontSize: '12.5px' }}>{latestReq.notes}</p>
            ) : null}
            <div>
              <Link to="/install-requests" style={{ display: 'inline-flex', textDecoration: 'none' }}>
                <Button variant="on-fill" size="sm">
                  پیگیری درخواست نصب
                  <Icon name="back" size="sm" />
                </Button>
              </Link>
            </div>
          </section>
        ) : null}

        <Card className="stack">
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <strong style={{ color: 'var(--text-strong)' }}>هشدارهای فعال</strong>
            <Pill tone="neutral">{faNum(0)} مورد</Pill>
          </div>
          <p className="ps-hint" style={{ margin: 0 }}>
            پس از نصب اولین جایگاه، هشدارهای آستانه، پایشگر قطع ارتباط و بی‌صداسازی نگهداری در اینجا نمایش داده می‌شوند.
          </p>
        </Card>

        <Card className="stack">
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <strong style={{ color: 'var(--text-strong)' }}>گروه‌ها و دسته‌بندی ناوگان</strong>
            <Pill tone="neutral">{faNum(0)} گروه</Pill>
          </div>
          <p className="ps-hint" style={{ margin: 0 }}>
            می‌توانید پیش از رسیدن سخت‌افزار، گروه‌های سالن یا شعبه را برای دسته‌بندی سریع‌تر آماده کنید.
          </p>
        </Card>
      </div>
    </div>
  );
}
