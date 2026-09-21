"use client";

/**
 * WatchlistProvider — app-wide store of the user's watchlisted symbols.
 *
 * The watchlist backend (table + routes + client functions) already
 * exists; this provider is the thin shared-state layer that lets the
 * bookmark toggle stay in sync across every surface that shows a symbol
 * (OpportunityCard in the Research screen, the symbol research page
 * header, and the Research → Watchlist tab).
 *
 * - On auth, loads the watched set once via `watchlistGetSymbols()`.
 * - `isWatched(symbol)` is a cheap Set lookup.
 * - `toggle(symbol)` flips the Set OPTIMISTICALLY, then calls
 *   `watchlistAdd` / `watchlistRemove`, reverting on error.
 *
 * Mounted high in AppLayout so any screen can read it via
 * `useWatchlist()`. Returns inert defaults if the provider is absent so
 * callers never crash.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  watchlistGetSymbols,
  watchlistAdd,
  watchlistRemove,
} from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";

type WatchlistContextValue = {
  /** Uppercased symbols the user is watching. */
  watched: Set<string>;
  /** Cheap membership check (case-insensitive). */
  isWatched: (symbol: string) => boolean;
  /** Optimistically add/remove; persists to the backend. */
  toggle: (symbol: string, notes?: string | null) => Promise<void>;
  /** Re-pull the set from the server (e.g. after a remove on the tab). */
  refresh: () => Promise<void>;
};

const WatchlistContext = createContext<WatchlistContextValue | null>(null);

export function useWatchlist(): WatchlistContextValue {
  const ctx = useContext(WatchlistContext);
  if (!ctx) {
    return {
      watched: new Set(),
      isWatched: () => false,
      toggle: async () => {},
      refresh: async () => {},
    };
  }
  return ctx;
}

export function WatchlistProvider({ children }: { children: ReactNode }) {
  const { ready, email, isDemoSession } = useAuth();
  const isAuthenticated = ready && (!!email || isDemoSession);

  const [watched, setWatched] = useState<Set<string>>(new Set());

  const refresh = useCallback(async () => {
    if (!isAuthenticated) return;
    try {
      const res = await watchlistGetSymbols();
      setWatched(new Set((res.symbols || []).map((s) => s.toUpperCase())));
    } catch {
      /* leave existing set on transient failure */
    }
  }, [isAuthenticated]);

  // Load once on auth; clear on sign-out.
  useEffect(() => {
    if (!isAuthenticated) {
      setWatched(new Set());
      return;
    }
    refresh();
  }, [isAuthenticated, refresh]);

  const isWatched = useCallback(
    (symbol: string) => watched.has((symbol || "").toUpperCase()),
    [watched],
  );

  const toggle = useCallback(
    async (symbol: string, notes?: string | null) => {
      const sym = (symbol || "").toUpperCase();
      if (!sym) return;
      const currentlyWatched = watched.has(sym);
      // Optimistic flip.
      setWatched((prev) => {
        const next = new Set(prev);
        if (currentlyWatched) next.delete(sym);
        else next.add(sym);
        return next;
      });
      try {
        if (currentlyWatched) await watchlistRemove(sym);
        else await watchlistAdd(sym, notes ?? null);
      } catch {
        // Revert on failure.
        setWatched((prev) => {
          const next = new Set(prev);
          if (currentlyWatched) next.add(sym);
          else next.delete(sym);
          return next;
        });
      }
    },
    [watched],
  );

  const value: WatchlistContextValue = useMemo(
    () => ({ watched, isWatched, toggle, refresh }),
    [watched, isWatched, toggle, refresh],
  );

  return (
    <WatchlistContext.Provider value={value}>
      {children}
    </WatchlistContext.Provider>
  );
}
