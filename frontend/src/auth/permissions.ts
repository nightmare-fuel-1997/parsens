import { useAuth } from './AuthContext';
import { useSupportSession } from './SupportSessionContext';
import type { OrgRole, StaffRole } from './types';

export function orgRoleLabel(role?: string | null): string {
  switch (role) {
    case 'owner':
      return 'مالک سازمان';
    case 'operator':
      return 'اپراتور';
    case 'viewer':
      return 'مشاهده‌گر';
    default:
      return 'عضو';
  }
}

export function staffRoleLabel(role?: string | null): string {
  switch (role) {
    case 'admin':
      return 'مدیر پلتفرم';
    case 'support':
      return 'پشتیبانی پارسنس';
    case 'hardware':
      return 'تیم سخت‌افزار';
    case 'installer':
      return 'نصاب مجاز';
    default:
      return 'کارکنان پلتفرم';
  }
}

export function usePermissions() {
  const { user } = useAuth();
  const { session } = useSupportSession();

  const roles = (user?.roles ?? []) as OrgRole[];
  const isStaff = Boolean(user?.is_platform_staff);
  const staffRole: StaffRole | null = user?.staff_role ?? null;
  const lockedBySupportSession = Boolean(isStaff && session && session.mode === 'read_only');
  const supportWritable = Boolean(isStaff && session && session.mode === 'owner_approved');

  const isOwner = !isStaff && roles.includes('owner');
  const isOperator = !isStaff && (roles.includes('owner') || roles.includes('operator'));
  const isViewer = !isStaff && !isOperator && roles.includes('viewer');

  return {
    isStaff,
    staffRole,
    lockedBySupportSession,
    // Tenant permissions (respect support_session read-only lock)
    isOwner,
    isOperator,
    isViewer,
    canAckAlert: (isOperator || supportWritable) && !lockedBySupportSession,
    canManageThresholds: (isOperator || supportWritable) && !lockedBySupportSession,
    canManageGroups: isOwner && !lockedBySupportSession,
    canManageMembers: isOwner && !lockedBySupportSession,
    canRequestInstall: isOwner && !lockedBySupportSession,
    canSendCommands: isOperator && !lockedBySupportSession,
    // Platform staff permissions (mirroring backend/apps/accounts/platform_gate.py)
    canReadOrgs: isStaff && (staffRole === 'admin' || staffRole === 'support'),
    canWriteOrgs: isStaff && staffRole === 'admin',
    canReviewInstallRequests: isStaff && (staffRole === 'admin' || staffRole === 'support'),
    canReadInventory: isStaff && (staffRole === 'hardware' || staffRole === 'admin' || staffRole === 'support'),
    canWriteInventory: isStaff && (staffRole === 'hardware' || staffRole === 'admin'),
    canManageInstallations: isStaff && (staffRole === 'installer' || staffRole === 'admin'),
    canViewSupportSessions: isStaff && (staffRole === 'admin' || staffRole === 'support'),
  };
}
