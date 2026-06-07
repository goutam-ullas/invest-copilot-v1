/**
 * PlatformAdapter — the single seam that lets the shared core run on web and
 * React Native. All web globals the API client currently touches directly
 * (localStorage, sessionStorage, window.location, window.dispatchEvent,
 * document.createElement for CSV download, Sentry) are routed through this
 * interface instead.
 *
 * - Web injects a localStorage/window-backed adapter (preserving today's behavior).
 * - Mobile injects an AsyncStorage + expo-secure-store + expo-file-system adapter.
 *
 * P1 wires `client.ts` to call `getAdapter()` instead of the globals.
 */

/** Minimal async key-value store (AsyncStorage / SecureStore / localStorage-wrapper). */
export interface KVStore {
  get(key: string): Promise<string | null>;
  set(key: string, value: string): Promise<void>;
  remove(key: string): Promise<void>;
}

export interface PlatformAdapter {
  /** Non-sensitive persistence (chat cache, UI prefs, theme). */
  kv: KVStore;
  /** Sensitive persistence (auth/demo tokens). Web may alias this to `kv`. */
  secure: KVStore;
  /**
   * Resolve the current auth Bearer token (Supabase session JWT or demo token).
   * Keeps `@supabase/supabase-js` out of core: web reads the session +
   * localStorage demo token; mobile reads the session + SecureStore demo token.
   * Returns null when unauthenticated.
   */
  getAuthToken(): Promise<string | null>;
  /** Base URL for normal API calls. Web: "/api". Mobile: absolute backend URL. */
  getBaseUrl(): string;
  /** Base URL for streaming (bypasses any proxy timeout). */
  getStreamUrl(): string;
  /** True when running against a local backend (skips some prod-only paths). */
  isLocalhost(): boolean;
  /** Fired when a 401 indicates the session expired. Web: window event; mobile: nav reset. */
  onAuthExpired(): void;
  /** Optional analytics/telemetry sink (Sentry/PostHog on web; RN equivalents on mobile). */
  telemetry?(event: string, data?: Record<string, unknown>): void;
  /** Save a generated file (e.g. CSV export). Web: anchor download; mobile: expo-file-system + share. */
  saveFile?(filename: string, contents: string, mime?: string): Promise<void>;
}

let _adapter: PlatformAdapter | null = null;

/** Called once at app startup by each platform's entry point. */
export function configureCore(adapter: PlatformAdapter): void {
  _adapter = adapter;
}

/** Used internally by the API client / state layer. Throws if not configured. */
export function getAdapter(): PlatformAdapter {
  if (!_adapter) {
    throw new Error(
      "@dawo/core: PlatformAdapter not configured. Call configureCore(adapter) at app startup.",
    );
  }
  return _adapter;
}

/** Test/SSR escape hatch: whether an adapter has been configured yet. */
export function isCoreConfigured(): boolean {
  return _adapter !== null;
}
