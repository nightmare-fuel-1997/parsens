import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthContext';
import { setPendingStaffAuth } from '../auth/pendingStaffAuth';
import { orgRoleLabel } from '../auth/permissions';
import { AuthMobileHero, AuthSteps, KashiBackdrop } from '../components/auth/AuthChrome';
import { ConnectionBanner } from '../components/states/ConnectionBanner';
import { Button } from '../components/ui/Button';
import { Icon } from '../components/ui/Icon';
import { OtpInput } from '../components/ui/OtpInput';
import { Ltr, Pill } from '../components/ui/primitives';
import { SegmentedControl } from '../components/ui/SegmentedControl';
import { ThemeToggle } from '../components/ui/ThemeToggle';
import { ApiError } from '../lib/api';
import { errorMessage, retryAfterSec } from '../lib/errors';
import { faNum, jalaliDate, mmss, toLatinDigits } from '../lib/format';
import { useCountdown } from '../lib/useCountdown';

type Mode = 'password' | 'otp';
const MODES = [
  { value: 'password', label: 'رمز عبور' },
  { value: 'otp', label: 'کد یک‌بارمصرف' },
] as const;

const LOGIN_STEPS = [
  { label: 'شماره یا ایمیل' },
  { label: 'تأیید کد' },
  { label: 'انتخاب سازمان' },
];

const RESEND_COOLDOWN_SEC = 60;
const MAX_ATTEMPTS = 5;

