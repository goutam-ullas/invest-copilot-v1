"use client";

/**
 * AnalysisRunsProvider — Phase C.1 of the deep-research UX rework
 * (2026-05-20).
 *
 * App-wide background-mode tracker for Lead Analyst runs.
 *
 * - Polls /engines/analyst/runs/active every 30s to learn which LA runs
 *   are queued or running for the authenticated user. Drives the
 *   TopNav "N analyses running" badge so users see at a glance that
 *   their click is being worked on even after they navigate away.
 * - Polls /engines/notifications every 30s for the unread bell-icon
 *   count and the recent-items dropdown.
 * - Detects newly-completed runs (a run that was active on the
 *   previous poll but no longer is) and fires a one-shot "Your SYMBOL
 *   analysis is ready" toast so the user gets immediate feedback even
 *   if they're not looking at the bell.
 *
 * Mounted high in the tree (inside AppLayout) so any screen can read
 * the state via `useAnalysisRuns()`. Polling pauses while the tab is
 * hidden (visibilitychange) to avoid burning quota on a closed laptop.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  analystRunsActive,
  listNotifications,
  markNotificationRead,
  dismissNotification,
  type ActiveRun,
  type UserNotification,
} from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";

const ACTIVE_RUNS_POLL_MS = 30_000;
const NOTIFS_POLL_MS = 30_000;

type CompletionToast = {
  /** notification id (stable, used as React key) */
  id: number;
  symbol: string;
  view?: string | null;
  run_id?: string | null;
};

type AnalysisRunsContextValue = {
  /** Currently queued/running LA jobs for the user. */
  activeRuns: ActiveRun[];
  /** Most recent notifications (newest first). */
  notifications: UserNotification[];
  /** Number of unread, non-dismissed notifications. */
  unreadCount: number;
  /** Latest "your analysis is ready" event the consumer hasn't acked. */
  pendingCompletionToast: CompletionToast | null;
  ackCompletionToast: () => void;
  /** Mark a notification as opened (decrements badge). */
  markRead: (id: number) => Promise<void>;
  /** Dismiss a notification (removes from list). */
  dismiss: (id: number) => Promise<void>;
  /** Force an immediate poll (e.g. just after the user kicks off an
   *  analysis, so the badge appears without waiting 30s). */
  refresh: () => Promise<void>;
};

const AnalysisRunsContext = createContext<AnalysisRunsContextValue | null>(null);

export function useAnalysisRuns(): AnalysisRunsContextValue {
  const ctx = useContext(AnalysisRunsContext);
  if (!ctx) {
    // Provider missing — return inert defaults so callers don't crash.
    return {
      activeRuns: [],
      notifications: [],
      unreadCount: 0,
      pendingCompletionToast: null,
      ackCompletionToast: () => {},
      markRead: async () => {},
      dismiss: async () => {},
      refresh: async () => {},
    };
  }
  return ctx;
}

