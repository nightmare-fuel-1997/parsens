import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation } from 'react-router';
import { useAuth } from '../auth/AuthContext';
import type { MfaSetupResponse } from '../auth/types';
import { AuthMobileHero, AuthSteps, KashiBackdrop } from '../components/auth/AuthChrome';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';
import { OtpInput } from '../components/ui/OtpInput';
import { Ltr } from '../components/ui/primitives';
import { ThemeToggle } from '../components/ui/ThemeToggle';
import { useToast } from '../components/ui/Toast';
import { errorMessage } from '../lib/errors';
import { faNum, jalaliDate, mmss, toLatinDigits } from '../lib/format';

interface RoutePrefill {
  identifier?: string;
  secret?: string;
  enrolled?: boolean;
  from?: string;
}

const STAFF_STEPS = [
  { label: 'ایمیل و رمز عبور' },
  { label: 'کد TOTP' },
];

const MAX_ATTEMPTS = 5;

const STAFF_ROLES_INFO = [
  {
    key: 'admin',
    title: 'مدیر پلتفرم',
    sub: 'مدیریت کارکنان، سازمان‌ها و تنظیمات پلتفرم',
    icon: 'shield' as const,
  },
  {
    key: 'support',
    title: 'پشتیبانی',
    sub: 'تأیید درخواست نصب و جلسه پشتیبانی',
    icon: 'headset' as const,
  },
  {
    key: 'hardware',
    title: 'سخت‌افزار',
    sub: 'ثبت، تعویض و بازنشستگی سنسورپک‌ها',
    icon: 'chip' as const,
  },
  {
    key: 'installer',
    title: 'نصاب',
    sub: 'نصب در محل با جلسه نصب ۱۵ دقیقه‌ای',
    icon: 'wrench' as const,
  },
];

