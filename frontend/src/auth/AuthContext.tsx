import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, ApiError, tokens } from '../lib/api';
import type {
  LoginResponse,
  MfaConfirmResponse,
  MfaRequired,
  MfaSetupResponse,
  OrgMembership,
  OtpRequestResponse,
  UserProfile,
} from './types';

const USER_KEY = 'parsense-user';

export type LoginResult =
  | { ok: true; needsOrgPick?: boolean; isStaff: boolean }
  | { ok: false; mfaRequired: true; enrolled: boolean };

type Status = 'loading' | 'anonymous' | 'selecting_org' | 'authenticated';

interface AuthValue {
  user: UserProfile | null;
  status: Status;
  sessionExpired: boolean;
  pendingOrgs: OrgMembership[];
  loginWithPassword(identifier: string, password: string, mfaCode?: string): Promise<LoginResult>;
  requestOtp(identifier: string, channel?: 'sms' | 'email'): Promise<OtpRequestResponse>;
  verifyOtp(identifier: string, code: string): Promise<{ needsOrgPick: boolean }>;
  confirmOrg(orgId: string): Promise<void>;
  cancelOrgSelection(): void;
  switchOrg(orgId: string): Promise<void>;
  setupMfa(identifier?: string, password?: string): Promise<MfaSetupResponse>;
  confirmMfa(identifier: string, password: string, code: string): Promise<MfaConfirmResponse>;
  confirmOwnMfa(code: string): Promise<MfaConfirmResponse>;
  disableMfa(password: string, code: string): Promise<void>;
  dismissSessionExpired(): void;
  logout(): void;
}

const AuthContext = createContext<AuthValue | null>(null);

function readStoredUser(): UserProfile | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as UserProfile) : null;
  } catch {
    return null;
  }
}

