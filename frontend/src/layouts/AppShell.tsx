import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthContext';
import { orgRoleLabel, staffRoleLabel } from '../auth/permissions';
import { useSupportSession } from '../auth/SupportSessionContext';
import type { OrgMembership } from '../auth/types';
import { SessionBar } from '../components/session/SessionBar';
import { ConnectionBanner } from '../components/states/ConnectionBanner';
import { ErrorBoundary } from '../components/states/ErrorBoundary';
import { useTour } from '../components/tour/TourContext';
import { Button } from '../components/ui/Button';
import { Icon, type IconName } from '../components/ui/Icon';
import { Modal } from '../components/ui/Modal';
import { Ltr } from '../components/ui/primitives';
import { ThemeToggle } from '../components/ui/ThemeToggle';
import { useToast } from '../components/ui/Toast';
import { api } from '../lib/api';
import { errorMessage } from '../lib/errors';
import { clock, faNum, jalaliDate } from '../lib/format';
import { useLive } from '../lib/LiveContext';

interface NavTab {
  to: string;
  label: string;
  mobileLabel?: string;
  icon: IconName;
  end?: boolean;
  badgeKey?: 'slots' | 'activeAlerts' | 'pendingInstalls';
}

const DESKTOP_TABS: NavTab[] = [
  { to: '/', label: 'داشبورد زنده', icon: 'home', end: true },
  { to: '/groups', label: 'گروه‌ها و جایگاه‌ها', icon: 'groups', badgeKey: 'slots' },
  { to: '/alerts', label: 'مرکز هشدارها', icon: 'bell', badgeKey: 'activeAlerts' },
  { to: '/reports', label: 'گزارش‌ها و خروجی شمسی', icon: 'chart' },
  { to: '/members', label: 'اعضا و دسترسی‌ها', icon: 'users' },
  { to: '/install-requests', label: 'درخواست‌های نصب', icon: 'wrench', badgeKey: 'pendingInstalls' },
  { to: '/audit', label: 'ثبت وقایع', icon: 'clock' },
];

const MOBILE_PRIMARY_TABS: NavTab[] = [
  { to: '/', label: 'داشبورد', icon: 'home', end: true },
  { to: '/groups', label: 'گروه‌ها', icon: 'groups' },
  { to: '/alerts', label: 'هشدارها', icon: 'bell', badgeKey: 'activeAlerts' },
  { to: '/reports', label: 'گزارش‌ها', icon: 'chart' },
];

const MORE_ROUTES = ['/members', '/install-requests', '/audit'];

function useTehranNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

