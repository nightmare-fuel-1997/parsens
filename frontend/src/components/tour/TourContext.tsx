import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { useLocation } from 'react-router';
import { useAuth } from '../../auth/AuthContext';
import {
  filterAvailableSteps,
  readTourPreference,
  resolveTourForPath,
  writeTourPreference,
  type TourDefinition,
  type TourStep,
} from './tourSteps';

const SEEN_STORAGE_KEY = 'parsense.tour.seen.v1';

interface TourContextValue {
  isOpen: boolean;
  isPromptOpen: boolean;
  activeTour: TourDefinition | null;
  resolvedSteps: TourStep[];
  stepIndex: number;
  hasTour: boolean;
  startTour: (force?: boolean) => void;
  acceptTourPrompt: () => void;
  declineTourPrompt: () => void;
  nextStep: () => void;
  prevStep: () => void;
  goToStep: (idx: number) => void;
  closeTour: (markAsSeen?: boolean) => void;
  resetAllTours: () => void;
}

const TourContext = createContext<TourContextValue | null>(null);

function readSeenTours(): Set<string> {
  try {
    const raw = window.localStorage.getItem(SEEN_STORAGE_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed.map(String)) : new Set();
  } catch {
    return new Set();
  }
}

function writeSeenTours(seen: Set<string>) {
  try {
    window.localStorage.setItem(SEEN_STORAGE_KEY, JSON.stringify([...seen]));
  } catch {
    // Ignore storage errors in restricted browsing modes.
  }
}

function isSelectorVisible(selector: string): boolean {
  if (typeof document === 'undefined') return false;
  const el = document.querySelector(selector);
  if (!el) return false;
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
}