function isMfaRequired(body: unknown): body is MfaRequired {
  return !!body && typeof body === 'object' && (body as { error?: unknown }).error === 'mfa_required';
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [status, setStatus] = useState<Status>('loading');
  const [sessionExpired, setSessionExpired] = useState(false);
  const [pendingOrgs, setPendingOrgs] = useState<OrgMembership[]>([]);

  const storeCredentials = useCallback((r: LoginResponse) => {
    tokens.set({ access: r.access_token, refresh: r.refresh_token });
    setSessionExpired(false);
    try {
      localStorage.setItem(USER_KEY, JSON.stringify(r.user));
    } catch {
      /* ignore */
    }
    setUser(r.user);
  }, []);

  const acceptInteractiveLogin = useCallback(
    async (r: LoginResponse): Promise<boolean> => {
      storeCredentials(r);
      if (r.user.is_platform_staff) {
        setPendingOrgs([]);
        setStatus('authenticated');
        return false;
      }
      try {
        const orgs = await api<OrgMembership[]>('/auth/orgs/');
        if (Array.isArray(orgs) && orgs.length >= 2) {
          setPendingOrgs(orgs);
          setStatus('selecting_org');
          return true;
        }
      } catch {
        /* Fallback to authenticated when /auth/orgs/ is unavailable */
      }
      setPendingOrgs([]);
      setStatus('authenticated');
      return false;
    },
    [storeCredentials],
  );

  // Any 401 on refresh (or explicit logout) ends the session everywhere.
  useEffect(
    () =>
      tokens.onClear(() => {
        try {
          localStorage.removeItem(USER_KEY);
        } catch {
          /* ignore */
        }
        setUser(null);
        setPendingOrgs([]);
        setStatus('anonymous');
      }),
    [],
  );

  useEffect(() => tokens.onExpire(() => setSessionExpired(true)), []);

  // Restore the session after a reload. Refresh re-derives roles on the server (C-14).
  useEffect(() => {
    let alive = true;
    const stored = readStoredUser();
    if (!stored || !tokens.refresh) {
      setStatus('anonymous');
      return;
    }
    void tokens.ensureAccess().then((tok) => {
      if (!alive) return;
      if (tok) {
        setUser(stored);
        setPendingOrgs([]);
        setStatus('authenticated');
      } else {
        setStatus('anonymous');
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  const loginWithPassword = useCallback(
    async (identifier: string, password: string, mfaCode?: string): Promise<LoginResult> => {
      try {
        const r = await api<LoginResponse>('/auth/login/', {
          method: 'POST',
          auth: false,
          body: { identifier, password, ...(mfaCode ? { mfa_code: mfaCode } : {}) },
        });
        const needsOrgPick = await acceptInteractiveLogin(r);
        return { ok: true, needsOrgPick, isStaff: r.user.is_platform_staff };
      } catch (e) {
        if (e instanceof ApiError && e.status === 403 && isMfaRequired(e.body)) {
          return { ok: false, mfaRequired: true, enrolled: e.body.enrolled };
        }
        throw e;
      }
    },
    [acceptInteractiveLogin],
  );

  const requestOtp = useCallback(
    (identifier: string, channel?: 'sms' | 'email') =>
      api<OtpRequestResponse>('/auth/otp/request/', {
        method: 'POST',
        auth: false,
        body: { identifier, ...(channel ? { channel } : {}) },
      }),
    [],
  );

  const verifyOtp = useCallback(
    async (identifier: string, code: string) => {
      const r = await api<LoginResponse>('/auth/otp/verify/', {
        method: 'POST',
        auth: false,
        body: { identifier, code },
      });
      const needsOrgPick = await acceptInteractiveLogin(r);
      return { needsOrgPick };
    },
    [acceptInteractiveLogin],
  );

  const confirmOrg = useCallback(
    async (orgId: string) => {
      if (orgId && orgId !== user?.org_id) {
        const r = await api<LoginResponse>('/auth/switch-org/', {
          method: 'POST',
          body: { org_id: orgId },
        });
        storeCredentials(r);
      }
      setPendingOrgs([]);
      setStatus('authenticated');
    },
    [user?.org_id, storeCredentials],
  );

  const cancelOrgSelection = useCallback(() => {
    tokens.clear();
  }, []);

  const switchOrg = useCallback(
    async (orgId: string) => {
      const r = await api<LoginResponse>('/auth/switch-org/', { method: 'POST', body: { org_id: orgId } });
      storeCredentials(r);
      setStatus('authenticated');
    },
    [storeCredentials],
  );

  const setupMfa = useCallback((identifier?: string, password?: string) => {
    if (identifier && password !== undefined) {
      return api<MfaSetupResponse>('/auth/mfa/setup/', {
        method: 'POST',
        auth: false,
        body: { identifier, password },
      });
    }
    return api<MfaSetupResponse>('/auth/mfa/setup/', {
      method: 'POST',
      body: {},
    });
  }, []);

  const confirmMfa = useCallback(
    (identifier: string, password: string, code: string) =>
      api<MfaConfirmResponse>('/auth/mfa/confirm/', {
        method: 'POST',
        auth: false,
        body: { identifier, password, code },
      }),
    [],
  );

  const confirmOwnMfa = useCallback(async (code: string): Promise<MfaConfirmResponse> => {
    const res = await api<MfaConfirmResponse>('/auth/mfa/confirm/', {
      method: 'POST',
      body: { code },
    });
    setUser((prev) => {
      if (!prev) return prev;
      const next = { ...prev, mfa_enabled: true };
      try {
        localStorage.setItem(USER_KEY, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
    return res;
  }, []);

  const disableMfa = useCallback(async (password: string, code: string): Promise<void> => {
    await api('/auth/mfa/disable/', {
      method: 'POST',
      body: { password, code },
    });
    setUser((prev) => {
      if (!prev) return prev;
      const next = { ...prev, mfa_enabled: false };
      try {
        localStorage.setItem(USER_KEY, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  const dismissSessionExpired = useCallback(() => setSessionExpired(false), []);
  const logout = useCallback(() => tokens.clear(), []);

  const value = useMemo<AuthValue>(
    () => ({
      user,
      status,
      sessionExpired,
      pendingOrgs,
      loginWithPassword,
      requestOtp,
      verifyOtp,
      confirmOrg,
      cancelOrgSelection,
      switchOrg,
      setupMfa,
      confirmMfa,
      confirmOwnMfa,
      disableMfa,
      dismissSessionExpired,
      logout,
    }),
    [
      user,
      status,
      sessionExpired,
      pendingOrgs,
      loginWithPassword,
      requestOtp,
      verifyOtp,
      confirmOrg,
      cancelOrgSelection,
      switchOrg,
      setupMfa,
      confirmMfa,
      confirmOwnMfa,
      disableMfa,
      dismissSessionExpired,
      logout,
    ],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthValue {
  const ctx = use(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
