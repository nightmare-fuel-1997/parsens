import { createContext, use, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useAuth } from '../auth/AuthContext';
import { useSupportSession } from '../auth/SupportSessionContext';
import type { ShellCounts } from '../auth/types';
import { api } from './api';
import { ParsenseSocket, type WsState } from './ws';

type AlertListener = (payload: unknown) => void;

interface LiveValue {
  wsStatus: WsState;
  reconnectInSec: number;
  lastUpdatedAt: number | null;
  counts: ShellCounts;
  refreshCounts(): Promise<void>;
  reconnectNow(): void;
  simulateDisconnect(): void;
  subscribeAlerts(listener: AlertListener): () => void;
}

const DEFAULT_COUNTS: ShellCounts = {
  slots: 0,
  activeAlerts: 0,
  pendingInstalls: 0,
  openSupportSessions: 0,
};

const LiveContext = createContext<LiveValue | null>(null);

export function LiveProvider({ children }: { children: ReactNode }) {
  const { user, status } = useAuth();
  const { session } = useSupportSession();
  const [wsStatus, setWsStatus] = useState<WsState>('connecting');
  const [reconnectInSec, setReconnectInSec] = useState(0);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<number | null>(() => Date.now());
  const [counts, setCounts] = useState<ShellCounts>(DEFAULT_COUNTS);
  const listenersRef = useRef(new Set<AlertListener>());
  const sockRef = useRef<ParsenseSocket | null>(null);

  const activeOrgId = session?.orgId ?? user?.org_id ?? null;
  const inTenantScope = status === 'authenticated' && Boolean(activeOrgId) && (!user?.is_platform_staff || Boolean(session));

  const refreshCounts = useCallback(async () => {
    if (status !== 'authenticated' || !user) return;
    if (user.is_platform_staff && !session) {
      const [reqRes, orgsRes] = await Promise.allSettled([
        api<unknown[]>('/provisioning/requests/?status=pending'),
        api<unknown[]>('/platform/orgs/'),
      ]);
      setCounts((prev) => ({
        ...prev,
        pendingInstalls: reqRes.status === 'fulfilled' && Array.isArray(reqRes.value) ? reqRes.value.length : prev.pendingInstalls,
        openSupportSessions:
          orgsRes.status === 'fulfilled' && Array.isArray(orgsRes.value)
            ? prev.openSupportSessions
            : prev.openSupportSessions,
      }));
      return;
    }

    if (!activeOrgId) return;
    const [slotsRes, alertsRes, reqRes] = await Promise.allSettled([
      api<unknown[]>('/slots/'),
      api<unknown[]>('/alerts/?status=active'),
      api<unknown[]>('/provisioning/requests/?status=pending'),
    ]);

    setCounts({
      slots: slotsRes.status === 'fulfilled' && Array.isArray(slotsRes.value) ? slotsRes.value.length : 0,
      activeAlerts: alertsRes.status === 'fulfilled' && Array.isArray(alertsRes.value) ? alertsRes.value.length : 0,
      pendingInstalls: reqRes.status === 'fulfilled' && Array.isArray(reqRes.value) ? reqRes.value.length : 0,
      openSupportSessions: 0,
    });
  }, [status, user, session, activeOrgId]);

  useEffect(() => {
    void refreshCounts();
  }, [refreshCounts]);

  useEffect(() => {
    if (status !== 'authenticated') {
      sockRef.current?.disconnect();
      sockRef.current = null;
      return;
    }

    // Staff console also shows real-time status indicator; alerts stream opens when in tenant scope.
    if (!inTenantScope) {
      setWsStatus('connected');
      setReconnectInSec(0);
      return;
    }

    const sock = new ParsenseSocket('/ws/alerts/', {
      onStateChange: (next, sec) => {
        setWsStatus(next);
        setReconnectInSec(sec);
        if (next === 'connected') setLastUpdatedAt(Date.now());
      },
      onMessage: (payload) => {
        setLastUpdatedAt(Date.now());
        listenersRef.current.forEach((fn) => fn(payload));
        void refreshCounts();
      },
    });
    sockRef.current = sock;
    sock.connect();
    return () => {
      sock.disconnect();
      if (sockRef.current === sock) sockRef.current = null;
    };
  }, [status, inTenantScope, activeOrgId, refreshCounts]);

  const reconnectNow = useCallback(() => {
    sockRef.current?.connect();
  }, []);

  const simulateDisconnect = useCallback(() => {
    sockRef.current?.simulateDrop(8);
  }, []);

  const subscribeAlerts = useCallback((listener: AlertListener) => {
    listenersRef.current.add(listener);
    return () => {
      listenersRef.current.delete(listener);
    };
  }, []);

  const value = useMemo<LiveValue>(
    () => ({
      wsStatus,
      reconnectInSec,
      lastUpdatedAt,
      counts,
      refreshCounts,
      reconnectNow,
      simulateDisconnect,
      subscribeAlerts,
    }),
    [wsStatus, reconnectInSec, lastUpdatedAt, counts, refreshCounts, reconnectNow, simulateDisconnect, subscribeAlerts],
  );

  return <LiveContext value={value}>{children}</LiveContext>;
}

export function useLive(): LiveValue {
  const ctx = use(LiveContext);
  if (!ctx) throw new Error('useLive must be used inside <LiveProvider>');
  return ctx;
}