export function AnalysisRunsProvider({ children }: { children: ReactNode }) {
  const { ready, email, isDemoSession } = useAuth();
  const isAuthenticated = ready && (!!email || isDemoSession);

  const [activeRuns, setActiveRuns] = useState<ActiveRun[]>([]);
  const [notifications, setNotifications] = useState<UserNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [pendingCompletionToast, setPendingCompletionToast] =
    useState<CompletionToast | null>(null);

  // Track which run_ids were active on the last poll so we can detect
  // disappearances → fire a completion toast for symbols the user kicked
  // off. Stored on a ref so polling doesn't re-render unnecessarily.
  const prevActiveRunIds = useRef<Set<string>>(new Set());
  // Notification IDs we've already shown as a toast — prevents the
  // toast from re-appearing on every poll until the user acks.
  const toastedNotifIds = useRef<Set<number>>(new Set());
  // Track whether we've finished the first poll. Avoids firing a toast
  // for a run that was already complete when the user opened the app.
  const hasBootstrappedRef = useRef(false);

  const fetchActiveRuns = useCallback(async () => {
    if (!isAuthenticated) return;
    const runs = await analystRunsActive();
    setActiveRuns(runs);
    const nowActiveIds = new Set(runs.map((r) => r.run_id));
    // First poll: just record the baseline; don't fire toasts for
    // pre-existing completed runs from earlier sessions.
    if (!hasBootstrappedRef.current) {
      prevActiveRunIds.current = nowActiveIds;
      hasBootstrappedRef.current = true;
      return;
    }
    // Runs that WERE active and are no longer → completed (or failed).
    const completed: string[] = [];
    for (const rid of prevActiveRunIds.current) {
      if (!nowActiveIds.has(rid)) completed.push(rid);
    }
    prevActiveRunIds.current = nowActiveIds;
    if (completed.length > 0) {
      // Fetch notifications to find the matching items for the toast.
      const { items, unread_count } = await listNotifications({ limit: 20 });
      setNotifications(items);
      setUnreadCount(unread_count);
      for (const item of items) {
        if (toastedNotifIds.current.has(item.id)) continue;
        if (item.opened_at || item.dismissed_at) continue;
        if (item.kind !== "analyst_run_complete") continue;
        const itemRunId = (item.payload?.run_id as string | undefined) || null;
        if (itemRunId && completed.includes(itemRunId)) {
          setPendingCompletionToast({
            id: item.id,
            symbol: (item.payload?.symbol as string) || "",
            view: (item.payload?.view as string | null) ?? null,
            run_id: itemRunId,
          });
          toastedNotifIds.current.add(item.id);
          break; // Only show one toast at a time
        }
      }
    }
  }, [isAuthenticated]);

  const fetchNotifications = useCallback(async () => {
    if (!isAuthenticated) return;
    const { items, unread_count } = await listNotifications({ limit: 50 });
    setNotifications(items);
    setUnreadCount(unread_count);
  }, [isAuthenticated]);

  const refresh = useCallback(async () => {
    await Promise.all([fetchActiveRuns(), fetchNotifications()]);
  }, [fetchActiveRuns, fetchNotifications]);

  // ── Initial fetch + interval polling ──────────────────────────────
  useEffect(() => {
    if (!isAuthenticated) return;
    let cancelled = false;
    const tick = () => {
      if (cancelled) return;
      // Skip polling while the tab is hidden (saves API calls + battery).
      if (typeof document !== "undefined" && document.hidden) return;
      fetchActiveRuns().catch(() => {});
      fetchNotifications().catch(() => {});
    };
    tick();
    const activeId = window.setInterval(() => {
      if (cancelled) return;
      if (typeof document !== "undefined" && document.hidden) return;
      fetchActiveRuns().catch(() => {});
    }, ACTIVE_RUNS_POLL_MS);
    const notifsId = window.setInterval(() => {
      if (cancelled) return;
      if (typeof document !== "undefined" && document.hidden) return;
      fetchNotifications().catch(() => {});
    }, NOTIFS_POLL_MS);
    // Re-poll on tab focus so the user sees fresh state immediately
    // after returning from another app.
    const onVis = () => {
      if (!document.hidden) tick();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      cancelled = true;
      window.clearInterval(activeId);
      window.clearInterval(notifsId);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [isAuthenticated, fetchActiveRuns, fetchNotifications]);

  // Reset bootstrap flag on auth change so a fresh login doesn't show
  // toasts for stuff that happened before they signed in.
  useEffect(() => {
    hasBootstrappedRef.current = false;
    prevActiveRunIds.current = new Set();
    toastedNotifIds.current = new Set();
    setPendingCompletionToast(null);
    setActiveRuns([]);
    setNotifications([]);
    setUnreadCount(0);
  }, [isAuthenticated]);

  const ackCompletionToast = useCallback(() => {
    setPendingCompletionToast(null);
  }, []);

  const markRead = useCallback(async (id: number) => {
    await markNotificationRead(id);
    setNotifications((prev) =>
      prev.map((n) =>
        n.id === id ? { ...n, opened_at: new Date().toISOString() } : n,
      ),
    );
    setUnreadCount((c) => Math.max(0, c - 1));
  }, []);

  const dismiss = useCallback(async (id: number) => {
    await dismissNotification(id);
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  }, []);

  const value: AnalysisRunsContextValue = useMemo(
    () => ({
      activeRuns,
      notifications,
      unreadCount,
      pendingCompletionToast,
      ackCompletionToast,
      markRead,
      dismiss,
      refresh,
    }),
    [
      activeRuns,
      notifications,
      unreadCount,
      pendingCompletionToast,
      ackCompletionToast,
      markRead,
      dismiss,
      refresh,
    ],
  );

  return (
    <AnalysisRunsContext.Provider value={value}>
      {children}
    </AnalysisRunsContext.Provider>
  );
}
