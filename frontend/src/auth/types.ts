// Shapes from backend/apps/accounts/views.py, serializers.py, and platform_gate.py.

export type OrgRole = 'owner' | 'operator' | 'viewer';
export type StaffRole = 'admin' | 'support' | 'hardware' | 'installer';
export type SupportSessionMode = 'read_only' | 'owner_approved';

export interface UserProfile {
  id: number;
  username: string;
  email: string | null;
  phone_number: string | null;
  roles: string[];
  org_id: string | null;
  org_name: string | null;
  is_platform_staff: boolean;
  staff_role: StaffRole | null;
  mfa_enabled?: boolean;
}

/** POST /auth/login/, /auth/otp/verify/, /auth/switch-org/ */
export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  user: UserProfile;
}

/** 403 from /auth/login/ when a platform-staff account needs TOTP. */
export interface MfaRequired {
  error: 'mfa_required';
  detail: string;
  enrolled: boolean;
}

/** POST /auth/otp/request/ */
export interface OtpRequestResponse {
  sent: boolean;
  channel: 'sms' | 'email';
  expires_in_sec: number;
}

/** GET /auth/orgs/ item */
export interface OrgMembership {
  org_id: string;
  org_name: string;
  base_role: OrgRole;
  roles: OrgRole[];
  joined_at: string | null;
}

/** POST /auth/mfa/setup/ */
export interface MfaSetupResponse {
  secret: string;
  otpauth_uri: string;
  confirmed: boolean;
}

/** POST /auth/mfa/confirm/ */
export interface MfaConfirmResponse {
  confirmed: boolean;
}

export interface SupportSessionInfo {
  accessToken: string;
  orgId: string;
  orgName: string;
  incidentId: string;
  reason: string;
  startedAt: string;
  endsAt: string;
  mode: SupportSessionMode;
  pendingOwnerApproval?: boolean;
}

export interface ShellCounts {
  slots: number;
  activeAlerts: number;
  pendingInstalls: number;
  openSupportSessions: number;
}