export function LoginPage() {
  const {
    user,
    status,
    sessionExpired,
    pendingOrgs,
    loginWithPassword,
    requestOtp,
    verifyOtp,
    confirmOrg,
    cancelOrgSelection,
    dismissSessionExpired,
  } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? '/';

  const [mode, setMode] = useState<Mode>('password');
  const [identifier, setIdentifier] = useState('');
  const [secret, setSecret] = useState('');
  const [channel, setChannel] = useState<'sms' | 'email' | null>(null);
  const [otpSent, setOtpSent] = useState<{ channel: 'sms' | 'email'; expiresAt: number } | null>(null);
  const [code, setCode] = useState('');
  const [attemptsLeft, setAttemptsLeft] = useState(MAX_ATTEMPTS);
  const [resendAt, setResendAt] = useState<number | null>(null);
  const [selectedOrgId, setSelectedOrgId] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const resendLeft = useCountdown(resendAt);
  const expiresLeft = useCountdown(otpSent?.expiresAt ?? null);
  const id = toLatinDigits(identifier.trim());
  const effectiveChannel: 'sms' | 'email' = channel ?? (id.includes('@') ? 'email' : 'sms');

  useEffect(() => {
    if (status === 'selecting_org' && pendingOrgs.length > 0) {
      setSelectedOrgId((prev) => prev || user?.org_id || pendingOrgs[0].org_id);
    }
  }, [status, pendingOrgs, user?.org_id]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorMessage(e));
      const wait = e instanceof ApiError ? retryAfterSec(e.body) : null;
      if (wait) setResendAt(Date.now() + wait * 1000);
    } finally {
      setBusy(false);
    }
  }

  const changeMode = (m: Mode) => {
    setMode(m);
    setError(null);
    setOtpSent(null);
    setCode('');
    setAttemptsLeft(MAX_ATTEMPTS);
  };

  const submitPassword = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await loginWithPassword(id, secret);
      if (!r.ok && r.mfaRequired) {
        setPendingStaffAuth({ identifier: id, secret, enrolled: r.enrolled });
        navigate('/staff/login', {
          replace: true,
          state: { from },
        });
        return;
      }
      // Note: successful interactive login flips auth status to 'authenticated' or 'selecting_org';
      // <PublicOnly> handles redirecting authenticated users cleanly without racing navigate().
    });
  };

  const sendOtp = (forcedChannel?: 'sms' | 'email') =>
    run(async () => {
      const ch = forcedChannel ?? effectiveChannel;
      const r = await requestOtp(id, ch);
      setOtpSent({ channel: r.channel, expiresAt: Date.now() + r.expires_in_sec * 1000 });
      setCode('');
      setAttemptsLeft(MAX_ATTEMPTS);
      setResendAt(Date.now() + RESEND_COOLDOWN_SEC * 1000);
    });

  const submitOtp = (value: string) =>
    run(async () => {
      try {
        await verifyOtp(id, value);
      } catch (e) {
        setAttemptsLeft((prev) => Math.max(0, prev - 1));
        throw e;
      }
    });

  const submitOrgSelection = (e: FormEvent) => {
    e.preventDefault();
    if (!selectedOrgId) return;
    void run(async () => {
      await confirmOrg(selectedOrgId);
    });
  };

  const stepIndex = status === 'selecting_org' ? 2 : mode === 'otp' && otpSent ? 1 : 0;
  const todayLabel = jalaliDate.format(new Date());

  return (
    <div className="lg">
      <AuthMobileHero subtitle="پایش محیطی بلادرنگ" pillText="سرویس فعال" />

      <section className="lg-card" aria-labelledby="lg-title">
        <div className="lg-card__head">
          <div className="lg-brand">
            <span className="lg-mark" aria-hidden="true">
              <Icon name="pulse" size="lg" />
            </span>
            <div>
              <div className="lg-brand__title">پارسنس</div>
              <div className="lg-brand__sub">پایش محیطی بلادرنگ</div>
            </div>
          </div>
          <ThemeToggle />
        </div>

        <AuthSteps steps={LOGIN_STEPS} current={stepIndex} />

        {sessionExpired ? (
          <div style={{ marginBottom: 12 }}>
            <ConnectionBanner variant="session" onRelogin={dismissSessionExpired} />
          </div>
        ) : null}

        {status === 'selecting_org' ? (
          <>
            <div className="lg-title-block">
              <h1 id="lg-title">انتخاب سازمان فعال</h1>
              <p>شما عضو چند سازمان هستید؛ سازمان مورد نظر را انتخاب کنید.</p>
            </div>

            <form className="lg-form" onSubmit={submitOrgSelection}>
              <div className="lg-org-list" role="radiogroup" aria-label="سازمان‌های فعال شما">
                {pendingOrgs.map((org) => {
                  const selected = selectedOrgId === org.org_id;
                  return (
                    <button
                      key={org.org_id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      className={['lg-org-opt', selected ? 'is-selected' : ''].filter(Boolean).join(' ')}
                      onClick={() => setSelectedOrgId(org.org_id)}
                    >
                      <div>
                        <div className="lg-org-opt__name">{org.org_name}</div>
                        <div className="ps-hint">نقش شما: {orgRoleLabel(org.base_role)}</div>
                      </div>
                      <Pill tone={selected ? 'alert' : 'neutral'}>{org.base_role}</Pill>
                    </button>
                  );
                })}
              </div>

              <Button type="submit" block loading={busy} disabled={!selectedOrgId}>
                ورود به داشبورد
                <Icon name="back" size="sm" />
              </Button>
              <Button variant="ghost" block onClick={cancelOrgSelection}>
                تغییر حساب کاربری
              </Button>
            </form>
          </>
        ) : (
          <>
            <div className="lg-title-block">
              <h1 id="lg-title">ورود به حساب</h1>
              <p>
                {mode === 'otp' && otpSent
                  ? 'کد ۶ رقمی ارسال‌شده را وارد کنید.'
                  : 'با ایمیل، شماره‌ی موبایل یا نام کاربری وارد شوید.'}
              </p>
            </div>

            <SegmentedControl label="روش ورود" options={MODES} value={mode} onChange={changeMode} />

            {mode === 'password' ? (
              <form className="lg-form" onSubmit={submitPassword} noValidate>
                <label className="ps-field">
                  <span className="ps-field__label">ایمیل، موبایل یا نام کاربری</span>
                  <div className="lg-input-wrap">
                    <span className="lg-input-wrap__ico" aria-hidden="true">
                      <Icon name="phone" />
                    </span>
                    <input
                      className="lg-input-el"
                      dir="auto"
                      autoComplete="username"
                      placeholder="demo@parsense.ir یا ۰۹۱۲..."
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
                  ورود
                  <Icon name="back" size="sm" />
                </Button>
              </form>
            ) : (
              <form
                className="lg-form"
                noValidate
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!otpSent) void sendOtp();
                  else void submitOtp(code);
                }}
              >
                <div className="ps-field">
                  <div className="lg-label-row">
                    <label htmlFor="otp-ident" className="ps-field__label">
                      شماره موبایل یا ایمیل
                    </label>
                    {otpSent ? (
                      <button
                        type="button"
                        className="lg-link"
                        onClick={() => {
                          setOtpSent(null);
                          setCode('');
                          setError(null);
                        }}
                      >
                        ویرایش
                      </button>
                    ) : null}
                  </div>
                  <div className={['lg-input-wrap', otpSent ? 'lg-input-wrap--locked' : ''].filter(Boolean).join(' ')}>
                    <span className="lg-input-wrap__ico" aria-hidden="true">
                      <Icon name={effectiveChannel === 'email' ? 'mail' : 'phone'} />
                    </span>
                    <input
                      id="otp-ident"
                      className="lg-input-el"
                      dir="auto"
                      autoComplete="username"
                      placeholder="ایمیل یا شماره‌ی موبایل"
                      value={identifier}
                      disabled={!!otpSent}
                      onChange={(e) => setIdentifier(e.target.value)}
                      required
                    />
                  </div>
                </div>

                <div className="lg-channels" role="group" aria-label="کانال ارسال کد">
                  <button
                    type="button"
                    className={['lg-chip', effectiveChannel === 'sms' ? 'is-on' : ''].filter(Boolean).join(' ')}
                    onClick={() => setChannel('sms')}
                    disabled={!!otpSent}
                  >
                    <Icon name="chat" size="sm" />
                    پیامک
                  </button>
                  <button
                    type="button"
                    className={['lg-chip', effectiveChannel === 'email' ? 'is-on' : ''].filter(Boolean).join(' ')}
                    onClick={() => setChannel('email')}
                    disabled={!!otpSent}
                  >
                    <Icon name="mail" size="sm" />
                    ایمیل
                  </button>
                </div>

                {otpSent ? (
                  <>
                    <OtpInput
                      label="کد تأیید ۶ رقمی"
                      value={code}
                      onChange={setCode}
                      onComplete={(v) => void submitOtp(v)}
                      autoFocus
                      disabled={busy}
                    />

                    <div className="lg-meta-row">
                      <span>
                        {resendLeft > 0 ? (
                          <>
                            ارسال دوباره تا <Ltr>{mmss(resendLeft)}</Ltr>
                          </>
                        ) : (
                          <button
                            type="button"
                            className="lg-link"
                            disabled={busy}
                            onClick={() => void sendOtp(otpSent.channel)}
                          >
                            ارسال دوباره‌ی کد
                          </button>
                        )}
                      </span>
                      <span>
                        {faNum(attemptsLeft)} تلاش از ۵ باقیمانده
                        {expiresLeft > 0 ? (
                          <>
                            {' '}
                            · اعتبار <Ltr>{mmss(expiresLeft)}</Ltr>
                          </>
                        ) : (
                          ' · منقضی شد'
                        )}
                      </span>
                    </div>

                    <Button type="submit" block loading={busy} disabled={code.length < 6 || expiresLeft === 0}>
                      تأیید و ورود
                      <Icon name="back" size="sm" />
                    </Button>
                  </>
                ) : (
                  <Button type="submit" block loading={busy} disabled={!id || resendLeft > 0}>
                    {resendLeft > 0 ? (
                      <>
                        دریافت کد تا <Ltr>{mmss(resendLeft)}</Ltr>
                      </>
                    ) : (
                      'دریافت کد تأیید'
                    )}
                  </Button>
                )}
              </form>
            )}
          </>
        )}

        {error ? (
          <div role="alert" className="ps-notice ps-notice--warn">
            {error}
          </div>
        ) : null}

        <footer className="lg-foot">
          <Link to="/staff/login" className="lg-foot__link">
            <Icon name="shield" size="sm" />
            <span>
              ورود کارکنان پلتفرم (<Ltr>TOTP</Ltr>)
            </span>
          </Link>
          <span>{todayLabel}</span>
        </footer>
      </section>

      <aside className="lg-side" aria-label="معرفی سامانه پارسنس">
        <KashiBackdrop />
        <div className="lg-side__top">
          <span className="lg-side__pill">
            <span className="lg-side__dot" aria-hidden="true" />
            <span>سرویس بلادرنگ فعال |</span>
            <Ltr>WS / MQTT</Ltr>
          </span>
          <span className="lg-side__pill">به وقت تهران</span>
        </div>

        <div className="lg-side__body">
          <h2>دما، رطوبت و فشار همه جایگاه‌ها در یک نگاه</h2>
          <p>هشدار پلکانی سه‌سطحی، سکوت تعمیرات و خروجی CSV/XLSX با تاریخ شمسی برای سازمان شما.</p>
        </div>

        <div className="lg-side__bottom">
          <div className="lg-methods">
            <div className="lg-showcase-card">
              <div className="lg-showcase-card__ico" aria-hidden="true">
                <Icon name="lock" />
              </div>
              <div className="lg-showcase-card__title">رمز عبور</div>
              <div className="lg-showcase-card__sub">ایمیل، موبایل یا نام کاربری</div>
            </div>
            <div className="lg-showcase-card">
              <div className="lg-showcase-card__ico" aria-hidden="true">
                <Icon name="chat" />
              </div>
              <div className="lg-showcase-card__title">کد یک‌بارمصرف</div>
              <div className="lg-showcase-card__sub">پیامکی یا ایمیلی</div>
            </div>
            <div className="lg-showcase-card">
              <div className="lg-showcase-card__ico" aria-hidden="true">
                <Icon name="building" />
              </div>
              <div className="lg-showcase-card__title">چند سازمانی</div>
              <div className="lg-showcase-card__sub">جابه‌جایی بین سازمان‌ها</div>
            </div>
          </div>
        </div>
      </aside>

      <div className="lg-mcards" aria-hidden="true">
        <div className="lg-mcards__grid-3">
          <div className="lg-mcard lg-mcard--center">
            <span className="lg-mcard__ico">
              <Icon name="lock" size="sm" />
            </span>
            <span className="lg-mcard__title">رمز عبور</span>
            <span className="lg-mcard__sub">ایمیل یا موبایل</span>
          </div>
          <div className="lg-mcard lg-mcard--center">
            <span className="lg-mcard__ico">
              <Icon name="chat" size="sm" />
            </span>
            <span className="lg-mcard__title">کد یک‌بارمصرف</span>
            <span className="lg-mcard__sub">پیامک یا ایمیل</span>
          </div>
          <div className="lg-mcard lg-mcard--center">
            <span className="lg-mcard__ico">
              <Icon name="building" size="sm" />
            </span>
            <span className="lg-mcard__title">چند سازمانی</span>
            <span className="lg-mcard__sub">جابه‌جایی سریع</span>
          </div>
        </div>
      </div>

      <footer className="lg-mfoot">
        <span>{todayLabel}</span>
        <span>به وقت تهران</span>
      </footer>
    </div>
  );
}