export function StaffLoginPage() {
  const { loginWithPassword, setupMfa, confirmMfa } = useAuth();
  const { push } = useToast();
  const location = useLocation();
  const prefill = (location.state as RoutePrefill | null) ?? null;

  const [identifier, setIdentifier] = useState(prefill?.identifier ?? '');
  const [secret, setSecret] = useState(prefill?.secret ?? '');
  const [step, setStep] = useState<'credentials' | 'totp'>(
    prefill?.identifier && prefill?.secret && prefill.enrolled !== undefined ? 'totp' : 'credentials',
  );
  const [enrolled, setEnrolled] = useState<boolean>(prefill?.enrolled ?? true);
  const [enrollment, setEnrollment] = useState<MfaSetupResponse | null>(null);
  const [useRecovery, setUseRecovery] = useState(false);
  const [totpCode, setTotpCode] = useState('');
  const [recoveryCode, setRecoveryCode] = useState('');
  const [attemptsLeft, setAttemptsLeft] = useState(MAX_ATTEMPTS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000));

  useEffect(() => {
    const id = window.setInterval(() => setNowSec(Math.floor(Date.now() / 1000)), 1000);
    return () => window.clearInterval(id);
  }, []);

  const id = toLatinDigits(identifier.trim());
  const windowLeft = 30 - (nowSec % 30);
  const windowPct = Math.round((windowLeft / 30) * 100);
  const todayLabel = jalaliDate.format(new Date());

  // If redirected with enrolled=false, fetch initial TOTP enrollment secret automatically.
  useEffect(() => {
    if (step !== 'totp' || enrolled || enrollment || !id || !secret) return;
    void setupMfa(id, secret)
      .then(setEnrollment)
      .catch((e: unknown) => setError(errorMessage(e)));
  }, [step, enrolled, enrollment, id, secret, setupMfa]);

  const handleCredentials = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await loginWithPassword(id, secret);
      if (r.ok) {
        // <PublicOnly> handles redirecting authenticated staff/tenant users cleanly without racing navigate().
        return;
      }
      if (r.mfaRequired) {
        setEnrolled(r.enrolled);
        setTotpCode('');
        setRecoveryCode('');
        setAttemptsLeft(MAX_ATTEMPTS);
        if (!r.enrolled) {
          const setup = await setupMfa(id, secret);
          setEnrollment(setup);
        }
        setStep('totp');
      }
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleVerifyTotp = async (submittedCode?: string) => {
    const code = toLatinDigits((useRecovery ? recoveryCode : submittedCode ?? totpCode).trim());
    if (!code) return;
    setBusy(true);
    setError(null);
    try {
      if (!enrolled) {
        await confirmMfa(id, secret, code);
      }
      const r = await loginWithPassword(id, secret, code);
      if (r.ok) {
        return;
      }
      setAttemptsLeft((prev) => Math.max(0, prev - 1));
      setError('کد TOTP واردشده نادرست است یا پنجره‌ی ۳۰ ثانیه‌ای آن گذشته است.');
      setTotpCode('');
    } catch (err) {
      setAttemptsLeft((prev) => Math.max(0, prev - 1));
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const resetAccount = () => {
    setStep('credentials');
    setTotpCode('');
    setRecoveryCode('');
    setEnrollment(null);
    setUseRecovery(false);
    setError(null);
  };

  const copySecret = () => {
    if (!enrollment?.secret) return;
    void navigator.clipboard?.writeText(enrollment.secret);
    push({ title: 'کلید مخفی کپی شد', detail: 'آن را در برنامه‌ی احراز هویت وارد کنید.' });
  };

  return (
    <div className="lg">
      <AuthMobileHero subtitle="کنسول کارکنان پلتفرم" pillText="ورود کارکنان" />

      <section className="lg-card" aria-labelledby="slg-title">
        <div className="lg-card__head">
          <div className="lg-brand">
            <span className="lg-mark" aria-hidden="true">
              <Icon name="pulse" size="lg" />
            </span>
            <div>
              <div className="lg-brand__title">پارسنس</div>
              <div className="lg-brand__sub">کنسول کارکنان پلتفرم</div>
            </div>
          </div>
          <ThemeToggle />
        </div>

        {step === 'totp' ? <AuthSteps steps={STAFF_STEPS} current={1} /> : null}

        <div className="lg-title-block">
          <h1 id="slg-title">ورود کارکنان پلتفرم</h1>
          <p>
            {step === 'credentials'
              ? 'ورود کارکنان با ایمیل یا نام کاربری و رمز عبور انجام می‌شود. در صورت فعال بودن TOTP، کد ۶ رقمی پرسیده می‌شود.'
              : enrolled
                ? 'کد ۶ رقمی برنامه‌ی احراز هویت خود را وارد کنید.'
                : 'احراز هویت دومرحله‌ای برای این حساب هنوز ثبت نشده؛ کلید زیر را در برنامه اضافه کنید.'}
          </p>
        </div>

        {step === 'credentials' ? (
          <form className="lg-form" onSubmit={(e) => void handleCredentials(e)} noValidate>
            <label className="ps-field">
              <span className="ps-field__label">ایمیل یا شناسه‌ی کارکنان</span>
              <div className="lg-input-wrap">
                <span className="lg-input-wrap__ico" aria-hidden="true">
                  <Icon name="mail" />
                </span>
                <input
                  className="lg-input-el"
                  dir="auto"
                  autoComplete="username"
                  placeholder="support@parsense.ir"
                  value={identifier}
                  onChange={(e) => setIdentifier(e.target.value)}
                  required
                />
              </div>
            </label>

            <label className="ps-field">
              <span className="ps-field__label">رمز عبور</span>
              <div className="lg-input-wrap">
                <span className="lg-input-wrap__ico" aria-hidden="true">
                  <Icon name="lock" />
                </span>
                <input
                  className="lg-input-el"
                  type="password"
                  dir="ltr"
                  autoComplete="current-password"
                  value={secret}
                  onChange={(e) => setSecret(e.target.value)}
                  required
                />
              </div>
            </label>

            <Button type="submit" block loading={busy} disabled={!id || !secret}>
              ورود به کنسول پلتفرم
              <Icon name="back" size="sm" />
            </Button>
          </form>
        ) : (
          <form
            className="lg-form"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              void handleVerifyTotp();
            }}
          >
            <div className="ps-field">
              <div className="lg-label-row">
                <span className="ps-field__label">ایمیل کارکنان</span>
                <button type="button" className="lg-link" onClick={resetAccount}>
                  تغییر حساب
                </button>
              </div>
              <div className="lg-input-wrap lg-input-wrap--locked">
                <span className="lg-input-wrap__ico" aria-hidden="true">
                  <Icon name="mail" />
                </span>
                <span className="lg-input-el" style={{ display: 'flex', alignItems: 'center' }}>
                  <Ltr>{id}</Ltr>
                </span>
                <span className="lg-verified-tag">
                  <Icon name="check" size="sm" />
                  رمز تأیید شد
                </span>
              </div>
            </div>

            {!enrolled && enrollment ? (
              <div className="lg-secret">
                <span className="ps-field__label">راه‌اندازی نخستین کد TOTP</span>
                <p className="ps-hint">این کلید را در Google Authenticator یا اپلیکیشن TOTP خود اضافه کنید:</p>
                <div className="lg-secret__code">
                  <Ltr>{enrollment.secret}</Ltr>
                  <Button variant="ghost" size="sm" onClick={copySecret}>
                    <Icon name="copy" size="sm" />
                    کپی
                  </Button>
                </div>
              </div>
            ) : null}

            {!useRecovery ? (
              <>
                <OtpInput
                  label="کد TOTP برنامه‌ی احراز هویت"
                  value={totpCode}
                  onChange={setTotpCode}
                  onComplete={(v) => void handleVerifyTotp(v)}
                  autoFocus
                  disabled={busy}
                />

                <div className="lg-meta-row">
                  <span className="lg-meta-i">
                    <Icon name="clock" size="sm" />
                    <span>
                      کد فعلی تا <Ltr>{mmss(windowLeft)}</Ltr> معتبر است
                    </span>
                  </span>
                  <span>
                    پنجره‌ی ۳۰ ثانیه‌ای · {faNum(attemptsLeft)} تلاش از ۵ باقی‌مانده
                  </span>
                </div>

                <div className="lg-window" aria-hidden="true">
                  <span className="lg-window__bar" style={{ width: `${windowPct}%` }} />
                </div>
              </>
            ) : (
              <label className="ps-field">
                <span className="ps-field__label">کد بازیابی اضطراری</span>
                <div className="lg-input-wrap">
                  <span className="lg-input-wrap__ico" aria-hidden="true">
                    <Icon name="key" />
                  </span>
                  <input
                    className="lg-input-el"
                    dir="ltr"
                    placeholder="XXXX-XXXX"
                    value={recoveryCode}
                    onChange={(e) => setRecoveryCode(e.target.value)}
                    autoFocus
                  />
                </div>
              </label>
            )}

            <Button
              type="submit"
              block
              loading={busy}
              disabled={useRecovery ? recoveryCode.trim().length < 4 : totpCode.length < 6}
            >
              {enrolled ? 'تأیید و ورود به کنسول' : 'فعال‌سازی TOTP و ورود'}
              <Icon name="back" size="sm" />
            </Button>

            {enrolled ? (
              <div className="lg-alt">
                <span>{useRecovery ? 'بازگشت به ورود با کد لحظه‌ای:' : 'به برنامه‌ی احراز هویت دسترسی ندارید؟'}</span>
                <button
                  type="button"
                  className="lg-link"
                  onClick={() => {
                    setUseRecovery((v) => !v);
                    setError(null);
                  }}
                >
                  <Icon name={useRecovery ? 'shield' : 'key'} size="sm" />
                  {useRecovery ? 'استفاده از کد TOTP' : 'استفاده از کد بازیابی'}
                </button>
              </div>
            ) : null}
          </form>
        )}

        <div className="lg-note">
          <Icon name="shield" size="sm" />
          <span>
            ورود به داده‌های هر سازمان فقط از راه یک جلسه پشتیبانی ثبت‌شده و محدود به همان سازمان انجام
            می‌شود.
          </span>
        </div>

        {error ? (
          <div role="alert" className="ps-notice ps-notice--warn">
            {error}
          </div>
        ) : null}

        <footer className="lg-foot">
          <Link to="/login" className="lg-foot__link">
            <Icon name="logout" size="sm" />
            <span>بازگشت به ورود اعضای سازمان</span>
          </Link>
          <span>{todayLabel}</span>
        </footer>
      </section>

      <aside className="lg-side" aria-label="معرفی کنسول کارکنان">
        <KashiBackdrop />
        <div className="lg-side__top">
          <span className="lg-side__pill">
            <span className="lg-side__dot" aria-hidden="true" />
            <span>کنسول پلتفرم |</span>
            <Ltr>TOTP اختیاری</Ltr>
          </span>
          <span className="lg-side__pill">به وقت تهران</span>
        </div>

        <div className="lg-side__body">
          <h2>ورود امن کارکنان پارسنس، با ثبت هر اقدام</h2>
          <p>احراز هویت دومرحله‌ای (TOTP) به‌صورت اختیاری در پنل قابل فعال‌سازی است.</p>
        </div>

        <div className="lg-side__bottom">
          <div className="lg-roles">
            {STAFF_ROLES_INFO.map((r) => (
              <div key={r.key} className="lg-showcase-card">
                <div className="lg-showcase-card__top">
                  <div className="lg-showcase-card__ico" aria-hidden="true">
                    <Icon name={r.icon} />
                  </div>
                  <span className="lg-showcase-card__tag">
                    <Ltr>{r.key}</Ltr>
                  </span>
                </div>
                <div className="lg-showcase-card__title">{r.title}</div>
                <div className="lg-showcase-card__sub">{r.sub}</div>
              </div>
            ))}
          </div>

          <span className="lg-side__pill" style={{ alignSelf: 'flex-start' }}>
            <Icon name="list" size="sm" />
            <span>همه‌ی اقدامات کارکنان در ثبت وقایع ذخیره می‌شود</span>
          </span>
        </div>
      </aside>

      <section className="lg-mcards" aria-hidden="true">
        <div className="lg-mcards__head">
          <span>نقش‌های کارکنان</span>
          <span>ورود دومرحله‌ای اختیاری</span>
        </div>
        <div className="lg-mcards__grid-2">
          {STAFF_ROLES_INFO.map((r) => (
            <div key={r.key} className="lg-mcard">
              <div className="lg-showcase-card__top">
                <span className="lg-mcard__ico">
                  <Icon name={r.icon} size="sm" />
                </span>
                <Ltr className="ps-pill ps-pill--neutral">{r.key}</Ltr>
              </div>
              <span className="lg-mcard__title">{r.title}</span>
              <span className="lg-mcard__sub">{r.sub}</span>
            </div>
          ))}
        </div>
      </section>

      <footer className="lg-mfoot">
        <span>{todayLabel}</span>
        <span>به وقت تهران</span>
      </footer>
    </div>
  );
}
