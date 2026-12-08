import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, tokens } from '../lib/api';
import { useAuth } from './AuthContext';
import type { SupportSessionInfo, SupportSessionMode } from './types';

const STORAGE_KEY = 'parsense-support-session';

interface OpenSessionInput {
  orgId: string;
  orgName: string;
  incidentId: string;
  reason?: string;
  mode?: SupportSessionMode;
}

interface BackendSupportSessionResponse {
  access_token: string;
  org_id: string;
  incident_id: string;
  expires_in_sec: number;
}

interface SupportSessionValue {
  session: SupportSessionInfo | null;
  startSession(input: OpenSessionInput): Promise<SupportSessionInfo>;
  setMode(mode: SupportSessionMode): void;
  endSession(): void;
}

const SupportSessionContext = createContext<SupportSessionValue | null>(null);

function readStoredSession(): SupportSessionInfo | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as SupportSessionInfo;
    if (!parsed?.endsAt || new Date(parsed.endsAt).getTime() <= Date.now()) {
      sessionStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function SupportSessionProvider({ children }: { children: ReactNode }) {
  const { user, status } = useAuth();
  const [session, setSession] = useState<SupportSessionInfo | null>(() => {
    const stored = readStoredSession();
    if (stored?.accessToken) {
      tokens.setScopedAccess(stored.accessToken);
    }
    return stored;
  });

  // Clear scoped support session whenever auth logs out or switches away from platform staff.
  useEffect(() => {
    if (status === 'loading') return;
    if (!user?.is_platform_staff) {
      tokens.setScopedAccess(null);
      try {
        sessionStorage.removeItem(STORAGE_KEY);
      } catch {
        /* ignore */
      }
      setSession(null);
      return;
    }
    const stored = readStoredSession();
    setSession(stored);
    tokens.setScopedAccess(stored?.accessToken ?? null);
  }, [user?.id, user?.is_platform_staff, status]);

  useEffect(() => tokens.onClear(() => setSession(null)), []);

  useEffect(
    () =>
      tokens.onScopedExpire(() => {
        try {
          sessionStorage.removeItem(STORAGE_KEY);
        } catch {
          /* ignore */
        }
        setSession(null);
      }),
    [],
  );

  const persist = useCallback((next: SupportSessionInfo | null) => {
    setSession(next);
    tokens.setScopedAccess(next?.accessToken ?? null);
    try {
      if (next) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      else sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      /* ignore */
    }
  }, []);

  const startSession = useCallback(
    async (input: OpenSessionInput): Promise<SupportSessionInfo> => {
      const res = await api<BackendSupportSessionResponse>('/platform/support/session/', {
        method: 'POST',
        body: {
          org_id: input.orgId,
          incident_id: input.incidentId,
          reason: input.reason ?? '',
        },
      });
      const now = Date.now();
      const next: SupportSessionInfo = {
        accessToken: res.access_token,
        orgId: res.org_id,
        orgName: input.orgName,
        incidentId: res.incident_id,
        reason: input.reason ?? '',
        startedAt: new Date(now).toISOString(),
        endsAt: new Date(now + (res.expires_in_sec || 900) * 1000).toISOString(),
        mode: input.mode ?? 'read_only',
        pendingOwnerApproval: false,
      };
      persist(next);
      return next;
    },
    [persist],
  );

  const setMode = useCallback(
    (mode: SupportSessionMode) => {
      setSession((prev) => {
        if (!prev) return prev;
        const next: SupportSessionInfo = {
          ...prev,
          mode,
          pendingOwnerApproval: mode === 'owner_approved' ? false : prev.pendingOwnerApproval,
        };
        try {
          sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
        } catch {
          /* ignore */
        }
        return next;
      });
    },
    [],
  );

  const endSession = useCallback(() => persist(null), [persist]);

  const value = useMemo<SupportSessionValue>(
    () => ({ session, startSession, setMode, endSession }),
    [session, startSession, setMode, endSession],
  );

  return <SupportSessionContext value={value}>{children}</SupportSessionContext>;
}

export function useSupportSession(): SupportSessionValue {
  const ctx = use(SupportSessionContext);
  if (!ctx) throw new Error('useSupportSession must be used inside <SupportSessionProvider>');
  return ctx;
}
