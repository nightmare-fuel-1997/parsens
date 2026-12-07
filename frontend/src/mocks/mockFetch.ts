// Dev-only fake backend so the UI can be run and checked without Django.
// Enabled only in `vite --mode mock` (see main.tsx); never part of a normal build path.
//
// Accounts:
//   "single@parsense.ir" + password    -> tenant user (1 org, skips org picker)
//   any other tenant id + password     -> tenant user (3 orgs, triggers Step 3 org picker)
//   password "wrong"                   -> 401 invalid credentials
//   "staff" / "support@parsense.ir"    -> 403 mfa_required (enrolled: true) until mfa_code "123456"
//   "newstaff@parsense.ir"             -> 403 mfa_required (enrolled: false) until mfa/confirm "123456"
//   OTP code "123456"                  -> success, anything else -> 401

import type { LoginResponse, OrgMembership, UserProfile } from '../auth/types';
import type {
  AuditLogItem,
  AuthMethodKind,
  DeviceUnitItem,
  InstallationJobItem,
  InstallationRequest,
  OrgMemberItem,
  OrgRoleValue,
  PlatformAuditLogItem,
  PlatformOrgItem,
  ReportMetric,
  RoleScopeItem,
  SupportSessionRecord,
  TelemetryRange,
} from '../api/types';
import {
  getDailyRangeForReport,
  getLatestForSlot,
  getMockAggregatesForSlot,
  getSeriesForSlot,
  getSlotReportRows,
  INITIAL_ALERTS,
  MOCK_ALERT_SUBSCRIPTIONS,
  MOCK_AUDIT_LOGS,
  MOCK_DEVICE_UNITS,
  MOCK_GROUPS,
  MOCK_HARDWARE_HISTORY,
  MOCK_INSTALL_REQUESTS,
  MOCK_INSTALLATION_JOBS,
  MOCK_MEMBER_SCOPES,
  MOCK_MUTES,
  MOCK_ORG_MEMBERS,
  MOCK_PENDING_INVITES,
  MOCK_PLATFORM_AUDIT_LOGS,
  MOCK_PLATFORM_ORGS,
  MOCK_RECONCILIATION,
  MOCK_SLOT_COMMANDS,
  MOCK_SLOT_PHOTOS,
  MOCK_SLOTS,
  MOCK_SUPPORT_SESSIONS,
  MOCK_THRESHOLD_PROFILES,
  MOCK_THRESHOLDS,
  ORG_ALBORZ_ID,
  ORG_RAZI_ID,
  ORG_SEPEHR_ID,
} from './mockData';

const ORGS: OrgMembership[] = [
  {
    org_id: ORG_SEPEHR_ID,
    org_name: 'سردخانه‌ی مرکزی تهران — شرکت پخش فرآورده‌های لبنی',
    base_role: 'owner',
    roles: ['owner'],
    joined_at: '2026-03-02T08:00:00Z',
  },
  {
    org_id: ORG_RAZI_ID,
    org_name: 'داروخانه زنجیره‌ای رازی — انبار مرکزی',
    base_role: 'operator',
    roles: ['operator'],
    joined_at: '2026-06-11T08:00:00Z',
  },
  {
    org_id: ORG_ALBORZ_ID,
    org_name: 'داروپخش البرز — شعبه تازه راه‌اندازی',
    base_role: 'owner',
    roles: ['owner'],
    joined_at: '2026-11-26T09:00:00Z',
  },
];

let singleOrgMode = false;
let newStaffEnrolled = false;
let sessionOrgId: string | null = null;
let alertsState = INITIAL_ALERTS.map((a) => ({ ...a }));
let groupsState = MOCK_GROUPS.map((g) => ({ ...g }));
let slotsState = MOCK_SLOTS.map((s) => ({ ...s }));
let historyState = MOCK_HARDWARE_HISTORY.map((h) => ({ ...h }));
let thresholdsState = MOCK_THRESHOLDS.map((t) => ({ ...t }));
let profilesState = MOCK_THRESHOLD_PROFILES.map((p) => ({ ...p }));
let mutesState = MOCK_MUTES.map((m) => ({ ...m }));
let subsState = MOCK_ALERT_SUBSCRIPTIONS.map((s) => ({ ...s }));
let commandsState = MOCK_SLOT_COMMANDS.map((c) => ({ ...c }));
const rocState = new Map<string, Record<string, unknown>>(
  MOCK_SLOTS.filter((s) => s.roc_config).map((s) => [s.id, { ...s.roc_config! }]),
);
const membersState: Record<string, OrgMemberItem[]> = Object.fromEntries(
  Object.entries(MOCK_ORG_MEMBERS).map(([orgId, list]) => [orgId, list.map((m) => ({ ...m }))]),
);
const memberScopesState: Record<number, RoleScopeItem[]> = Object.fromEntries(
  Object.entries(MOCK_MEMBER_SCOPES).map(([id, list]) => [Number(id), list.map((s) => ({ ...s }))]),
);
let installRequestsState: InstallationRequest[] = MOCK_INSTALL_REQUESTS.map((r) => ({ ...r }));
const auditLogsState: Record<string, AuditLogItem[]> = Object.fromEntries(
  Object.entries(MOCK_AUDIT_LOGS).map(([orgId, list]) => [orgId, list.map((item) => ({ ...item }))]),
);
let platformOrgsState: PlatformOrgItem[] = MOCK_PLATFORM_ORGS.map((o) => ({ ...o }));
let unitsState: DeviceUnitItem[] = MOCK_DEVICE_UNITS.map((u) => ({ ...u }));
let jobsState: InstallationJobItem[] = MOCK_INSTALLATION_JOBS.map((j) => ({ ...j }));
let supportSessionsState: SupportSessionRecord[] = MOCK_SUPPORT_SESSIONS.map((s) => ({ ...s }));
let platformAuditState: PlatformAuditLogItem[] = MOCK_PLATFORM_AUDIT_LOGS.map((a) => ({ ...a }));
let nextMemberId = 400;
let nextRequestNum = 120;
let nextJobNum = 106;

function computeScopeLabels(scopes: RoleScopeItem[]): string[] {
  if (!scopes.length) return ['کل سازمان'];
  const labels: string[] = [];
  scopes.forEach((sc) => {
    if (sc.group_id) {
      const grp = groupsState.find((g) => g.id === sc.group_id);
      if (grp && !labels.includes(grp.name)) labels.push(grp.name);
    } else if (sc.slot_id) {
      const slot = slotsState.find((s) => s.id === sc.slot_id);
      if (slot && !labels.includes(slot.name)) labels.push(slot.name);
    }
  });
  return labels.length ? labels : ['کل سازمان'];
}

function readActiveOrgId(init?: RequestInit): string {
  const headers = init?.headers;
  if (headers && typeof headers === 'object' && !Array.isArray(headers)) {
    const h = headers instanceof Headers ? headers.get('X-Org-Id') : (headers as Record<string, string>)['X-Org-Id'];
    if (h) return h;
  }
  if (sessionOrgId) return sessionOrgId;
  try {
    const ssRaw = sessionStorage.getItem('parsense-support-session') ?? localStorage.getItem('parsense-support-session');
    if (ssRaw) {
      const parsed = JSON.parse(ssRaw) as { orgId?: string };
      if (parsed.orgId) return parsed.orgId;
    }
    const raw = localStorage.getItem('parsense-user');
    if (raw) {
      const parsed = JSON.parse(raw) as { org_id?: string | null };
      if (parsed.org_id) return parsed.org_id;
    }
  } catch {
    /* ignore */
  }
  return ORG_SEPEHR_ID;
}

