import { Suspense, lazy, type ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { usePermissions } from './auth/permissions';
import { SupportSessionProvider, useSupportSession } from './auth/SupportSessionContext';
import { ErrorBoundary } from './components/states/ErrorBoundary';
import { GuidedTourOverlay } from './components/tour/GuidedTourOverlay';
import { TourProvider } from './components/tour/TourContext';
import { ToastProvider } from './components/ui/Toast';
import { AppShell } from './layouts/AppShell';
import { StaffShell } from './layouts/StaffShell';
import { LiveProvider } from './lib/LiveContext';
import { DashboardPage } from './pages/DashboardPage';
import { ForbiddenPage } from './pages/ForbiddenPage';
import { LoginPage } from './pages/LoginPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { StaffLoginPage } from './pages/StaffLoginPage';

const AlertsPage = lazy(() => import('./pages/AlertsPage').then((m) => ({ default: m.AlertsPage })));
const AuditLogPage = lazy(() => import('./pages/AuditLogPage').then((m) => ({ default: m.AuditLogPage })));
const DevKitPage = import.meta.env.DEV
  ? lazy(() => import('./pages/DevKitPage').then((m) => ({ default: m.DevKitPage })))
  : null;
const GroupsPage = lazy(() => import('./pages/GroupsPage').then((m) => ({ default: m.GroupsPage })));
const InstallRequestsPage = lazy(() =>
  import('./pages/InstallRequestsPage').then((m) => ({ default: m.InstallRequestsPage })),
);
const MembersPage = lazy(() => import('./pages/MembersPage').then((m) => ({ default: m.MembersPage })));
const ReportsPage = lazy(() => import('./pages/ReportsPage').then((m) => ({ default: m.ReportsPage })));
const SlotDetailPage = lazy(() => import('./pages/SlotDetailPage').then((m) => ({ default: m.SlotDetailPage })));
const StaffOrgsPage = lazy(() =>
  import('./pages/platform/StaffOrgsPage').then((m) => ({ default: m.StaffOrgsPage })),
);
const StaffInstallationsPage = lazy(() =>
  import('./pages/platform/StaffInstallationsPage').then((m) => ({ default: m.StaffInstallationsPage })),
);
const StaffDevicesPage = lazy(() =>
  import('./pages/platform/StaffDevicesPage').then((m) => ({ default: m.StaffDevicesPage })),
);
const StaffSupportPage = lazy(() =>
  import('./pages/platform/StaffSupportPage').then((m) => ({ default: m.StaffSupportPage })),
);
const StaffAuditPage = lazy(() =>
  import('./pages/platform/StaffAuditPage').then((m) => ({ default: m.StaffAuditPage })),
);

function FullPageLoader() {
  return (
    <div className="loader" aria-busy="true">
      <span className="ps-spinner" aria-hidden="true" />
      <span className="visually-hidden">در حال بارگذاری</span>
    </div>
  );
}

function defaultStaffRoute(staffRole: string | null | undefined): string {
  if (staffRole === 'hardware') return '/platform/devices';
  if (staffRole === 'installer') return '/platform/installations';
  return '/platform/orgs';
}

function RequireTenantAccess({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const { session } = useSupportSession();
  const location = useLocation();
  if (status === 'loading') return <FullPageLoader />;
  if (status === 'anonymous' || status === 'selecting_org') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (user?.is_platform_staff && !session) {
    return <Navigate to={defaultStaffRoute(user.staff_role)} replace />;
  }
  return children;
}

function RequireStaff({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <FullPageLoader />;
  if (status === 'anonymous' || status === 'selecting_org') {
    return <Navigate to="/staff/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (!user?.is_platform_staff) {
    return <Navigate to="/" replace />;
  }
  return children;
}

function PublicOnly({ children }: { children: ReactNode }) {
  const { status, user } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <FullPageLoader />;
  if (status === 'authenticated') {
    const from = (location.state as { from?: string } | null)?.from;
    if (user?.is_platform_staff) {
      const staffDest = from && from.startsWith('/platform') ? from : defaultStaffRoute(user.staff_role);
      return <Navigate to={staffDest} replace />;
    }
    const tenantDest = from && from.startsWith('/') && !from.startsWith('/platform') ? from : '/';
    return <Navigate to={tenantDest} replace />;
  }
  return children;
}

function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const location = useLocation();
  return <ErrorBoundary resetKey={location.pathname + location.search}>{children}</ErrorBoundary>;
}

function StaffDefaultRedirect() {
  const { user } = useAuth();
  return <Navigate to={defaultStaffRoute(user?.staff_role)} replace />;
}

function RoleGate({ allowed, children }: { allowed: boolean; children: ReactNode }) {
  if (!allowed) return <Navigate to="/platform/audit" replace />;
  return children;
}

function StaffRoutes() {
  const perms = usePermissions();
  return (
    <Routes>
      <Route index element={<StaffDefaultRedirect />} />
      <Route
        path="orgs"
        element={
          <RoleGate allowed={perms.canReadOrgs}>
            <StaffOrgsPage />
          </RoleGate>
        }
      />
      <Route
        path="installations"
        element={
          <RoleGate allowed={perms.canManageInstallations || perms.canReadOrgs}>
            <StaffInstallationsPage />
          </RoleGate>
        }
      />
      <Route
        path="devices"
        element={
          <RoleGate allowed={perms.canReadInventory}>
            <StaffDevicesPage />
          </RoleGate>
        }
      />
      <Route
        path="support"
        element={
          <RoleGate allowed={perms.canViewSupportSessions}>
            <StaffSupportPage />
          </RoleGate>
        }
      />
      <Route path="audit" element={<StaffAuditPage />} />
    </Routes>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <ToastProvider>
        <AuthProvider>
          <SupportSessionProvider>
            <LiveProvider>
              <BrowserRouter>
                <TourProvider>
                  <RouteErrorBoundary>
                    <Suspense fallback={<FullPageLoader />}>
                      <Routes>
                <Route
                  path="/login"
                  element={
                    <PublicOnly>
                      <LoginPage />
                    </PublicOnly>
                  }
                />
                <Route
                  path="/staff/login"
                  element={
                    <PublicOnly>
                      <StaffLoginPage />
                    </PublicOnly>
                  }
                />

                <Route
                  element={
                    <RequireTenantAccess>
                      <AppShell />
                    </RequireTenantAccess>
                  }
                >
                  <Route index element={<DashboardPage />} />
                  <Route path="slots/:slotId" element={<SlotDetailPage />} />
                  <Route path="alerts" element={<AlertsPage />} />
                  <Route path="groups" element={<GroupsPage />} />
                  <Route path="reports" element={<ReportsPage />} />
                  <Route path="members" element={<MembersPage />} />
                  <Route path="install-requests" element={<InstallRequestsPage />} />
                  <Route path="audit" element={<AuditLogPage />} />
                  <Route path="forbidden" element={<ForbiddenPage />} />
                  {DevKitPage ? <Route path="dev/kit" element={<DevKitPage />} /> : null}
                  <Route path="*" element={<NotFoundPage embedded />} />
                </Route>

                <Route
                  path="/platform/*"
                  element={
                    <RequireStaff>
                      <StaffShell />
                    </RequireStaff>
                  }
                >
                  <Route path="*" element={<StaffRoutes />} />
                </Route>

                <Route path="*" element={<NotFoundPage />} />
                      </Routes>
                    </Suspense>
                  </RouteErrorBoundary>
                  <GuidedTourOverlay />
                </TourProvider>
              </BrowserRouter>
            </LiveProvider>
          </SupportSessionProvider>
        </AuthProvider>
      </ToastProvider>
    </ErrorBoundary>
  );
}