function initials(name?: string | null): string {
  if (!name) return 'ک';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0] ?? ''}${parts[1][0] ?? ''}`.toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

export function AppShell() {
  const { user, logout, switchOrg } = useAuth();
  const { session, setMode, endSession } = useSupportSession();
  const { wsStatus, reconnectInSec, lastUpdatedAt, counts, reconnectNow } = useLive();
  const { hasTour, startTour, resetAllTours } = useTour();
  const { push } = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const now = useTehranNow();

  const [orgs, setOrgs] = useState<OrgMembership[]>([]);
  const [switching, setSwitching] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);

  const userId = user?.id;
  const isStaff = user?.is_platform_staff ?? false;

  useEffect(() => {
    if (userId === undefined || isStaff) return;
    const ac = new AbortController();
    api<OrgMembership[]>('/auth/orgs/', { signal: ac.signal })
      .then(setOrgs)
      .catch(() => setOrgs([]));
    return () => ac.abort();
  }, [userId, isStaff]);

  const activeOrgName = session?.orgName ?? user?.org_name ?? 'پارسنس';
  const activeOrgId = session?.orgId ?? user?.org_id ?? '';
  const roleLabel = isStaff
    ? `${staffRoleLabel(user?.staff_role)} (پشتیبانی)`
    : orgRoleLabel(user?.roles?.[0]);

  const isLiveOk = wsStatus === 'connected';
  const isMoreActive = MORE_ROUTES.some((p) => location.pathname.startsWith(p));

  const handleOrgChange = (orgId: string) => {
    if (session) return;
    setSwitching(true);
    switchOrg(orgId)
      .catch((err: unknown) => push({ title: 'جابه‌جایی سازمان انجام نشد', detail: errorMessage(err), tone: 'warn' }))
      .finally(() => setSwitching(false));
  };

  const handleEndSession = () => {
    endSession();
    navigate('/platform/orgs', { replace: true });
  };

  const onLogout = () => {
    endSession();
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="sh">
      <div className="sh-chrome">
        {session ? (
          <SessionBar
            staffName={user?.username ?? 'کارشناس پشتیبانی'}
            role={user?.staff_role ?? 'support'}
            ticket={session.incidentId}
            reason={session.reason}
            startedAt={session.startedAt}
            endsAt={session.endsAt}
            mode={session.mode}
            pendingOwnerApproval={session.pendingOwnerApproval}
            onModeChange={setMode}
            onEnd={handleEndSession}
          />
        ) : null}

        <header className="sh-top">
          <div className="sh-start" style={{ flex: '1 1 auto' }}>
            <NavLink to="/" className="sh-brand" aria-label="پارسنس — داشبورد">
              <span className="sh-mark" aria-hidden="true">
                <Icon name="pulse" />
              </span>
              <span className="sh-brand__meta">
                <span>پارسنس</span>
              </span>
            </NavLink>

            {session ? (
              <span className="sh-orgchip" title="سازمان در جلسه پشتیبانی قفل است">
                <span>{activeOrgName}</span>
                <Icon name="lock" size="sm" />
              </span>
            ) : orgs.length >= 2 ? (
              <select
                className="sh-orgselect"
                aria-label="سازمان فعال"
                value={activeOrgId}
                disabled={switching}
                onChange={(e) => handleOrgChange(e.target.value)}
              >
                {orgs.map((o) => (
                  <option key={o.org_id} value={o.org_id}>
                    {o.org_name}
                  </option>
                ))}
              </select>
            ) : (
              <span className="sh-orgchip" title={activeOrgName}>
                <span>{activeOrgName}</span>
              </span>
            )}

            <button
              type="button"
              className="sh-m-orgbtn"
              onClick={() => setMoreOpen(true)}
              aria-label={`سازمان فعال: ${activeOrgName}`}
            >
              <span>{activeOrgName}</span>
              <Icon name={session ? 'lock' : 'chevronDown'} size="sm" />
            </button>
          </div>

          <div className="sh-end">
            <span className="sh-live" data-tour="tenant-live-pill">
              <span className={['sh-dot', isLiveOk ? 'sh-dot--ok' : 'sh-dot--warn'].join(' ')} aria-hidden="true" />
              <span className="sh-live__label">{isLiveOk ? 'اتصال بلادرنگ برقرار' : 'اتصال زنده قطع شد'} |</span>
              <Ltr>WS / MQTT</Ltr>
            </span>

            <span className="sh-date">
              {jalaliDate.format(now)} — <Ltr>{clock.format(now)}</Ltr>
            </span>

            <span className="sh-user">
              <span>{user?.username ?? 'کاربر'}</span>
              <span className="sh-user__role">· {roleLabel}</span>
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
            <NavLink to="/alerts" className="sh-m-icon" aria-label="مرکز هشدارها">
              <Icon name="bell" />
              {counts.activeAlerts > 0 ? <span className="sh-m-badge">{faNum(counts.activeAlerts)}</span> : null}
            </NavLink>
            <ThemeToggle />
            <button type="button" className="sh-m-avatar" onClick={() => setMoreOpen(true)} aria-label="منوی حساب و سایر بخش‌ها">
              {initials(user?.username)}
            </button>
          </div>
        </header>

        <nav className="sh-navrow" aria-label="ناوبری اصلی" data-tour="tenant-nav">
          {DESKTOP_TABS.map((tab) => {
            const count = tab.badgeKey ? counts[tab.badgeKey] : 0;
            return (
              <NavLink key={tab.to} to={tab.to} end={tab.end} className="sh-tab">
                <Icon name={tab.icon} size="sm" />
                <span>{tab.label}</span>
                {count > 0 ? <span className="sh-tab__badge">{faNum(count)}</span> : null}
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="sh-m-strip" role="status">
        <span className="sh-m-strip__l">
          <span className={['sh-dot', isLiveOk ? 'sh-dot--ok' : 'sh-dot--warn'].join(' ')} aria-hidden="true" />
          <span>{isLiveOk ? 'اتصال برقرار' : 'قطع ارتباط'} ·</span>
          <Ltr>WS/MQTT</Ltr>
        </span>
        <span className="sh-m-strip__r">
          {jalaliDate.format(now)} · <Ltr>{clock.format(now)}</Ltr>
        </span>
      </div>

      {/* Remount pages on org change so all tenant queries reload cleanly. */}
      <main className="sh-main" key={activeOrgId || 'none'}>
        {wsStatus === 'reconnecting' || wsStatus === 'disconnected' ? (
          <ConnectionBanner
            variant="ws"
            reconnectInSec={reconnectInSec}
            lastUpdatedAt={lastUpdatedAt}
            onRetry={reconnectNow}
          />
        ) : null}
        <ErrorBoundary resetKey={location.pathname}>
          <Outlet />
        </ErrorBoundary>
      </main>

      <nav className="sh-tabs" aria-label="ناوبری پایین">
        {MOBILE_PRIMARY_TABS.map((tab) => {
          const count = tab.badgeKey ? counts[tab.badgeKey] : 0;
          return (
            <NavLink key={tab.to} to={tab.to} end={tab.end} className="sh-tabs__item">
              <span className="sh-tabs__ico">
                <Icon name={tab.icon} />
                {count > 0 ? <span className="sh-tabs__badge">{faNum(count)}</span> : null}
              </span>
              <span>{tab.label}</span>
            </NavLink>
          );
        })}
        <button
          type="button"
          className={['sh-tabs__item', isMoreActive ? 'active' : ''].filter(Boolean).join(' ')}
          onClick={() => setMoreOpen(true)}
        >
          <span className="sh-tabs__ico">
            <Icon name="more" />
            {counts.pendingInstalls > 0 ? <span className="sh-tabs__badge">{faNum(counts.pendingInstalls)}</span> : null}
          </span>
          <span>بیشتر</span>
        </button>
      </nav>

      <Modal
        open={moreOpen}
        onClose={() => setMoreOpen(false)}
        title="بخش‌ها و حساب کاربری"
        subtitle={`${user?.username ?? '—'} · ${roleLabel}`}
      >
        <div className="sh-sheet-list">
          {!session && orgs.length >= 2 ? (
            <label className="ps-field">
              <span className="ps-field__label">سازمان فعال</span>
              <select
                className="ps-input"
                value={activeOrgId}
                disabled={switching}
                onChange={(e) => {
                  handleOrgChange(e.target.value);
                  setMoreOpen(false);
                }}
              >
                {orgs.map((o) => (
                  <option key={o.org_id} value={o.org_id}>
                    {o.org_name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <NavLink to="/members" className="sh-sheet-link" onClick={() => setMoreOpen(false)}>
            <span className="sh-sheet-link__l">
              <Icon name="users" size="sm" />
              اعضا و دسترسی‌ها
            </span>
            <Icon name="chevronLeft" size="sm" />
          </NavLink>

          <NavLink to="/install-requests" className="sh-sheet-link" onClick={() => setMoreOpen(false)}>
            <span className="sh-sheet-link__l">
              <Icon name="wrench" size="sm" />
              درخواست‌های نصب
            </span>
            {counts.pendingInstalls > 0 ? <span className="sh-tab__badge">{faNum(counts.pendingInstalls)}</span> : <Icon name="chevronLeft" size="sm" />}
          </NavLink>

          <NavLink to="/audit" className="sh-sheet-link" onClick={() => setMoreOpen(false)}>
            <span className="sh-sheet-link__l">
              <Icon name="clock" size="sm" />
              ثبت وقایع
            </span>
            <Icon name="chevronLeft" size="sm" />
          </NavLink>

          {hasTour ? (
            <button
              type="button"
              className="sh-sheet-link"
              onClick={() => {
                setMoreOpen(false);
                startTour(true);
              }}
            >
              <span className="sh-sheet-link__l">
                <Icon name="help" size="sm" />
                راهنمای همین صفحه
              </span>
              <Icon name="chevronLeft" size="sm" />
            </button>
          ) : null}

          <button
            type="button"
            className="sh-sheet-link"
            onClick={() => {
              setMoreOpen(false);
              resetAllTours();
            }}
          >
            <span className="sh-sheet-link__l">
              <Icon name="refresh" size="sm" />
              شروع مجدد همه راهنماها
            </span>
            <Icon name="chevronLeft" size="sm" />
          </button>

          {session ? (
            <Button
              variant="primary"
              block
              onClick={() => {
                setMoreOpen(false);
                handleEndSession();
              }}
            >
              <Icon name="power" size="sm" />
              پایان جلسهٔ پشتیبانی
            </Button>
          ) : null}

          <Button
            variant="line"
            block
            onClick={() => {
              setMoreOpen(false);
              onLogout();
            }}
          >
            <Icon name="logout" size="sm" />
            خروج از حساب
          </Button>
        </div>
      </Modal>
    </div>
  );
}
