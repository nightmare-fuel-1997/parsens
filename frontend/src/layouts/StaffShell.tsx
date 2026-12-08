import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthContext';
import type { MfaSetupResponse } from '../auth/types';
import { staffRoleLabel, usePermissions } from '../auth/permissions';
import { ErrorBoundary } from '../components/states/ErrorBoundary';
import { useTour } from '../components/tour/TourContext';
import { Button } from '../components/ui/Button';
import { Icon, type IconName } from '../components/ui/Icon';
import { Modal } from '../components/ui/Modal';
import { OtpInput } from '../components/ui/OtpInput';
import { Ltr, Pill } from '../components/ui/primitives';
import { ThemeToggle } from '../components/ui/ThemeToggle';
import { useToast } from '../components/ui/Toast';
import { errorMessage } from '../lib/errors';
import { clock, faNum, jalaliDate, toLatinDigits } from '../lib/format';
import { useLive } from '../lib/LiveContext';

interface StaffTab {
  to: string;
  label: string;
  mobileLabel: string;
  icon: IconName;
  visible: boolean;
  badge?: number;
}

export function StaffShell() {
  const { user, logout, setupMfa, confirmOwnMfa, disableMfa } = useAuth();
  const perms = usePermissions();
  const { counts } = useLive();
  const { hasTour, startTour } = useTour();
  const { push } = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const [now, setNow] = useState(() => new Date());
  const [mfaModalOpen, setMfaModalOpen] = useState(false);
  const [mfaSetup, setMfaSetup] = useState<MfaSetupResponse | null>(null);
  const [mfaCode, setMfaCode] = useState('');
  const [disablePassword, setDisablePassword] = useState('');
  const [disableCode, setDisableCode] = useState('');
  const [mfaBusy, setMfaBusy] = useState(false);
  const [mfaError, setMfaError] = useState<string | null>(null);

  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(id);
  }, []);

  const allTabs: StaffTab[] = [
    {
      to: '/platform/orgs',
      label: 'سازمان‌ها',
      mobileLabel: 'سازمان‌ها',
      icon: 'building',
      visible: perms.canReadOrgs,
    },
    {
      to: '/platform/installations',
      label: 'درخواست‌های نصب',
      mobileLabel: 'نصب',
      icon: 'wrench',
      visible: perms.canManageInstallations || perms.canReadOrgs,
      badge: counts.pendingInstalls,
    },
    {
      to: '/platform/devices',
      label: 'موجودی سخت‌افزار',
      mobileLabel: 'سخت‌افزار',
      icon: 'chip',
      visible: perms.canReadInventory,
    },
    {
      to: '/platform/support',
      label: 'جلسه‌های پشتیبانی',
      mobileLabel: 'پشتیبانی',
      icon: 'headset',
      visible: perms.canViewSupportSessions,
      badge: counts.openSupportSessions,
    },
    {
      to: '/platform/audit',
      label: 'ثبت وقایع',
      mobileLabel: 'وقایع',
      icon: 'clock',
      visible: true,
    },
  ];
  const tabs = allTabs.filter((t) => t.visible);

  const activeTitle = tabs.find((t) => location.pathname.startsWith(t.to))?.label ?? 'کنسول پلتفرم';

  const onLogout = () => {
    logout();
    navigate('/staff/login', { replace: true });
  };

  const openMfaModal = async () => {
    setMfaModalOpen(true);
    setMfaError(null);
    setMfaCode('');
    setDisablePassword('');
    setDisableCode('');
    if (!user?.mfa_enabled) {
      setMfaBusy(true);
      try {
        const res = await setupMfa();
        setMfaSetup(res);
      } catch (err) {
        setMfaError(errorMessage(err));
      } finally {
        setMfaBusy(false);
      }
    } else {
      setMfaSetup(null);
    }
  };

  const handleConfirmOwnMfa = async (submitted?: string) => {
    const code = toLatinDigits((submitted ?? mfaCode).trim());
    if (code.length < 6) return;
    setMfaBusy(true);
    setMfaError(null);
    try {
      await confirmOwnMfa(code);
      push({ title: 'ورود دومرحله‌ای (TOTP) فعال شد', detail: 'از ورود بعدی کد ۶ رقمی درخواست می‌شود.', tone: 'fill' });
      setMfaModalOpen(false);
      setMfaSetup(null);
      setMfaCode('');
    } catch (err) {
      setMfaError(errorMessage(err));
      setMfaCode('');
    } finally {
      setMfaBusy(false);
    }
  };

  const handleDisableOwnMfa = async () => {
    const code = toLatinDigits(disableCode.trim());
    if (!disablePassword || code.length < 6) {
      setMfaError('رمز عبور فعلی و کد ۶ رقمی TOTP الزامی است.');
      return;
    }
    setMfaBusy(true);
    setMfaError(null);
    try {
      await disableMfa(disablePassword, code);
      push({ title: 'ورود دومرحله‌ای غیرفعال شد', detail: 'برای ورود بعدی تنظیم مجدد TOTP انجام می‌شود.', tone: 'default' });
      setMfaModalOpen(false);
      setDisablePassword('');
      setDisableCode('');
    } catch (err) {
      setMfaError(errorMessage(err));
    } finally {
      setMfaBusy(false);
    }
  };

  return (
    <div className="sh">
      <div className="sh-chrome">
        <header className="sh-top">
          <div className="sh-start" style={{ flex: '1 1 auto' }}>
            <NavLink to={tabs[0]?.to ?? '/platform/orgs'} className="sh-brand" aria-label="پارسنس — کنسول پلتفرم">
              <span className="sh-mark" aria-hidden="true">
                <Icon name="pulse" />
              </span>
              <span className="sh-brand__meta">
                <span>پارسنس</span>
                <span className="sh-subbrand" style={{ marginInlineStart: 8 }}>
                  کنسول پلتفرم
                </span>
              </span>
            </NavLink>

            <Pill tone="neutral">
              <Icon name="shield" size="sm" />
              <span>کارکنان · {staffRoleLabel(user?.staff_role)}</span>
            </Pill>

            <button
              type="button"
              className="sh-help-btn sh-hide-tablet"
              onClick={() => void openMfaModal()}
              title="تنظیمات اختیاری ورود دومرحله‌ای (TOTP)"
            >
              <Icon name="key" size="sm" />
              <Ltr>{user?.mfa_enabled ? 'TOTP فعال ✓' : 'TOTP اختیاری'}</Ltr>
            </button>
          </div>

          <div className="sh-end">
            <span className="sh-live">
              <span className="sh-dot sh-dot--ok" aria-hidden="true" />
              <span className="sh-live__label">اتصال بلادرنگ برقرار |</span>
              <Ltr>WS / MQTT</Ltr>
            </span>

            <span className="sh-date">
              {jalaliDate.format(now)} — <Ltr>{clock.format(now)}</Ltr>
            </span>

            <span className="sh-user">
              <span>{user?.username ?? 'کارشناس'}</span>
              <span className="sh-user__role">· {staffRoleLabel(user?.staff_role)}</span>
            </span>

            {hasTour ? (
              <button
                type="button"
                className="sh-help-btn"
                onClick={() => startTour(true)}
                aria-label="راهنمای گام‌به‌گام صفحه"
                title="راهنمای گام‌به‌گام صفحه"
              >
                <Icon name="help" size="sm" />
                <span>راهنما</span>
              </button>
            ) : null}

            <ThemeToggle />

            <Button variant="ghost" size="icon" onClick={onLogout} aria-label="خروج" title="خروج">
              <Icon name="logout" />
            </Button>
          </div>

          <div className="sh-m-actions">
            <span className="sh-date" style={{ display: 'none' }} />
            <span className="sh-hint visually-hidden">{activeTitle}</span>
            {hasTour ? (
              <button
                type="button"
                className="sh-m-icon"
                onClick={() => startTour(true)}
                aria-label="راهنمای صفحه"
                title="راهنمای صفحه"
              >
                <Icon name="help" />
              </button>
            ) : null}
            <ThemeToggle />
            <Button variant="ghost" size="icon" onClick={onLogout} aria-label="خروج" title="خروج">
              <Icon name="logout" />
            </Button>
          </div>
        </header>

        <nav className="sh-navrow" aria-label="ناوبری کارکنان پلتفرم" data-tour="staff-nav">
          {tabs.map((tab) => (
            <NavLink key={tab.to} to={tab.to} className="sh-tab">
              <Icon name={tab.icon} size="sm" />
              <span>{tab.label}</span>
              {tab.badge && tab.badge > 0 ? <span className="sh-tab__badge">{faNum(tab.badge)}</span> : null}
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="sh-m-strip" role="status">
        <span className="sh-m-strip__l">
          <span className="sh-dot sh-dot--ok" aria-hidden="true" />
          <span>{activeTitle} ·</span>
          <Ltr>WS/MQTT</Ltr>
        </span>
        <span className="sh-m-strip__r">
          {jalaliDate.format(now)} · <Ltr>{clock.format(now)}</Ltr>
        </span>
      </div>

      <main className="sh-main">
        <ErrorBoundary resetKey={location.pathname}>
          <Outlet />
        </ErrorBoundary>
      </main>

      <nav className="sh-tabs sh-tabs--auto" aria-label="ناوبری پایین کارکنان">
        {tabs.map((tab) => (
          <NavLink key={tab.to} to={tab.to} className="sh-tabs__item">
            <span className="sh-tabs__ico">
              <Icon name={tab.icon} />
              {tab.badge && tab.badge > 0 ? <span className="sh-tabs__badge">{faNum(tab.badge)}</span> : null}
            </span>
            <span>{tab.mobileLabel}</span>
          </NavLink>
        ))}
      </nav>

      <Modal
        open={mfaModalOpen}
        onClose={() => setMfaModalOpen(false)}
        title="تنظیمات ورود دومرحله‌ای (TOTP)"
        subtitle={user?.email ?? user?.username}
        size="sm"
      >
        {user?.mfa_enabled ? (
          <div className="stack">
            <div className="ps-notice ps-notice--info">
              ورود دومرحله‌ای با TOTP برای حساب شما <strong>فعال</strong> است. برای غیرفعال‌سازی، رمز عبور فعلی و کد ۶ رقمی زنده را وارد کنید.
            </div>
            <label className="ps-field">
              <span className="ps-field__label">رمز عبور فعلی</span>
              <input
                type="password"
                className="ps-input"
                autoComplete="current-password"
                value={disablePassword}
                onChange={(e) => setDisablePassword(e.target.value)}
                disabled={mfaBusy}
              />
            </label>
            <OtpInput
              label="کد ۶ رقمی تایید (TOTP)"
              value={disableCode}
              onChange={setDisableCode}
              disabled={mfaBusy}
            />
            {mfaError ? <div className="ps-notice ps-notice--warn">{mfaError}</div> : null}
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <Button variant="ghost" onClick={() => setMfaModalOpen(false)}>
                بستن
              </Button>
              <Button
                variant="line"
                loading={mfaBusy}
                disabled={!disablePassword || disableCode.length < 6}
                onClick={() => void handleDisableOwnMfa()}
              >
                غیرفعال‌سازی TOTP
              </Button>
            </div>
          </div>
        ) : (
          <div className="stack">
            <p className="ps-hint" style={{ margin: 0 }}>
              فعال‌سازی TOTP کاملاً اختیاری است. اگر می‌خواهید هنگام ورود کد ۶ رقمی هم پرسیده شود، کلید زیر را در Google Authenticator وارد و کد تأیید را ثبت کنید:
            </p>
            {mfaSetup?.secret ? (
              <div className="lg-secret">
                <span className="ps-field__label">کلید مخفی TOTP</span>
                <div className="lg-secret__code">
                  <Ltr>{mfaSetup.secret}</Ltr>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      void navigator.clipboard?.writeText(mfaSetup.secret);
                      push({ title: 'کلید کپی شد' });
                    }}
                  >
                    <Icon name="copy" size="sm" />
                    کپی
                  </Button>
                </div>
              </div>
            ) : null}
            <OtpInput
              label="کد ۶ رقمی تایید"
              value={mfaCode}
              onChange={setMfaCode}
              onComplete={(v) => void handleConfirmOwnMfa(v)}
              disabled={mfaBusy}
            />
            {mfaError ? <div className="ps-notice ps-notice--warn">{mfaError}</div> : null}
            <div className="row" style={{ justifyContent: 'flex-end' }}>
              <Button variant="ghost" onClick={() => setMfaModalOpen(false)}>
                انصراف
              </Button>
              <Button
                variant="primary"
                loading={mfaBusy}
                disabled={mfaCode.length < 6}
                onClick={() => void handleConfirmOwnMfa()}
              >
                فعال‌سازی TOTP
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