function tenantUser(org: OrgMembership = ORGS[0]): UserProfile {
  return {
    id: 7,
    username: 'مهندس رضا کاظمی',
    email: 'demo@parsense.ir',
    phone_number: '+989120000000',
    roles: org.roles,
    org_id: org.org_id,
    org_name: org.org_name,
    is_platform_staff: false,
    staff_role: null,
  };
}

const STAFF_USER: UserProfile = {
  id: 1,
  username: 'نگار رستمی',
  email: 'support@parsense.ir',
  phone_number: null,
  roles: [],
  org_id: null,
  org_name: null,
  is_platform_staff: true,
  staff_role: 'support',
};

const ok = (user: UserProfile): LoginResponse => ({
  access_token: 'mock-access',
  refresh_token: 'mock-refresh',
  user,
});

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function readBody(init?: RequestInit): Record<string, unknown> {
  if (!init?.body || typeof init.body !== 'string') return {};
  try {
    return JSON.parse(init.body) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function isStaffWithoutSupportSession(): boolean {
  if (sessionOrgId) return false;
  try {
    const ss = sessionStorage.getItem('parsense-support-session');
    if (ss) return false;
    const raw = localStorage.getItem('parsense-user');
    if (raw) {
      const parsed = JSON.parse(raw) as { is_platform_staff?: boolean };
      return Boolean(parsed.is_platform_staff);
    }
  } catch {
    /* ignore */
  }
  return false;
}

const isStaffIdentifier = (id: string) =>
  id === 'staff' ||
  id === 'support@parsense.ir' ||
  id === 'newstaff@parsense.ir' ||
  id === 'admin@parsense.ir' ||
  id === 'hardware@parsense.ir' ||
  id === 'installer@parsense.ir';

function staffUserFor(id: string): UserProfile {
  if (id === 'admin@parsense.ir') {
    return { ...STAFF_USER, id: 2, username: 'مریم توکلی', email: id, staff_role: 'admin' };
  }
  if (id === 'hardware@parsense.ir') {
    return { ...STAFF_USER, id: 3, username: 'کیوان صدری', email: id, staff_role: 'hardware' };
  }
  if (id === 'installer@parsense.ir') {
    return { ...STAFF_USER, id: 41, username: 'امیر حسینی', email: id, staff_role: 'installer' };
  }
  return STAFF_USER;
}

const realFetch = window.fetch.bind(window);

window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  const parsed = new URL(url, location.origin);
  const path = parsed.pathname;
  if (!path.startsWith('/api/v1/')) return realFetch(input, init);

  await new Promise((r) => setTimeout(r, 90));
  const method = (init?.method ?? 'GET').toUpperCase();
  const body = readBody(init);
  const id = String(body.identifier ?? '').trim().toLowerCase();
  const activeOrgId = readActiveOrgId(init);

  switch (path) {
    case '/api/v1/auth/login/':
      if (body.password === 'wrong') return json(401, { error: 'invalid credentials' });
      if (isStaffIdentifier(id)) {
        const enrolled = id !== 'newstaff@parsense.ir' || newStaffEnrolled;
        if (!enrolled) {
          return json(403, {
            error: 'mfa_required',
            detail: 'no confirmed MFA enrollment — POST /auth/mfa/setup/',
            enrolled: false,
          });
        }
        if (body.mfa_code !== '123456') {
          return json(403, {
            error: 'mfa_required',
            detail: 'platform-staff accounts must verify a TOTP code',
            enrolled: true,
          });
        }
        sessionOrgId = null;
        return json(200, ok(staffUserFor(id)));
      }
      singleOrgMode = id === 'single@parsense.ir';
      sessionOrgId = ORGS[0].org_id;
      return json(200, ok(tenantUser()));
    case '/api/v1/auth/otp/request/': {
      if (isStaffIdentifier(id)) return json(404, { error: 'account not eligible for otp' });
      const ch = body.channel === 'sms' || body.channel === 'email' ? body.channel : id.includes('@') ? 'email' : 'sms';
      return json(200, { sent: true, channel: ch, expires_in_sec: 120 });
    }
    case '/api/v1/auth/otp/verify/':
      if (body.code !== '123456') return json(401, { error: 'invalid_or_expired_otp' });
      singleOrgMode = id === 'single@parsense.ir';
      sessionOrgId = ORGS[0].org_id;
      return json(200, ok(tenantUser()));
    case '/api/v1/auth/mfa/setup/':
      return json(200, {
        secret: 'JBSWY3DPEHPK3PXP',
        otpauth_uri: `otpauth://totp/Parsense:${encodeURIComponent(id || 'staff')}?secret=JBSWY3DPEHPK3PXP&issuer=Parsense`,
        confirmed: false,
      });
    case '/api/v1/auth/mfa/confirm/':
      if (body.code !== '123456') return json(400, { error: 'invalid or already-confirmed code' });
      newStaffEnrolled = true;
      return json(200, { confirmed: true });
    case '/api/v1/auth/token/refresh/':
      return json(200, { access: 'mock-access' });
    case '/api/v1/auth/orgs/':
      return json(200, singleOrgMode ? [ORGS[0]] : ORGS);
    case '/api/v1/auth/switch-org/': {
      const org = ORGS.find((o) => o.org_id === body.org_id);
      if (!org) return json(403, { error: 'not a member' });
      sessionOrgId = org.org_id;
      return json(200, ok(tenantUser(org)));
    }
    case '/api/v1/groups/': {
      if (method === 'POST') {
        const created = {
          id: `grp-${Date.now()}`,
          org_id: activeOrgId,
          name: String(body.name ?? 'گروه جدید'),
          description: body.description ? String(body.description) : null,
          slot_count: 0,
          created_at: new Date().toISOString(),
        };
        groupsState = [...groupsState, created];
        return json(201, created);
      }
      return json(200, groupsState.filter((g) => g.org_id === activeOrgId));
    }
    case '/api/v1/slots/': {
      if (method === 'POST') {
        const grp = groupsState.find((g) => g.id === body.group_id);
        const created = {
          id: `slot-${Date.now()}`,
          org_id: activeOrgId,
          group_id: grp ? grp.id : null,
          group_name: grp ? grp.name : null,
          name: String(body.name ?? 'جایگاه جدید'),
          code: String(body.code ?? `SP-${Math.floor(260200 + Math.random() * 700)}`),
          location_note: body.location_note ? String(body.location_note) : null,
          active_unit_id: null,
          hardware_id: null,
          provisioning_status: 'PENDING_INSTALL' as const,
          supported_metrics: ['temp', 'humidity'],
          report_interval_sec: Number(body.report_interval_sec ?? 60),
          roc_config: null,
          last_diag: null,
          last_diag_at: null,
          created_at: new Date().toISOString(),
        };
        slotsState = [...slotsState, created];
        return json(201, created);
      }
      return json(200, slotsState.filter((s) => s.org_id === activeOrgId));
    }
    case '/api/v1/alerts/': {
      const statusFilter = parsed.searchParams.get('status')?.toUpperCase();
      const slotFilter = parsed.searchParams.get('slot_id');
      let list = alertsState.filter((a) => a.org_id === activeOrgId);
      if (statusFilter) list = list.filter((a) => a.status.toUpperCase() === statusFilter);
      if (slotFilter) list = list.filter((a) => a.slot_id === slotFilter);
      return json(200, list);
    }
    case '/api/v1/thresholds/': {
      if (method === 'POST') {
        const slotId = String(body.slot_id ?? '');
        const metricCode = String(body.metric_code ?? 'temp');
        const idx = thresholdsState.findIndex((t) => t.slot_id === slotId && t.metric_code === metricCode);
        const updated = {
          id: idx >= 0 ? thresholdsState[idx].id : `thr-${Date.now()}`,
          slot_id: slotId,
          metric_code: metricCode,
          min_value: body.min_value === null ? null : Number(body.min_value ?? 0),
          max_value: body.max_value === null ? null : Number(body.max_value ?? 30),
          hysteresis: body.hysteresis != null ? Number(body.hysteresis) : 0.5,
          breach_duration_sec: body.breach_duration_sec != null ? Number(body.breach_duration_sec) : 120,
          severity: String(body.severity ?? 'CRITICAL'),
          is_enabled: body.is_enabled !== false,
        };
        if (idx >= 0) thresholdsState[idx] = { ...thresholdsState[idx], ...updated };
        else thresholdsState = [...thresholdsState, updated];
        return json(200, updated);
      }
      const slotFilter = parsed.searchParams.get('slot_id');
      return json(200, slotFilter ? thresholdsState.filter((t) => t.slot_id === slotFilter) : thresholdsState);
    }
    case '/api/v1/alerts/export/': {
      const orgAlerts = alertsState.filter((a) => a.org_id === activeOrgId);
      const lines = [
        'alert_id,slot_name,alert_type,severity,status,trigger_value,threshold_value,jalali_triggered_at,message',
        ...orgAlerts.map((a) =>
          [
            a.alert_id,
            `"${a.slot_name}"`,
            a.alert_type,
            a.severity,
            a.status,
            a.trigger_value ?? '',
            a.threshold_value ?? '',
            `"${a.jalali_triggered_at}"`,
            `"${a.message}"`,
          ].join(','),
        ),
      ];
      return new Response('\uFEFF' + lines.join('\n'), {
        status: 200,
        headers: {
          'Content-Type': 'text/csv; charset=utf-8',
          'Content-Disposition': 'attachment; filename="parsense-alerts.csv"',
        },
      });
    }
    case '/api/v1/threshold-profiles/': {
      if (method === 'POST') {
        const created = {
          id: `prof-${Date.now()}`,
          name: String(body.name ?? 'پروفیل جدید'),
          description: body.description ? String(body.description) : null,
          rules: (body.rules as Record<string, { min?: number | null; max?: number | null; hysteresis?: number | null }>) ?? {},
          summary: String(body.summary ?? 'سفارشی'),
          created_at: new Date().toISOString(),
        };
        profilesState = [...profilesState, created];
        return json(201, created);
      }
      return json(200, profilesState);
    }
    case '/api/v1/mutes/': {
      if (method === 'POST') {
        const startsAt = String(body.starts_at ?? new Date().toISOString());
        const endsAt = String(body.ends_at ?? new Date(Date.now() + 7200_000).toISOString());
        const endClock = new Intl.DateTimeFormat('en-GB', {
          timeZone: 'Asia/Tehran',
          hour: '2-digit',
          minute: '2-digit',
          hour12: false,
        }).format(new Date(endsAt));
        const created = {
          id: `mute-${Date.now()}`,
          org_id: activeOrgId,
          group_id: body.group_id ? String(body.group_id) : null,
          slot_id: body.slot_id ? String(body.slot_id) : null,
          reason: String(body.reason ?? 'سرویس دوره‌ای'),
          starts_at: startsAt,
          ends_at: endsAt,
          ends_at_jalali: endClock,
          is_active: true,
        };
        mutesState = [created, ...mutesState];
        return json(201, created);
      }
      return json(200, mutesState.filter((m) => m.org_id === activeOrgId && m.is_active));
    }
    case '/api/v1/alert-subscriptions/': {
      if (method === 'POST') {
        const grp = MOCK_GROUPS.find((g) => g.id === body.group_id);
        const created = {
          id: `sub-${Date.now()}`,
          user_id: 7,
          group_id: body.group_id ? String(body.group_id) : null,
          slot_id: body.slot_id ? String(body.slot_id) : null,
          scope_label: grp ? grp.name : 'کل سازمان (همه گروه‌ها)',
          min_severity: String(body.min_severity ?? 'WARNING'),
          channels: (Array.isArray(body.channels) ? body.channels : ['in_app', 'sms']) as ('in_app' | 'sms' | 'email')[],
          is_enabled: body.is_enabled !== false,
        };
        subsState = [created, ...subsState];
        return json(201, created);
      }
      return json(200, subsState);
    }
    case '/api/v1/provisioning/requests/': {
      if (method === 'POST') {
        const count = Math.max(1, Number(body.requested_slot_count ?? 1));
        const notes = body.notes ? String(body.notes).trim() : null;
        const groupName = body.group_name ? String(body.group_name).trim() : null;
        const profileName = body.threshold_profile_name ? String(body.threshold_profile_name).trim() : 'سفارشی';
        const code = `IR-${nextRequestNum}`;
        nextRequestNum += 1;
        const created: InstallationRequest = {
          id: `req-${code.toLowerCase()}`,
          code,
          org_id: activeOrgId,
          requested_by_id: '7',
          requested_by_label: 'مهندس رضا کاظمی · هم‌اکنون',
          requested_slot_count: count,
          title: groupName ? `${groupName} (${count} جایگاه)` : `درخواست نصب ${count} جایگاه جدید`,
          group_name: groupName,
          target_slot_name: `${count} جایگاه درخواستی`,
          threshold_profile_name: profileName,
          notes,
          status: 'PENDING_REVIEW',
          rejection_reason: null,
          reviewed_at: null,
          created_at: new Date().toISOString(),
          created_jalali: 'امروز',
        };
        installRequestsState = [created, ...installRequestsState];
        const prevAudit = auditLogsState[activeOrgId] ?? [];
        auditLogsState[activeOrgId] = [
          {
            id: `aud-${Date.now()}`,
            timestamp: new Date().toISOString(),
            jalali_timestamp: 'امروز هم‌اکنون',
            actor_id: 7,
            actor_username: 'r.kazemi',
            actor_display_name: 'مهندس رضا کاظمی',
            actor_category: 'member',
            action: 'INSTALL_REQUEST_CREATED',
            action_title_fa: `ثبت درخواست نصب ${code}`,
            summary_fa: `مهندس رضا کاظمی · ${count} جایگاه · ${groupName ?? 'بدون گروه'}`,
            ip_address: '5.120.44.10',
            group_id: null,
            slot_id: null,
            slot_name: null,
            details: { code, requested_slot_count: count, notes },
          },
          ...prevAudit,
        ];
        return json(201, created);
      }
      const statusFilter = parsed.searchParams.get('status')?.toLowerCase();
      const orgReqs = isStaffWithoutSupportSession()
        ? installRequestsState.map((r) => ({
            ...r,
            org_name: platformOrgsState.find((o) => o.org_id === r.org_id)?.name ?? 'سازمان پارسنس',
          }))
        : installRequestsState.filter((r) => r.org_id === activeOrgId);
      const filtered =
        statusFilter === 'pending'
          ? orgReqs.filter((r) => ['PENDING_REVIEW', 'APPROVED', 'SCHEDULED'].includes(r.status))
          : orgReqs;
      return json(200, filtered);
    }
    case '/api/v1/provisioning/jobs/':
      return json(200, jobsState);
    case '/api/v1/audit-logs/': {
      const slotFilter = parsed.searchParams.get('slot_id');
      let logs = auditLogsState[activeOrgId] ?? [];
      if (slotFilter) {
        logs = logs.filter((l) => String(l.slot_id ?? '') === String(slotFilter));
      }
      return json(200, logs);
    }
    case '/api/v1/reconciliation/':
      return json(
        200,
        MOCK_RECONCILIATION[activeOrgId] ?? {
          day: '2026-11-27',
          jalali_day: '۶ آذر ۱۴۰۵',
          org_id: activeOrgId,
          provisioned_slots: 0,
          telemetry_rows: 0,
          alerts_triggered: 0,
          open_alerts: 0,
          commands_issued: 0,
          commands_timed_out: 0,
        },
      );
    case '/api/v1/platform/orgs/': {
      if (method === 'POST') {
        const name = String(body.name ?? '').trim();
        if (!name) return json(400, { detail: 'نام سازمان الزامی است' });
        const orgId = `0b6f2a52-6a5e-4c8e-9d43-${Date.now().toString().slice(-12).padStart(12, '0')}`;
        const phone = body.contact_phone ? String(body.contact_phone).trim() : null;
        const email = body.contact_email ? String(body.contact_email).trim() : null;
        const created: PlatformOrgItem = {
          org_id: orgId,
          name,
          national_id: body.national_id ? String(body.national_id).trim() : null,
          contact_email: email,
          contact_phone: phone,
          owner_contact_masked: phone ?? email ?? 'مالک دعوت‌شده',
          is_active: true,
          created_at: new Date().toISOString(),
          created_jalali: 'امروز',
          group_count: 0,
          slot_count: 0,
          online_count: 0,
          offline_count: 0,
          open_alert_count: 0,
          has_open_support_session: false,
        };
        platformOrgsState = [created, ...platformOrgsState];
        platformAuditState = [
          {
            id: `pa-${Date.now()}`,
            timestamp: new Date().toISOString(),
            jalali_timestamp: 'امروز هم‌اکنون',
            actor_username: 'm.tavakoli',
            actor_display_name: 'مریم توکلی',
            actor_role: 'admin',
            action: 'PLATFORM_ORG_CREATED',
            action_title_fa: 'ایجاد سازمان جدید و دعوت مالک',
            target_type: 'organization',
            target_id: orgId,
            summary_fa: `${name} · Asia/Tehran`,
            ip_address: '91.98.12.3',
            details: { org_id: orgId, name },
          },
          ...platformAuditState,
        ];
        return json(201, created);
      }
      return json(200, platformOrgsState);
    }
    case '/api/v1/platform/devices/units/': {
      if (method === 'POST') {
        const unitId = String(body.unit_id ?? `SP-${Math.floor(260200 + Math.random() * 600)}`).trim();
        const hwId = String(body.hardware_id ?? `STM32-4G-${Date.now().toString(16).toUpperCase().slice(-6)}`).trim();
        const created: DeviceUnitItem = {
          unit_id: unitId,
          hardware_id: hwId,
          state: 'REGISTERED',
          model: String(body.model ?? 'PARSENSE-TH-4G'),
          fw_version: '1.8.4',
          batch: String(body.batch ?? '2026-Q4-A'),
          slot_id: null,
          slot_name: null,
          org_name: null,
          desired_config_version: 1,
          applied_config_version: 0,
          credential_active: true,
          is_online: false,
          last_seen_label: 'ثبت جدید در انبار',
          created_at: new Date().toISOString(),
          bound_at: null,
          retired_at: null,
        };
        unitsState = [created, ...unitsState];
        platformAuditState = [
          {
            id: `pa-${Date.now()}`,
            timestamp: new Date().toISOString(),
            jalali_timestamp: 'امروز هم‌اکنون',
            actor_username: 'k.sadri',
            actor_display_name: 'کیوان صدری',
            actor_role: 'hardware',
            action: 'DEVICE_UNIT_REGISTERED',
            action_title_fa: 'ثبت سنسورپک جدید در انبار کارخانه',
            target_type: 'device_unit',
            target_id: unitId,
            summary_fa: `${hwId} · ${created.model}`,
            ip_address: '91.98.12.14',
            details: { unit_id: unitId, hardware_id: hwId },
          },
          ...platformAuditState,
        ];
        return json(201, {
          unit: created,
          mqtt_username: `ps_${unitId.toLowerCase().replace(/[^a-z0-9]/g, '')}`,
          mqtt_password: `P@${Math.random().toString(36).slice(2, 10)}!`,
          claim_code: `CLM-${unitId.slice(-4)}`,
        });
      }
      const st = parsed.searchParams.get('state')?.toUpperCase();
      const list = st ? unitsState.filter((u) => u.state === st) : unitsState;
      return json(200, { units: list, count: list.length });
    }
    case '/api/v1/platform/support/sessions/':
      return json(200, supportSessionsState);
    case '/api/v1/platform/support/tasks/dispatch/': {
      const task = String(body.task ?? 'rebuild_threshold_cache');
      const reasonText = String(body.reason ?? '');
      const dispatched =
        task === 'rebuild_slot_cache'
          ? `invalidated caches for slot ${body.slot_id ?? 101}`
          : task === 'trigger_los_watchdog'
            ? 'los watchdog sweep dispatched'
            : 'threshold recache dispatched';
      platformAuditState = [
        {
          id: `pa-${Date.now()}`,
          timestamp: new Date().toISOString(),
          jalali_timestamp: 'امروز هم‌اکنون',
          actor_username: 'n.rostami',
          actor_display_name: 'نگار رستمی',
          actor_role: 'support',
          action: 'SUPPORT_OP_TASK_DISPATCH',
          action_title_fa: 'اجرای عملیات پشتیبانی پلتفرم',
          target_type: 'support_session',
          target_id: activeOrgId,
          summary_fa: `${task} · ${reasonText}`,
          ip_address: '91.98.12.7',
          details: { task, reason: reasonText, dispatched },
        },
        ...platformAuditState,
      ];
      return json(202, { task, dispatched });
    }
    case '/api/v1/platform/audit-logs/':
      return json(200, platformAuditState);
    case '/api/v1/org/members/': {
      if (method === 'POST') {
        const list = membersState[activeOrgId] ?? [];
        const email = body.email ? String(body.email).trim() : null;
        const phone = body.phone_number ? String(body.phone_number).trim() : null;
        const username = body.username
          ? String(body.username).trim()
          : email?.split('@')[0] || phone?.replace(/[^0-9]/g, '') || `user-${nextMemberId}`;
        if (!email && !phone && !username) {
          return json(400, { detail: 'ایمیل یا شماره موبایل الزامی است' });
        }
        const first = body.first_name ? String(body.first_name).trim() : '';
        const last = body.last_name ? String(body.last_name).trim() : '';
        const displayName =
          (body.display_name ? String(body.display_name).trim() : '') ||
          [first, last].filter(Boolean).join(' ') ||
          username;
        const role = (['owner', 'operator', 'viewer'].includes(String(body.role)) ? String(body.role) : 'operator') as OrgRoleValue;
        const authMethods: AuthMethodKind[] = [];
        if (email) authMethods.push('email');
        if (phone) authMethods.push('sms');
        if (!authMethods.length) authMethods.push('password');
        const created: OrgMemberItem = {
          member_id: nextMemberId,
          user_id: nextMemberId + 50,
          username,
          display_name: displayName,
          email,
          phone_number: phone,
          role,
          is_active: true,
          joined_at: new Date().toISOString(),
          joined_jalali: 'هم‌اکنون',
          last_active_label: 'دعوت جدید',
          auth_methods: authMethods,
          scope_labels: ['کل سازمان'],
        };
        nextMemberId += 1;
        memberScopesState[created.member_id] = [];
        membersState[activeOrgId] = [created, ...list];
        return json(201, created);
      }
      const list = (membersState[activeOrgId] ?? []).map((m) => ({
        ...m,
        scope_labels: computeScopeLabels(memberScopesState[m.member_id] ?? []),
      }));
      return json(200, list);
    }
    case '/api/v1/org/invitations/':
      return json(200, MOCK_PENDING_INVITES[activeOrgId] ?? []);
    case '/api/v1/platform/support/session/': {
      const targetOrgId = String(body.org_id ?? ORGS[0].org_id);
      sessionOrgId = targetOrgId;
      return json(200, {
        access_token: 'mock-support-access',
        org_id: targetOrgId,
        incident_id: String(body.incident_id ?? 'تیکت ۴۸۲۱'),
        expires_in_sec: 1800,
      });
    }
    default:
      break;
  }

  const grpMatch = path.match(/^\/api\/v1\/groups\/([^/]+)\/$/);
  if (grpMatch) {
    const idx = groupsState.findIndex((g) => g.id === grpMatch[1]);
    if (idx < 0) return json(404, { detail: 'group not found' });
    if (method === 'PATCH') {
      const nextName = body.name ? String(body.name) : groupsState[idx].name;
      groupsState[idx] = {
        ...groupsState[idx],
        name: nextName,
        description: body.description !== undefined ? (body.description ? String(body.description) : null) : groupsState[idx].description,
      };
      slotsState = slotsState.map((s) => (s.group_id === grpMatch[1] ? { ...s, group_name: nextName } : s));
      return json(200, groupsState[idx]);
    }
    if (method === 'DELETE') {
      groupsState = groupsState.filter((g) => g.id !== grpMatch[1]);
      slotsState = slotsState.map((s) => (s.group_id === grpMatch[1] ? { ...s, group_id: null, group_name: null } : s));
      return new Response(null, { status: 204 });
    }
    return json(200, groupsState[idx]);
  }

  // Telemetry summary + report endpoints
  if (path === '/api/v1/slots/telemetry/summary/' && method === 'GET') {
    const limit = Math.max(0, Math.min(100, Number(parsed.searchParams.get('limit') ?? '24')));
    const orgSlots = slotsState.filter((s) => s.org_id === activeOrgId && s.provisioning_status !== 'PENDING_INSTALL' && s.provisioning_status !== 'PENDING_INSTALLATION');
    const items: Record<string, { latest: ReturnType<typeof getLatestForSlot>; series: ReturnType<typeof getSeriesForSlot> }> = {};
    orgSlots.forEach((slot) => {
      items[String(slot.id)] = {
        latest: getLatestForSlot(slot),
        series: limit > 0 ? getSeriesForSlot(slot, '24h').slice(-limit) : [],
      };
    });
    return json(200, { items });
  }

  if (path === '/api/v1/telemetry/report-summary/' && method === 'GET') {
    const preset = (parsed.searchParams.get('preset') ?? '7d') as 'today' | '7d' | '30d';
    const metric = (parsed.searchParams.get('metric') ?? 'temp') as ReportMetric;
    const groupId = parsed.searchParams.get('group_id');
    const slotId = parsed.searchParams.get('slot_id');
    const orgSlots = slotsState.filter((s) => s.org_id === activeOrgId);
    const scoped = slotId
      ? orgSlots.filter((s) => String(s.id) === slotId)
      : groupId
        ? orgSlots.filter((s) => String(s.group_id) === groupId)
        : orgSlots;
    const days = getDailyRangeForReport(metric, preset, groupId ?? slotId ?? 'all');
    const rows = getSlotReportRows(scoped, metric, preset);
    const avgs = days.map((d) => d.avg).filter((v): v is number => v !== null);
    const mins = days.map((d) => d.min).filter((v): v is number => v !== null);
    const maxs = days.map((d) => d.max).filter((v): v is number => v !== null);
    const alerts = days.reduce((s, d) => s + (d.alerts ?? 0), 0);
    return json(200, {
      span_label: preset === 'today' ? 'امروز' : preset === '30d' ? '۳۰ روز اخیر' : '۷ روز اخیر',
      start_iso: new Date(Date.now() - (preset === 'today' ? 1 : preset === '30d' ? 30 : 7) * 86_400_000).toISOString(),
      threshold_value: metric === 'temp' ? 28 : null,
      kpis: {
        avg: avgs.length ? Number((avgs.reduce((a, b) => a + b, 0) / avgs.length).toFixed(1)) : null,
        min: mins.length ? Math.min(...mins) : null,
        max: maxs.length ? Math.max(...maxs) : null,
        alerts,
      },
      days,
      slots: rows,
    });
  }

  // Dynamic slot routes
  const latestMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/telemetry\/latest\/$/);
  if (latestMatch) {
    const slot = slotsState.find((s) => s.id === latestMatch[1]);
    const latest = slot ? getLatestForSlot(slot) : null;
    return latest ? json(200, latest) : json(404, { detail: 'no telemetry yet' });
  }

  const seriesMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/telemetry\/$/);
  if (seriesMatch) {
    const slot = slotsState.find((s) => s.id === seriesMatch[1]);
    if (!slot) return json(404, { detail: 'slot not found' });
    const rng = (parsed.searchParams.get('range') ?? '24h') as TelemetryRange;
    return json(200, getSeriesForSlot(slot, rng));
  }

  const aggrMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/telemetry\/aggregates\/$/);
  if (aggrMatch) {
    const slot = slotsState.find((s) => s.id === aggrMatch[1]);
    if (!slot) return json(404, { detail: 'slot not found' });
    const metric = parsed.searchParams.get('metric') ?? 'temp';
    return json(200, getMockAggregatesForSlot(slot, metric));
  }

  const exportMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/telemetry\/export\/$/);
  if (exportMatch) {
    const slot = slotsState.find((s) => s.id === exportMatch[1]);
    if (!slot) return json(404, { detail: 'slot not found' });
    const fmt = (parsed.searchParams.get('export_format') ?? parsed.searchParams.get('format') ?? 'csv').toLowerCase();
    const rng = (parsed.searchParams.get('range') ?? '24h') as TelemetryRange;
    const pts = getSeriesForSlot(slot, rng);
    const lines = [
      'slot_id,slot_name,unit_id,jalali_datetime_tehran,tehran_iso,utc_iso,temp_c,humidity_pct,pressure_hpa,sensor_errors,clock_drift',
      ...pts.map((p) =>
        [
          slot.id,
          `"${slot.name}"`,
          slot.active_unit_id ?? '',
          `"${p.jalali_ts}"`,
          p.server_received_ts,
          p.server_received_ts,
          p.metrics.temp ?? '',
          p.metrics.humidity ?? '',
          p.metrics.pressure ?? '',
          `"${p.sensor_errors.join(',')}"`,
          p.clock_drift ? 'yes' : 'no',
        ].join(','),
      ),
    ];
    if (fmt === 'xlsx') {
      return new Response('\uFEFF' + lines.join('\n'), {
        status: 200,
        headers: {
          'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          'Content-Disposition': `attachment; filename="parsense-${slot.code}.xlsx"`,
        },
      });
    }
    return new Response('\uFEFF' + lines.join('\n'), {
      status: 200,
      headers: {
        'Content-Type': 'text/csv; charset=utf-8',
        'Content-Disposition': `attachment; filename="parsense-${slot.code}-${rng}.csv"`,
      },
    });
  }

  const thrMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/thresholds\/$/);
  if (thrMatch) {
    return json(200, thresholdsState.filter((t) => t.slot_id === thrMatch[1]));
  }

  const thrPatchMatch = path.match(/^\/api\/v1\/thresholds\/([^/]+)\/$/);
  if (thrPatchMatch && method === 'PATCH') {
    const idx = thresholdsState.findIndex((t) => t.id === thrPatchMatch[1]);
    if (idx < 0) return json(404, { detail: 'threshold not found' });
    thresholdsState[idx] = { ...thresholdsState[idx], ...(body as Record<string, unknown>) };
    return json(200, thresholdsState[idx]);
  }

  const rocMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/roc-config\/$/);
  if (rocMatch) {
    const slot = MOCK_SLOTS.find((s) => s.id === rocMatch[1]);
    if (!slot) return json(404, { detail: 'slot not found' });
    if (method === 'PUT') {
      const merged = { ...(rocState.get(slot.id) ?? slot.roc_config ?? {}), ...body };
      rocState.set(slot.id, merged);
      return json(200, { slot_id: slot.id, roc_config: merged, config_version: 4, published: true });
    }
    return json(200, {
      slot_id: slot.id,
      roc_config: rocState.get(slot.id) ?? slot.roc_config ?? {},
      config_version: 3,
      published: true,
    });
  }

  const hwMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/hardware-history\/$/);
  if (hwMatch) {
    return json(200, historyState.filter((h) => h.slot_id === hwMatch[1]));
  }

  const replaceMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/replace-unit\/$/);
  if (replaceMatch && method === 'POST') {
    const idx = slotsState.findIndex((s) => s.id === replaceMatch[1]);
    if (idx < 0) return json(404, { detail: 'slot not found' });
    const slot = slotsState[idx];
    const oldUnit = slot.active_unit_id;
    const newUnit = String(body.new_unit_id ?? `SP-${Math.floor(260300 + Math.random() * 500)}`);
    const reason = body.replace_reason ? String(body.replace_reason) : 'تعویض سخت‌افزار';
    historyState = historyState.map((h) =>
      h.slot_id === slot.id && h.removed_at === null
        ? { ...h, removed_at: new Date().toISOString(), replace_reason: reason }
        : h,
    );
    historyState = [
      {
        id: `hw-${Date.now()}`,
        slot_id: slot.id,
        unit_id: newUnit,
        hardware_id: newUnit,
        installed_at: new Date().toISOString(),
        installed_jalali: 'متصل از ۱۴۰۵/۰۹/۰۶ تاکنون',
        removed_at: null,
        removed_jalali: null,
        replace_reason: null,
      },
      ...historyState,
    ];
    slotsState[idx] = {
      ...slot,
      active_unit_id: newUnit,
      hardware_id: newUnit,
      code: newUnit,
      provisioning_status: 'INSTALLED_ACTIVE',
    };
    return json(200, {
      slot_id: slot.id,
      old_unit_id: oldUnit,
      new_unit_id: newUnit,
      provisioning_status: 'INSTALLED_ACTIVE',
      published: true,
    });
  }

  const suspendMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/(suspend|resume)\/$/);
  if (suspendMatch && method === 'POST') {
    const idx = slotsState.findIndex((s) => s.id === suspendMatch[1]);
    if (idx < 0) return json(404, { detail: 'slot not found' });
    const nextStatus = suspendMatch[2] === 'suspend' ? ('SUSPENDED' as const) : ('INSTALLED_ACTIVE' as const);
    slotsState[idx] = { ...slotsState[idx], provisioning_status: nextStatus };
    return json(200, slotsState[idx]);
  }

  const photosMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/photos\/$/);
  if (photosMatch) {
    return json(200, MOCK_SLOT_PHOTOS.filter((p) => p.slot_id === photosMatch[1]));
  }

  const cmdMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/(commands|diagnostics|reboot)\/$/);
  if (cmdMatch) {
    const slot = MOCK_SLOTS.find((s) => s.id === cmdMatch[1]);
    if (!slot) return json(404, { detail: 'slot not found' });
    const kind = cmdMatch[2];
    if (method === 'GET' && kind === 'commands') {
      return json(200, commandsState.filter((c) => c.slot_id === slot.id));
    }
    if (method === 'POST') {
      if (slot.provisioning_status === 'OFFLINE_LOS' || slot.provisioning_status === 'PENDING_INSTALL') {
        return json(409, { detail: 'دستگاه آفلاین است و فرمان کنترلی تحویل داده نمی‌شود' });
      }
      const action = kind === 'diagnostics' ? 'DIAG' : kind === 'reboot' ? 'REBOOT' : String(body.action ?? 'DIAG');
      const cmd = {
        command_id: `cmd-${Date.now()}`,
        slot_id: slot.id,
        unit_id: slot.active_unit_id ?? 'unit-unknown',
        action,
        params: (body.params as Record<string, unknown>) ?? {},
        status: 'DELIVERED',
        result: action === 'DIAG' ? { rssi: -66, csq: 24, fw: '1.8.4' } : null,
        error_detail: null,
        created_at: new Date().toISOString(),
        ack_at: new Date().toISOString(),
        completed_at: null,
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      };
      commandsState = [cmd, ...commandsState];
      return json(202, cmd);
    }
  }

  const slotMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/$/);
  if (slotMatch) {
    const idx = slotsState.findIndex((s) => s.id === slotMatch[1]);
    if (idx < 0) return json(404, { detail: 'slot not found' });
    if (method === 'PATCH') {
      const grp = groupsState.find((g) => g.id === body.group_id);
      slotsState[idx] = {
        ...slotsState[idx],
        name: body.name ? String(body.name) : slotsState[idx].name,
        code: body.code ? String(body.code) : slotsState[idx].code,
        group_id: body.group_id !== undefined ? (body.group_id ? String(body.group_id) : null) : slotsState[idx].group_id,
        group_name: body.group_id !== undefined ? (grp ? grp.name : null) : slotsState[idx].group_name,
        location_note: body.location_note !== undefined ? (body.location_note ? String(body.location_note) : null) : slotsState[idx].location_note,
        report_interval_sec: body.report_interval_sec != null ? Number(body.report_interval_sec) : slotsState[idx].report_interval_sec,
      };
      return json(200, slotsState[idx]);
    }
    if (method === 'DELETE') {
      slotsState = slotsState.filter((s) => s.id !== slotMatch[1]);
      return new Response(null, { status: 204 });
    }
    return json(200, slotsState[idx]);
  }

  const applyProfMatch = path.match(/^\/api\/v1\/slots\/([^/]+)\/threshold-profile\/$/);
  if (applyProfMatch && method === 'PUT') {
    const prof = profilesState.find((p) => p.id === body.profile_id);
    if (!prof) return json(404, { detail: 'profile not found' });
    const rule = prof.rules.temp;
    if (rule) {
      const idx = thresholdsState.findIndex((t) => t.slot_id === applyProfMatch[1] && t.metric_code === 'temp');
      const next = {
        id: idx >= 0 ? thresholdsState[idx].id : `thr-${Date.now()}`,
        slot_id: applyProfMatch[1],
        profile_id: prof.id,
        metric_code: 'temp',
        min_value: rule.min ?? null,
        max_value: rule.max ?? null,
        hysteresis: rule.hysteresis ?? 0.5,
        breach_duration_sec: 120,
        severity: 'CRITICAL',
        is_enabled: true,
      };
      if (idx >= 0) thresholdsState[idx] = next;
      else thresholdsState = [...thresholdsState, next];
    }
    return json(200, { slot_id: applyProfMatch[1], profile_id: prof.id });
  }

  const muteDelMatch = path.match(/^\/api\/v1\/mutes\/([^/]+)\/$/);
  if (muteDelMatch && method === 'DELETE') {
    mutesState = mutesState.filter((m) => m.id !== muteDelMatch[1]);
    return new Response(null, { status: 204 });
  }

  const subDelMatch = path.match(/^\/api\/v1\/alert-subscriptions\/([^/]+)\/$/);
  if (subDelMatch && method === 'DELETE') {
    subsState = subsState.filter((s) => s.id !== subDelMatch[1]);
    return new Response(null, { status: 204 });
  }

  const ackMatch = path.match(/^\/api\/v1\/alerts\/([^/]+)\/acknowledge\/$/);
  if (ackMatch && method === 'POST') {
    const idx = alertsState.findIndex((a) => a.alert_id === ackMatch[1]);
    if (idx < 0) return json(404, { detail: 'alert not found' });
    alertsState = alertsState.map((a, i) =>
      i === idx
        ? {
            ...a,
            status: 'ACKNOWLEDGED',
            acknowledged_at: new Date().toISOString(),
            acknowledged_by: 'مهندس رضا کاظمی',
            ack_note: body.note ? String(body.note) : a.ack_note ?? null,
          }
        : a,
    );
    return json(200, alertsState[idx]);
  }

  const resolveMatch = path.match(/^\/api\/v1\/alerts\/([^/]+)\/resolve\/$/);
  if (resolveMatch && method === 'POST') {
    const idx = alertsState.findIndex((a) => a.alert_id === resolveMatch[1]);
    if (idx < 0) return json(404, { detail: 'alert not found' });
    alertsState = alertsState.map((a, i) =>
      i === idx
        ? {
            ...a,
            status: 'RESOLVED',
            resolved_at: new Date().toISOString(),
            resolved_reason: body.reason ? String(body.reason) : 'بستن دستی رخداد توسط اپراتور',
          }
        : a,
    );
    return json(200, alertsState[idx]);
  }

  const memberMatch = path.match(/^\/api\/v1\/org\/members\/(\d+)\/$/);
  if (memberMatch && method === 'PATCH') {
    const memberId = Number(memberMatch[1]);
    const list = membersState[activeOrgId] ?? [];
    const idx = list.findIndex((m) => m.member_id === memberId);
    if (idx < 0) return json(404, { detail: 'member not found' });
    const role = (['owner', 'operator', 'viewer'].includes(String(body.role)) ? String(body.role) : list[idx].role) as OrgRoleValue;
    list[idx] = {
      ...list[idx],
      role,
      scope_labels: computeScopeLabels(memberScopesState[memberId] ?? []),
    };
    memberScopesState[memberId] = (memberScopesState[memberId] ?? []).map((s) => ({ ...s, role }));
    return json(200, list[idx]);
  }

  const memberDeactMatch = path.match(/^\/api\/v1\/org\/members\/(\d+)\/deactivate\/$/);
  if (memberDeactMatch && method === 'POST') {
    const memberId = Number(memberDeactMatch[1]);
    const list = membersState[activeOrgId] ?? [];
    const idx = list.findIndex((m) => m.member_id === memberId);
    if (idx < 0) return json(404, { detail: 'member not found' });
    list[idx] = { ...list[idx], is_active: false };
    return json(200, { member_id: memberId, is_active: false });
  }

  const memberScopesMatch = path.match(/^\/api\/v1\/org\/members\/(\d+)\/scopes\/$/);
  if (memberScopesMatch) {
    const memberId = Number(memberScopesMatch[1]);
    const list = membersState[activeOrgId] ?? [];
    const member = list.find((m) => m.member_id === memberId);
    if (!member) return json(404, { detail: 'member not found' });
    if (method === 'PUT') {
      const incoming = Array.isArray(body.scopes) ? (body.scopes as Array<{ group_id?: string | null; slot_id?: string | null; role?: string }>) : [];
      const nextScopes: RoleScopeItem[] = incoming.map((entry, idx) => ({
        id: `sc-${memberId}-${Date.now()}-${idx}`,
        role: (['owner', 'operator', 'viewer'].includes(String(entry.role)) ? String(entry.role) : member.role) as OrgRoleValue,
        group_id: entry.group_id ? String(entry.group_id) : null,
        slot_id: entry.slot_id ? String(entry.slot_id) : null,
        assigned_at: new Date().toISOString(),
      }));
      memberScopesState[memberId] = nextScopes;
      member.scope_labels = computeScopeLabels(nextScopes);
      return json(200, { member_id: memberId, user_id: member.user_id, scopes: nextScopes });
    }
    return json(200, {
      member_id: memberId,
      user_id: member.user_id,
      scopes: memberScopesState[memberId] ?? [],
    });
  }

  const reqCancelMatch = path.match(/^\/api\/v1\/provisioning\/requests\/([^/]+)\/cancel\/$/);
  if (reqCancelMatch && method === 'POST') {
    const idx = installRequestsState.findIndex(
      (r) => r.id === reqCancelMatch[1] && r.org_id === activeOrgId,
    );
    if (idx < 0) return json(404, { detail: 'installation request not found' });
    installRequestsState[idx] = {
      ...installRequestsState[idx],
      status: 'CANCELLED',
      session_active: false,
    };
    const prevAudit = auditLogsState[activeOrgId] ?? [];
    auditLogsState[activeOrgId] = [
      {
        id: `aud-${Date.now()}`,
        timestamp: new Date().toISOString(),
        jalali_timestamp: 'امروز هم‌اکنون',
        actor_id: 7,
        actor_username: 'r.kazemi',
        actor_display_name: 'مهندس رضا کاظمی',
        actor_category: 'member',
        action: 'INSTALL_REQUEST_CANCELLED',
        action_title_fa: `لغو درخواست نصب ${installRequestsState[idx].code ?? installRequestsState[idx].id}`,
        summary_fa: `مهندس رضا کاظمی · ${installRequestsState[idx].title ?? ''}`,
        ip_address: '5.120.44.10',
        group_id: null,
        slot_id: null,
        slot_name: null,
        details: { request_id: installRequestsState[idx].id, code: installRequestsState[idx].code },
      },
      ...prevAudit,
    ];
    return json(200, installRequestsState[idx]);
  }

  const reqReviewMatch = path.match(/^\/api\/v1\/provisioning\/requests\/([^/]+)\/review\/$/);
  if (reqReviewMatch && method === 'POST') {
    const idx = installRequestsState.findIndex((r) => r.id === reqReviewMatch[1]);
    if (idx < 0) return json(404, { detail: 'request not found' });
    const isApprove = body.decision === 'approve';
    installRequestsState[idx] = {
      ...installRequestsState[idx],
      status: isApprove ? 'APPROVED' : 'REJECTED',
      rejection_reason: !isApprove ? String(body.reason ?? 'رد توسط پشتیبانی') : null,
      reviewed_at: new Date().toISOString(),
      installer_name: isApprove ? 'امیر حسینی' : null,
    };
    if (isApprove) {
      const orgName = platformOrgsState.find((o) => o.org_id === installRequestsState[idx].org_id)?.name ?? 'سازمان';
      jobsState = [
        {
          id: nextJobNum++,
          org_id: installRequestsState[idx].org_id,
          org_name: orgName,
          request_id: installRequestsState[idx].id,
          request_code: installRequestsState[idx].code,
          assigned_installer_id: 41,
          installer_name: 'امیر حسینی',
          status: 'ASSIGNED',
          slots_bound_count: 0,
          target_slot_count: installRequestsState[idx].requested_slot_count,
          notes: body.notes ? String(body.notes) : installRequestsState[idx].notes,
          created_at: new Date().toISOString(),
          created_jalali: 'امروز',
          completed_at: null,
        },
        ...jobsState,
      ];
    }
    return json(200, installRequestsState[idx]);
  }

  const jobActionMatch = path.match(/^\/api\/v1\/provisioning\/jobs\/([^/]+)\/(session|bind|submit)\/$/);
  if (jobActionMatch && method === 'POST') {
    const idx = jobsState.findIndex((j) => String(j.id) === jobActionMatch[1]);
    if (idx < 0) return json(404, { detail: 'job not found' });
    const act = jobActionMatch[2];
    if (act === 'session') {
      jobsState[idx] = { ...jobsState[idx], status: 'IN_PROGRESS' };
      return json(200, {
        access_token: 'mock-installer-session',
        org_id: jobsState[idx].org_id,
        job_id: jobsState[idx].id,
        expires_in_sec: 900,
      });
    }
    if (act === 'bind') {
      const uId = String(body.unit_id ?? '');
      jobsState[idx] = { ...jobsState[idx], status: 'IN_PROGRESS', slots_bound_count: jobsState[idx].slots_bound_count + 1 };
      unitsState = unitsState.map((u) =>
        u.unit_id === uId
          ? {
              ...u,
              state: 'BOUND',
              slot_name: body.slot_name ? String(body.slot_name) : u.slot_name ?? 'جایگاه جدید',
              org_name: jobsState[idx].org_name ?? u.org_name,
              is_online: true,
              last_seen_label: 'هم‌اکنون',
            }
          : u,
      );
      return json(200, {
        slot_id: 501,
        unit_id: uId,
        provisioning_status: 'INSTALLED_ACTIVE',
        desired_config_published: true,
      });
    }
    jobsState[idx] = { ...jobsState[idx], status: 'COMPLETED', completed_at: new Date().toISOString() };
    installRequestsState = installRequestsState.map((r) =>
      r.id === jobsState[idx].request_id ? { ...r, status: 'COMPLETED', session_active: false } : r,
    );
    return json(200, jobsState[idx]);
  }

  const pfOrgMatch = path.match(/^\/api\/v1\/platform\/orgs\/([^/]+)\/$/);
  if (pfOrgMatch && method === 'PATCH') {
    const idx = platformOrgsState.findIndex((o) => o.org_id === pfOrgMatch[1]);
    if (idx < 0) return json(404, { detail: 'organization not found' });
    platformOrgsState[idx] = {
      ...platformOrgsState[idx],
      is_active: body.is_active !== undefined ? Boolean(body.is_active) : platformOrgsState[idx].is_active,
      name: body.name ? String(body.name) : platformOrgsState[idx].name,
    };
    return json(200, platformOrgsState[idx]);
  }

  const unitActionMatch = path.match(/^\/api\/v1\/platform\/devices\/units\/([^/]+)\/(credential|claim-code|retire|command)\/$/);
  if (unitActionMatch && method === 'POST') {
    const idx = unitsState.findIndex((u) => u.unit_id === unitActionMatch[1]);
    if (idx < 0) return json(404, { detail: 'unit not found' });
    const kind = unitActionMatch[2];
    if (kind === 'credential') {
      return json(200, {
        unit_id: unitsState[idx].unit_id,
        mqtt_username: `ps_${unitsState[idx].unit_id.toLowerCase().replace(/[^a-z0-9]/g, '')}`,
        mqtt_password: `Rot@${Math.random().toString(36).slice(2, 10)}!`,
      });
    }
    if (kind === 'claim-code') {
      return json(200, {
        unit_id: unitsState[idx].unit_id,
        claim_code: `CLM-${Math.floor(1000 + Math.random() * 8999)}`,
      });
    }
    if (kind === 'retire') {
      const reasonText = String(body.reason ?? 'بازنشستگی دستی');
      unitsState[idx] = {
        ...unitsState[idx],
        state: 'RETIRED',
        credential_active: false,
        is_online: false,
        retired_at: new Date().toISOString(),
        timeline: [
          ...(unitsState[idx].timeline ?? []),
          {
            id: `tl-${Date.now()}`,
            state: 'RETIRED',
            title: `واحد ${unitsState[idx].unit_id} بازنشسته شد`,
            subtitle: 'لغو اعتبارنامه MQTT',
            detail_note: reasonText,
            jalali_time: 'هم‌اکنون',
          },
        ],
      };
      return json(200, { unit_id: unitsState[idx].unit_id, state: 'RETIRED', retired_at: unitsState[idx].retired_at });
    }
    const act = String(body.action ?? 'DIAG');
    if (act === 'REFRESH_CFG') {
      unitsState[idx] = {
        ...unitsState[idx],
        applied_config_version: unitsState[idx].desired_config_version,
      };
    } else if (act === 'DIAG' && unitsState[idx].diag) {
      unitsState[idx] = {
        ...unitsState[idx],
        diag: { ...unitsState[idx].diag!, diag_time_label: 'هم‌اکنون' },
      };
    }
    return json(202, { unit_id: unitsState[idx].unit_id, action: act, status: 'DELIVERED' });
  }

  return json(404, { detail: 'mock: not implemented' });
};

console.info('[parsense] mock API enabled (vite --mode mock)');