export function TourProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const { pathname } = useLocation();

  const currentTour = useMemo(() => resolveTourForPath(pathname), [pathname]);

  const [isOpen, setIsOpen] = useState(false);
  const [isPromptOpen, setIsPromptOpen] = useState(false);
  const [activeTour, setActiveTour] = useState<TourDefinition | null>(null);
  const [resolvedSteps, setResolvedSteps] = useState<TourStep[]>([]);
  const [stepIndex, setStepIndex] = useState(0);

  const computeSteps = useCallback((tour: TourDefinition): TourStep[] => {
    return filterAvailableSteps(tour.steps, isSelectorVisible);
  }, []);

  const markSeen = useCallback((tourId: string) => {
    const seen = readSeenTours();
    if (!seen.has(tourId)) {
      seen.add(tourId);
      writeSeenTours(seen);
    }
  }, []);

  const closeTour = useCallback(
    (markAsSeen = true) => {
      if (markAsSeen && activeTour) {
        markSeen(activeTour.id);
      }
      setIsOpen(false);
    },
    [activeTour, markSeen],
  );

  const startTour = useCallback(
    (_force = true) => {
      if (!currentTour) return;
      const steps = computeSteps(currentTour);
      if (steps.length === 0) return;
      setIsPromptOpen(false);
      setActiveTour(currentTour);
      setResolvedSteps(steps);
      setStepIndex(0);
      setIsOpen(true);
    },
    [computeSteps, currentTour],
  );

  const acceptTourPrompt = useCallback(() => {
    writeTourPreference('enabled');
    setIsPromptOpen(false);
    startTour(true);
  }, [startTour]);

  const declineTourPrompt = useCallback(() => {
    writeTourPreference('declined');
    if (currentTour) {
      markSeen(currentTour.id);
    }
    setIsPromptOpen(false);
    setIsOpen(false);
  }, [currentTour, markSeen]);

  // Close when navigating away, and either ask first-time users if they want a guide
  // or auto-start unseen page tours if they previously opted in.
  useEffect(() => {
    setIsOpen(false);
    setIsPromptOpen(false);
    setActiveTour(null);
    setResolvedSteps([]);
    setStepIndex(0);

    if (status !== 'authenticated' || !currentTour) return;
    const pref = readTourPreference();
    if (pref === 'declined') return;

    const seen = readSeenTours();
    if (pref === 'enabled' && seen.has(currentTour.id)) return;

    let cancelled = false;
    let attempts = 0;
    let timerId = 0;

    const tryAutoStart = () => {
      if (cancelled) return;
      const hasLoadingSkeleton = Boolean(document.querySelector('.ps-skel, .db-skel'));
      if (hasLoadingSkeleton && attempts < 4) {
        attempts += 1;
        timerId = window.setTimeout(tryAutoStart, 250);
        return;
      }
      const latestPref = readTourPreference();
      if (latestPref === 'declined') return;
      if (latestPref === 'ask') {
        setActiveTour(currentTour);
        setIsPromptOpen(true);
        return;
      }
      const steps = computeSteps(currentTour);
      if (steps.length === 0) return;
      setActiveTour(currentTour);
      setResolvedSteps(steps);
      setStepIndex(0);
      setIsOpen(true);
    };

    timerId = window.setTimeout(tryAutoStart, 550);
    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [pathname, status, currentTour, computeSteps]);

  // Keep resolved steps synchronized with DOM changes while open (preserving active step ID).
  useEffect(() => {
    if (!isOpen || !activeTour) return;
    let rafId = 0;
    const syncSteps = () => {
      rafId = 0;
      const next = computeSteps(activeTour);
      setResolvedSteps((prev) => {
        const same =
          prev.length === next.length && prev.every((item, idx) => item.id === next[idx]?.id);
        if (same) return prev;
        const curId = prev[stepIndex]?.id;
        if (curId) {
          const nextIdx = next.findIndex((s) => s.id === curId);
          if (nextIdx >= 0 && nextIdx !== stepIndex) {
            setStepIndex(nextIdx);
          }
        }
        return next;
      });
    };

    const observer = new MutationObserver(() => {
      if (!rafId) rafId = window.requestAnimationFrame(syncSteps);
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [isOpen, activeTour, computeSteps, stepIndex]);

  const nextStep = useCallback(() => {
    if (!activeTour) return;
    const freshSteps = computeSteps(activeTour);
    const activeSteps = freshSteps.length > 0 ? freshSteps : resolvedSteps;
    if (stepIndex + 1 >= activeSteps.length) {
      markSeen(activeTour.id);
      setIsOpen(false);
      return;
    }
    setResolvedSteps(activeSteps);
    setStepIndex((i) => Math.min(activeSteps.length - 1, i + 1));
  }, [activeTour, computeSteps, markSeen, resolvedSteps, stepIndex]);

  const prevStep = useCallback(() => {
    setStepIndex((i) => Math.max(0, i - 1));
  }, []);

  const goToStep = useCallback(
    (idx: number) => {
      setStepIndex(Math.max(0, Math.min(resolvedSteps.length - 1, idx)));
    },
    [resolvedSteps.length],
  );

  const resetAllTours = useCallback(() => {
    try {
      window.localStorage.removeItem(SEEN_STORAGE_KEY);
    } catch {
      // Ignore storage errors.
    }
    writeTourPreference('enabled');
    setIsPromptOpen(false);
    if (currentTour) {
      const steps = computeSteps(currentTour);
      setActiveTour(currentTour);
      setResolvedSteps(steps);
      setStepIndex(0);
      setIsOpen(steps.length > 0);
    }
  }, [computeSteps, currentTour]);

  const value = useMemo<TourContextValue>(
    () => ({
      isOpen,
      isPromptOpen,
      activeTour,
      resolvedSteps,
      stepIndex,
      hasTour: Boolean(currentTour),
      startTour,
      acceptTourPrompt,
      declineTourPrompt,
      nextStep,
      prevStep,
      goToStep,
      closeTour,
      resetAllTours,
    }),
    [
      isOpen,
      isPromptOpen,
      activeTour,
      resolvedSteps,
      stepIndex,
      currentTour,
      startTour,
      acceptTourPrompt,
      declineTourPrompt,
      nextStep,
      prevStep,
      goToStep,
      closeTour,
      resetAllTours,
    ],
  );

  return <TourContext.Provider value={value}>{children}</TourContext.Provider>;
}

export { type TourPreference } from './tourSteps';

export function useTour(): TourContextValue {
  const ctx = useContext(TourContext);
  if (!ctx) throw new Error('useTour must be used inside TourProvider');
  return ctx;
}
