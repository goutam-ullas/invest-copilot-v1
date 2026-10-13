// apps/web/src/lib/client.ts
import type { ConvictionCoverage,
  AdvisorResponse,
  ScreenerLatestResponse,
  MyRankingsResponse,
  EngineRunResponse,
  PortfolioMetricsResponse,
  PortfolioPositionsResponse,
  ScreenerConfigResponse,
  ScreenerConfig,
  ScreenerLatestMetaResponse,
  SetScreenerResponse,
  DocLoaderLatestMetaResponse,
  DocLoaderConfig,
  DocCoverageResponse,
  AnalystLatestResponse,
  AnalystLatestMetaResponse,
  AnalystLatestBundleResponse,
  AnalystRunIdeasResponse,
  AnalystPipelineResponse,
  AnalystResearchResponse,
  AnalystConfigResponse,
  AnalystConfig,
  IdeasTodayResponse,
  UserStrategyResponse,
  UserRecommendationsResponse,
  UserCandidatesResponse,
  RecommendationFeedbackResponse,
  RecommendationFeedbackLatestResponse,
  ForensicSignalsResponse,
  InsiderSignalsResponse,
  ForwardModelResponse,
  ThesisResponse,
  KnowledgeEntry,
  CatalystItem,
  EarningsPreviewResponse,
  FactorExposureResponse,
  AttributionResponse,
  MarketEvent,
  EarningsCalendarItem,
  ShortCandidate,
  EnrichedHolding,
  RebalancePlan,
  PortfolioHealth,
  PortfolioXrayResponse,
  CoverageSummaryResponse,
  CoverageUpdateResponse,
  ExaminedConviction,
  ExaminedConvictionsResponse,
  OpenQuestions,
  ACCSummary,
} from "@/lib/types";
import { supabase } from "@/lib/supabase";
import type { DecisionAssistantContext } from "@/lib/advisorContext";
import type { ReviewAssistantContext } from "@/lib/reviewAssistantContext";

// All API calls go through /api proxy (Vercel rewrites to Fly backend).
// Same-origin = no CORS issues, auth headers pass naturally.
const API_BASE = "/api";
// Streaming goes direct to Fly to avoid Vercel's 10s proxy timeout.
const STREAM_BASE = process.env.NEXT_PUBLIC_STREAM_URL || "https://api-morning-silence-6501.fly.dev";
const OPS_API_KEY = process.env.NEXT_PUBLIC_OPS_API_KEY || "";
const FETCH_TIMEOUT_MS = 20_000;
const OPS_SUMMARY_TIMEOUT_MS = 180_000;
const ADVISOR_FETCH_TIMEOUT_MS = 120_000;
const SESSION_TIMEOUT_MS = 12_000;
// ── In-memory SWR cache (stale-while-revalidate) ───────────────────────────
// Returns cached data instantly on tab switch. Background refetch keeps data fresh.
const _apiCache = new Map<string, { data: any; ts: number }>();
const CACHE_TTL_MS = 5 * 60 * 1000; // 5 minutes

function getCached<T>(key: string): T | null {
  const entry = _apiCache.get(key);
  if (entry && Date.now() - entry.ts < CACHE_TTL_MS) return entry.data as T;
  return null;
}

function setCache(key: string, data: any) {
  _apiCache.set(key, { data, ts: Date.now() });
}

/** Clear all cached API data — call after portfolio imports to force re-fetch. */
export function clearApiCache() {
  _apiCache.clear();
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("dawo:data-refresh"));
  }
}

// ── In-flight request deduplication ─────────────────────────────────────────
// If two components fire the same GET request simultaneously (e.g. AppLayout +
// PortfolioScreen both calling enriched-holdings), return the same Promise
// instead of hitting the backend twice.
const _inflight = new Map<string, Promise<any>>();

let authCacheInitialized = false;
let cachedAccessToken: string | null = null;

function activeDemoToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    if (!sessionStorage.getItem("dawo_demo_active")) return null;
    return localStorage.getItem("dawo_demo_token");
  } catch {
    return null;
  }
}

function isDemoMode(): boolean {
  return !!activeDemoToken();
}

async function getSessionWithTimeout(timeoutMs = SESSION_TIMEOUT_MS): Promise<any | null> {
  try {
    const result = await Promise.race([
      supabase.auth.getSession(),
      new Promise<any>((resolve) => {
        setTimeout(() => resolve({ data: { session: null } }), timeoutMs);
      }),
    ]);
    return result?.data?.session ?? null;
  } catch {
    return null;
  }
}

function initAuthCache() {
  if (authCacheInitialized) return;
  if (typeof window === "undefined") return;
  authCacheInitialized = true;

  // Demo mode: seed cache with demo token, skip Supabase entirely
  const demoToken = activeDemoToken();
  if (demoToken) {
    cachedAccessToken = demoToken;
    return;
  }

  supabase.auth.getSession()
    .then(({ data }) => {
      cachedAccessToken = data?.session?.access_token ?? null;
    })
    .catch(() => {
      cachedAccessToken = null;
    });
  supabase.auth.onAuthStateChange((_event, session) => {
    // Guard: never wipe a demo token
    if (isDemoMode()) return;
    cachedAccessToken = session?.access_token ?? null;
  });
}

/**
 * Purge any demo session identity and reset the cached bearer token.
 *
 * Called by AuthProvider the moment a REAL Supabase session is established
 * (signup or login, via either getSession bootstrap or onAuthStateChange).
 * Without this, a demo→signup→import flow left `dawo_demo_token` +
 * `dawo_demo_active` in storage and a stale demo token in `cachedAccessToken`,
 * so apiFetch-based calls (the portfolio page) kept authenticating as the
 * seeded demo user — showing the demo portfolio — while paths that re-resolved
 * the Supabase session (research) showed the real import. Resetting
 * cachedAccessToken forces the next request to resolve the real session token.
 */
export function clearDemoAuth(): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.removeItem("dawo_demo_token");
    localStorage.removeItem("dawo_demo_user_id");
    localStorage.removeItem("dawo_demo_started_at");
    localStorage.removeItem("dawo_decision_workspace_v1");
    sessionStorage.removeItem("dawo_demo_active");
    sessionStorage.removeItem("dawo_demo_welcomed");
    sessionStorage.removeItem("dawo_demo_landed_on_portfolio");
    sessionStorage.removeItem("dawo_demo_landed_on_read");
    sessionStorage.removeItem("dawo_demo_you");
    sessionStorage.removeItem("dawo_focus_tax_cost_map");
    sessionStorage.removeItem("dawo_plan_decision_intent");
    sessionStorage.removeItem("dawo_pending_name_limit");
  } catch {}
  cachedAccessToken = null;
}

async function _fetchOnce(
  input: RequestInfo | URL,
  init: RequestInit | undefined,
  timeoutMs: number,
): Promise<Response> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(input, { ...init, signal: controller.signal });
  } finally {
    clearTimeout(timeoutId);
  }
}

/** Strip query string + host from a URL for Sentry breadcrumbs (no PII). */
function _safePath(input: RequestInfo | URL): string {
  try {
    const url = typeof input === "string" ? input : (input as URL).toString();
    const u = new URL(url, typeof window !== "undefined" ? window.location.origin : "http://x");
    return u.pathname;
  } catch {
    return String(input).slice(0, 120);
  }
}

export function shouldSuppressFetchFailureToast(path: string): boolean {
  const p = String(path || "");
  return [
    /\/engines\/thesis\/examined-conviction\//,
    /\/engines\/screener\//,
    /\/engines\/consensus-trend\//,
    /\/engines\/drivers\/[^/]+\/(frontier|history)/,
    /\/engines\/drivers\/[^/]+$/,
    /\/engines\/etf-reference\//,
    /\/engines\/public\//,
    /\/engines\/ledger\//,
    /\/engines\/ideas\//,
    /\/engines\/expectations\//,
    /\/engines\/analyst\/(refresh|progress|runs\/active|latest|latest-meta|latest-bundle|research|history)\b/,
    /\/portfolio\/(xray|risk-analytics|factor-exposure|performance|enriched-holdings)\b/,
    /\/transition\/(lab|position\/tax-cost-map|plans\/[^/]+\/ips)\b/,
    /\/stock\/demo\//,
  ].some((re) => re.test(p));
}

/** Record a fetch outcome to Sentry breadcrumbs + dispatch a window event
 *  the toast layer can subscribe to. */
function _recordFetchOutcome(
  method: string,
  path: string,
  outcome: "ok" | "retried_ok" | "retried_failed" | "client_error" | "server_error" | "abort" | "network_error",
  detail: { status?: number; ms?: number; retries?: number; errorName?: string } = {},
): void {
  if (typeof window === "undefined") return;
  // Lazy import — Sentry may not be initialized; calling addBreadcrumb on
  // an uninitialized hub is a no-op so this is safe.
  try {
    // @ts-ignore — optional dep
    const Sentry = (window as any).Sentry;
    if (Sentry?.addBreadcrumb) {
      Sentry.addBreadcrumb({
        category: "fetch",
        level: outcome === "ok" || outcome === "retried_ok" ? "info" : "warning",
        message: `${method} ${path} → ${outcome}`,
        data: { ...detail, path, method },
      });
    }
  } catch { /* never break on telemetry */ }
  // Toast / UI signal — only fire for failure outcomes the user should know about.
  if ((outcome === "retried_failed" || outcome === "network_error") && !shouldSuppressFetchFailureToast(path)) {
    try {
      window.dispatchEvent(new CustomEvent("dawo:fetch-failed", {
        detail: { method, path, ...detail },
      }));
    } catch { /* no-op */ }
  }
}

async function fetchWithTimeout(
  input: RequestInfo | URL,
  init?: RequestInit,
  timeoutMs: number = FETCH_TIMEOUT_MS
): Promise<Response> {
  // 2026-05-18 — retry-once on transient failures. A cold-starting Fly
  // machine, a brief platform stutter, or a 502/503 from fly-proxy
  // surfaces as a native `TypeError: Failed to fetch` (TCP RST during
  // wake-up). Without a retry the user sees the error instantly with
  // no recovery. We retry once with a small backoff on TypeError or
  // on a 5xx response. AbortError is not retried (caller intent).
  //
  // Mutation methods (POST/PUT/PATCH/DELETE) are retried ONLY when the
  // caller has sent an Idempotency-Key header — backend dedupes on the
  // key within a short TTL (see T4 idempotency middleware). Without
  // the header, a single transient fails fast as before so we don't
  // duplicate side effects.
  const method = (init?.method || "GET").toUpperCase();
  const path = _safePath(input);
  const idempotent = method === "GET" || method === "HEAD" || method === "OPTIONS";
  const hasIdemKey = !!_readHeader(init?.headers, "Idempotency-Key");
  const retriable = idempotent || hasIdemKey;
  const t0 = (typeof performance !== "undefined") ? performance.now() : 0;
  const ms = () => Math.round(((typeof performance !== "undefined") ? performance.now() : 0) - t0);

  try {
    const res = await _fetchOnce(input, init, timeoutMs);
    // 5xx → retry once when retriable.
    if (retriable && res.status >= 500 && res.status < 600) {
      await new Promise((r) => setTimeout(r, 600));
      try {
        const res2 = await _fetchOnce(input, init, timeoutMs);
        if (res2.ok) {
          _recordFetchOutcome(method, path, "retried_ok", { status: res2.status, ms: ms(), retries: 1 });
          return res2;
        }
        _recordFetchOutcome(method, path, "retried_failed", { status: res2.status, ms: ms(), retries: 1 });
        return res2;
      } catch {
        _recordFetchOutcome(method, path, "retried_failed", { status: res.status, ms: ms(), retries: 1 });
        return res; // return original 5xx if retry itself blows up
      }
    }
    if (res.status >= 500 && res.status < 600) {
      _recordFetchOutcome(method, path, "server_error", { status: res.status, ms: ms() });
    } else if (res.status >= 400) {
      _recordFetchOutcome(method, path, "client_error", { status: res.status, ms: ms() });
    } else {
      _recordFetchOutcome(method, path, "ok", { status: res.status, ms: ms() });
    }
    return res;
  } catch (e: any) {
    if (e?.name === "AbortError") {
      _recordFetchOutcome(method, path, "abort", { ms: ms(), errorName: "AbortError" });
      throw new Error(`Request timeout after ${Math.round(timeoutMs / 1000)}s`);
    }
    // Network-level error ("TypeError: Failed to fetch"). Retry once when retriable.
    if (retriable && e?.name === "TypeError") {
      await new Promise((r) => setTimeout(r, 600));
      try {
        const res2 = await _fetchOnce(input, init, timeoutMs);
        if (res2.ok) {
          _recordFetchOutcome(method, path, "retried_ok", { status: res2.status, ms: ms(), retries: 1 });
        } else {
          _recordFetchOutcome(method, path, "retried_failed", { status: res2.status, ms: ms(), retries: 1 });
        }
        return res2;
      } catch (e2: any) {
        _recordFetchOutcome(method, path, "retried_failed", { ms: ms(), retries: 1, errorName: e2?.name || "Error" });
        throw e2;
      }
    }
    _recordFetchOutcome(method, path, "network_error", { ms: ms(), errorName: e?.name || "Error" });
    throw e;
  }
}

/** Look up a header value across the various RequestInit headers shapes. */
function _readHeader(headers: HeadersInit | undefined, name: string): string | null {
  if (!headers) return null;
  const target = name.toLowerCase();
  try {
    if (headers instanceof Headers) return headers.get(name);
    if (Array.isArray(headers)) {
      for (const [k, v] of headers) {
        if (String(k).toLowerCase() === target) return String(v);
      }
      return null;
    }
    if (typeof headers === "object") {
      for (const k of Object.keys(headers as Record<string, string>)) {
        if (k.toLowerCase() === target) return (headers as Record<string, string>)[k];
      }
    }
  } catch { /* ignore */ }
  return null;
}

function tryExtractDetail(raw: string): string | null {
  const text = String(raw || "").trim();
  if (!text) return null;
  try {
    const parsed = JSON.parse(text);
    const detail = parsed?.detail;
    if (typeof detail === "string" && detail.trim()) return detail.trim();
  } catch {
    // not json
  }
  return text;
}

function userFacingHttpError(status: number, statusText: string, bodyText: string): string {
  const detail = tryExtractDetail(bodyText) || "";
  const low = `${status} ${statusText} ${detail}`.toLowerCase();

  if (status === 401 || low.includes("invalid token") || low.includes("unauthorized")) {
    return "We could not verify your sign-in session. Please refresh the page. If this keeps happening, sign out and sign in again.";
  }
  if (status === 403) {
    // Plan-gating returns {"detail": {"detail": "upgrade_required", ...}}
    // Suppress console noise — UpgradeGate UI handles these visually.
    if (low.includes("upgrade_required")) {
      return "__PLAN_LIMIT__";
    }
    return "You do not have access to this feature.";
  }
  if (status === 429) {
    // Daily-quota 429 from analyst/research for Starter users carries the
    // same upgrade_required detail — route it through the same sentinel so
    // UpgradeGate renders the upsell rather than a raw error toast.
    if (low.includes("upgrade_required") || low.includes("research_limit")) {
      return "__PLAN_LIMIT__";
    }
    return "Too many requests. Please wait a moment and try again.";
  }
  if (status === 404) {
    return "Requested resource not found.";
  }
  if (status >= 500) {
    // Pass through detail for broker/integration errors so the real cause is visible
    if (detail) return detail;
    return "Service temporarily unavailable. Please retry.";
  }

  if (detail) return `${status} ${statusText} - ${detail}`;
  return `${status} ${statusText}`;
}

async function authHeadersWithOptions(opts?: { required?: boolean; forceRefresh?: boolean }): Promise<Record<string, string>> {
  initAuthCache();
  const required = opts?.required !== false;

  // Demo mode: always use demo token, skip Supabase entirely
  const activeDemo = activeDemoToken();
  if (activeDemo) {
    const dt = activeDemo;
    if (dt) { cachedAccessToken = dt; return { Authorization: `Bearer ${dt}` }; }
  }

  try {
    if (!opts?.forceRefresh && cachedAccessToken) return { Authorization: `Bearer ${cachedAccessToken}` };
    const session = await getSessionWithTimeout();
    const token = session?.access_token;
    if (!token) {
      // Fallback: check for an active demo session token.
      const demoToken = activeDemoToken();
      if (demoToken) {
        cachedAccessToken = demoToken;
        return { Authorization: `Bearer ${demoToken}` };
      }
      cachedAccessToken = null;
      if (required) {
        throw new Error("Please sign in to continue.");
      }
      return {};
    }
    cachedAccessToken = token;
    return { Authorization: `Bearer ${token}` };
  } catch {
    // Fallback: check for an active demo session token.
    const demoToken = activeDemoToken();
    if (demoToken) {
      cachedAccessToken = demoToken;
      return { Authorization: `Bearer ${demoToken}` };
    }
    if (required) {
      throw new Error("Please sign in to continue.");
    }
    return {};
  }
}

function normalizeHeaders(headers?: HeadersInit): Record<string, string> {
  if (!headers) return {};
  if (headers instanceof Headers) {
    const out: Record<string, string> = {};
    headers.forEach((v, k) => {
      out[k] = v;
    });
    return out;
  }
  if (Array.isArray(headers)) {
    const out: Record<string, string> = {};
    for (const [k, v] of headers) out[k] = String(v);
    return out;
  }
  return Object.fromEntries(
    Object.entries(headers).map(([k, v]) => [k, String(v)])
  );
}

export const apiJson = {
  baseUrl: API_BASE,
};

export type SymbolLookupResponse = {
  count: number;
  results: Array<{ symbol: string; name?: string | null; source?: string | null }>;
};

export type AnalystAgentSession = {
  session_id: string;
  user_id?: string;
  region?: string;
  status?: string;
  objective?: string;
  strategy_note?: string | null;
  risk_profile?: string | null;
  latest_artifact_id?: string | null;
  conversation?: Array<{ role?: string; content?: string; ts?: string }>;
  created_at?: string;
  updated_at?: string;
};

export type AnalystAgentArtifact = {
  artifact_id: string;
  session_id: string;
  user_id?: string;
  region?: string;
  version?: number;
  status?: string;
  summary?: string | null;
  plan?: Record<string, any>;
  validation?: Record<string, any>;
  code_text?: string;
  created_at?: string;
  updated_at?: string;
};

async function fetchJson<T>(
  path: string,
  init?: RequestInit,
  opts?: { requireAuth?: boolean; timeoutMs?: number; _retry?: boolean; directBackend?: boolean; soft404?: boolean }
): Promise<T> {
  // ── In-flight dedup for GET requests ──────────────────────────────────
  const isGet = !init?.method || init.method === "GET";
  const dedupKey = isGet && !init?.body ? path : null;
  if (dedupKey && _inflight.has(dedupKey)) {
    return _inflight.get(dedupKey)! as Promise<T>;
  }
  const promise = _fetchJsonInner<T>(path, init, opts);
  if (dedupKey) {
    _inflight.set(dedupKey, promise);
    promise.finally(() => _inflight.delete(dedupKey));
  }
  return promise;
}

/** Generate a v4 UUID for use as an Idempotency-Key. Falls back to a
 *  random-string hex when crypto.randomUUID is unavailable. */
function _newIdempotencyKey(): string {
  try {
    if (typeof crypto !== "undefined" && typeof (crypto as any).randomUUID === "function") {
      return (crypto as any).randomUUID();
    }
  } catch { /* ignore */ }
  // Fallback: 32 hex chars from Math.random (NOT cryptographically secure,
  // but adequate as a dedupe key — collisions across users have no security
  // implication because the cache key is hashed with user_id + method + path).
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

function notifyApiOk(path: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent("dawo:api-ok", { detail: { path, ts: Date.now() } }));
}

async function _fetchJsonInner<T>(
  path: string,
  init?: RequestInit,
  opts?: { requireAuth?: boolean; timeoutMs?: number; _retry?: boolean; directBackend?: boolean; soft404?: boolean; noIdempotency?: boolean }
): Promise<T> {
  const requireAuth = opts?.requireAuth !== false;
  const timeoutMs = Number.isFinite(opts?.timeoutMs) ? Number(opts?.timeoutMs) : FETCH_TIMEOUT_MS;
  const base = opts?.directBackend ? STREAM_BASE : API_BASE;
  const auth = await authHeadersWithOptions({ required: requireAuth });
  const mergedHeaders: Record<string, string> = {
    ...normalizeHeaders(init?.headers),
    ...auth,
  };
  // Auto-set Content-Type for JSON string bodies
  if (init?.body && typeof init.body === "string" && !mergedHeaders["content-type"] && !mergedHeaders["Content-Type"]) {
    mergedHeaders["Content-Type"] = "application/json";
  }
  // 2026-05-18 — auto-attach Idempotency-Key on mutation methods so the
  // backend IdempotencyMiddleware can dedupe retried requests. The
  // fetchWithTimeout wrapper sees this header and enables retry-once on
  // transient failures for POSTs. Caller can opt out via noIdempotency
  // (e.g. legitimate non-retriable side effects).
  const method = (init?.method || "GET").toUpperCase();
  const isMutation = method === "POST" || method === "PUT" || method === "PATCH" || method === "DELETE";
  if (isMutation && !opts?.noIdempotency && !mergedHeaders["Idempotency-Key"] && !mergedHeaders["idempotency-key"]) {
    mergedHeaders["Idempotency-Key"] = _newIdempotencyKey();
  }
  let res = await fetchWithTimeout(`${base}${path}`, {
    ...init,
    headers: mergedHeaders,
    cache: "no-store",
  }, timeoutMs);

  // Retry once with a fresh session token to absorb stale-cache auth races after sign-in/out.
  if (res.status === 401 && !opts?._retry && requireAuth) {
    cachedAccessToken = null;
    const retryAuth = await authHeadersWithOptions({ required: requireAuth, forceRefresh: true });
    const retryHeaders: Record<string, string> = {
      ...normalizeHeaders(init?.headers),
      ...retryAuth,
    };
    // Preserve the Idempotency-Key from the first attempt so the backend
    // can dedupe if the first attempt actually executed before failing
    // with 401 (rare but possible during token-refresh races).
    if (mergedHeaders["Idempotency-Key"]) {
      retryHeaders["Idempotency-Key"] = mergedHeaders["Idempotency-Key"];
    }
    if (mergedHeaders["Content-Type"] && !retryHeaders["Content-Type"]) {
      retryHeaders["Content-Type"] = mergedHeaders["Content-Type"];
    }
    res = await fetchWithTimeout(`${base}${path}`, {
      ...init,
      headers: retryHeaders,
      cache: "no-store",
    }, timeoutMs);
  }

  if (!res.ok) {
    // soft404: return null instead of throwing for expected "no data" 404s
    if (res.status === 404 && opts?.soft404) {
      return null as T;
    }
    const text = await res.text().catch(() => "");

    // Wallet 402: throw a typed error so UI can render TopUpModal.
    if (res.status === 402) {
      const detail = _extractDetailObject(text);
      throw new InsufficientBalanceError(detail);
    }

    // Post-retry 401: the session is expired and the refresh attempt above
    // already failed. Throw a typed error so callers swallowing rejected
    // Promise.allSettled siblings can distinguish auth-expiry from absent
    // data (which would otherwise render as "no data available"). Also
    // dispatch a global event so a top-level banner / toast can react
    // without every call site needing its own catch.
    if (res.status === 401 && requireAuth) {
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("dawo:auth-expired", { detail: { path } }));
      }
      throw new AuthExpiredError(path);
    }

    const msg = userFacingHttpError(res.status, res.statusText, text);
    // Plan-limit 403s are expected for Starter/demo users — swallow silently.
    // The UpgradeGate component already handles the UI for gated features.
    if (msg === "__PLAN_LIMIT__") {
      return null as T;
    }
    // Preserve the structured body alongside the message. Several endpoints
    // answer with an informative refusal — a missing target, an unclassified
    // holding — where the body says what to do next. Flattening that to a
    // string turns actionable guidance into raw JSON on screen.
    const err = new Error(msg) as Error & { detail?: any; status?: number };
    err.detail = _extractDetailObject(text);
    err.status = res.status;
    throw err;
  }

  notifyApiOk(path);
  return (await res.json()) as T;
}

/**
 * Thrown when the backend returns 402 (insufficient wallet balance).
 * Carries the structured detail so TopUpModal can render required/balance/shortfall.
 */
export class InsufficientBalanceError extends Error {
  code = "insufficient_balance";
  detail: {
    required_cents?: number;
    balance_cents?: number;
    free_runs_remaining?: number;
    topup_url?: string;
    message?: string;
  };
  constructor(detail: any) {
    super(detail?.message || "Insufficient wallet balance");
    this.name = "InsufficientBalanceError";
    this.detail = detail || {};
  }
}

/**
 * Thrown when an authenticated request returns 401 even after the
 * one-shot session-refresh retry. Indicates the Supabase session has
 * truly expired and the user needs to re-auth.
 *
 * Callers using Promise.allSettled should inspect rejected reasons via
 * `isAuthExpiredError(reason)` and surface a re-auth prompt rather than
 * letting the empty data state render as "no data available".
 */
export class AuthExpiredError extends Error {
  code = "auth_expired" as const;
  path: string;
  constructor(path: string) {
    super("Session expired. Please refresh to sign in again.");
    this.name = "AuthExpiredError";
    this.path = path;
  }
}

export function isAuthExpiredError(err: unknown): err is AuthExpiredError {
  return !!err && typeof err === "object" && (err as any).code === "auth_expired";
}

function _extractDetailObject(bodyText: string): any {
  try {
    const parsed = JSON.parse(bodyText);
    const d = parsed?.detail;
    if (d && typeof d === "object") return d;
    if (typeof d === "string") {
      try { return JSON.parse(d); } catch { return { message: d }; }
    }
    return parsed;
  } catch {
    return { message: bodyText };
  }
}

async function fetchJsonNoAuth<T>(
  path: string,
  init?: RequestInit,
  opts?: { timeoutMs?: number }
): Promise<T> {
  const timeoutMs = Number.isFinite(opts?.timeoutMs) ? Number(opts?.timeoutMs) : FETCH_TIMEOUT_MS;
  const res = await fetchWithTimeout(`${API_BASE}${path}`, {
    ...init,
    headers: normalizeHeaders(init?.headers),
    cache: "no-store",
  }, timeoutMs);

  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(userFacingHttpError(res.status, res.statusText, text));
  }

  return (await res.json()) as T;
}

/**
 * Fetch for /ops/* endpoints — goes direct to Fly backend (bypasses Vercel 10s proxy)
 * and sends X-API-Key header for authentication.
 */
async function fetchJsonOps<T>(
  path: string,
  init?: RequestInit,
  opts?: { timeoutMs?: number }
): Promise<T> {
  const timeoutMs = Number.isFinite(opts?.timeoutMs) ? Number(opts?.timeoutMs) : OPS_SUMMARY_TIMEOUT_MS;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...normalizeHeaders(init?.headers),
  };
  if (OPS_API_KEY) headers["X-API-Key"] = OPS_API_KEY;
  const res = await fetchWithTimeout(`${STREAM_BASE}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  }, timeoutMs);

  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(userFacingHttpError(res.status, res.statusText, text));
  }

  return (await res.json()) as T;
}

export async function health() {
  return fetchJsonNoAuth<{ ok: boolean }>("/health");
}

/* Screener */
export async function screenerLatest(limit = 20, region?: string | null) {
  const qs = region ? `&region=${encodeURIComponent(region)}` : "";
  return fetchJson<ScreenerLatestResponse>(`/engines/screener/latest?limit=${limit}${qs}`, undefined, { directBackend: true });
}

export async function symbolLookup(q: string, region?: string | null, limit = 8) {
  const qs = new URLSearchParams();
  qs.set("q", q);
  qs.set("limit", String(limit));
  if (region) qs.set("region", region);
  return fetchJson<SymbolLookupResponse>(`/engines/symbol-lookup?${qs.toString()}`);
}

export async function screenerLatestMeta(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<ScreenerLatestMetaResponse>(`/engines/screener/latest-meta${qs}`, undefined, { directBackend: true });
}

export async function getScreenerConfig() {
  return fetchJson<ScreenerConfigResponse>("/engines/screener/config");
}

export async function updateScreenerConfig(config: ScreenerConfig) {
  return fetchJson<{ ok: boolean; message?: string; config: ScreenerConfig }>(
    "/engines/screener/config",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    }
  );
}

export async function runScreener(
  mode?: string | null,
  region?: string | null
): Promise<EngineRunResponse> {
  const qs = new URLSearchParams();
  if (mode) qs.set("mode", mode);
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<EngineRunResponse>(`/engines/screener/run${suffix}`, { method: "POST" });
}

export async function runDiscovery(region?: string | null): Promise<EngineRunResponse> {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<EngineRunResponse>(`/engines/discovery/run${qs}`, { method: "POST" });
}

/* Doc Loader */
export async function runDocLoader(
  limit?: number | null,
  region?: string | null,
  targetRunTs?: string | null,
  mode: "all" | "missing_only" | "as_is" = "all"
): Promise<EngineRunResponse> {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<EngineRunResponse>(`/engines/doc-loader/run${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limit: limit ?? null, target_run_ts: targetRunTs ?? null, mode }),
  });
}

export async function docLoaderLatestMeta() {
  return fetchJson<DocLoaderLatestMetaResponse>("/engines/doc-loader/latest-meta");
}

export async function getDocLoaderConfig() {
  return fetchJson<DocLoaderConfig>("/engines/doc-loader/config");
}

export async function updateDocLoaderConfig(enabled: boolean) {
  return fetchJson<{ ok: boolean; config: DocLoaderConfig }>("/engines/doc-loader/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
}

export async function docLoaderCoverage(limit = 50, region?: string | null) {
  const qs = region ? `&region=${encodeURIComponent(region)}` : "";
  return fetchJson<DocCoverageResponse>(`/engines/doc-loader/coverage?limit=${limit}${qs}`);
}

/* Analyst */
export async function runAnalyst(topN: number | null = null, region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<{ ok: boolean; run_ts?: string; ranked?: number; [k: string]: any }>(
    `/engines/analyst/run${qs}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ top_n: topN }),
    }
  );
}

/**
 * Trigger a fresh Lead Analyst run for `symbol`. Used by the symbol-hero
 * stale-verdict banner ("Re-analyze now"). Routes through
 * ensure_analysis_for_click so it shares quota / coverage / queue logic with
 * the click-to-trigger research path (and actually refreshes the
 * analyst_research row the rest of the UI reads from). Response shape:
 *   {status: "ready",   cached: true}
 *   {status: "pending", enqueued: true, run_id: "..."}
 *   {status: "blocked", reason: "starter_quota" | "enqueue_failed" | ...}
 */
export async function triggerSymbolReanalysis(symbol: string, region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<{
    status: "ready" | "pending" | "blocked";
    cached?: boolean;
    enqueued?: boolean;
    run_id?: string;
    reason?: string;
    [k: string]: any;
  }>(
    `/engines/analyst/refresh/${encodeURIComponent(symbol.toUpperCase())}${qs}`,
    { method: "POST" }
  );
}

/** Look up whether `symbol` had a confirmed corporate-action split since
 *  the given ISO timestamp. Used by the symbol page's stale-verdict banner
 *  to pick "split detected" wording vs neutral "large price move" wording.
 *  Reads from `stock_splits` (populated from FMP). */
export async function fetchRecentSplit(symbol: string, sinceIso?: string | null) {
  const qs = sinceIso ? `?since=${encodeURIComponent(sinceIso)}` : "";
  return fetchJson<{
    has_split: boolean;
    split_date: string | null;
    ratio_label: string | null;
    factor: number | null;
  }>(`/engines/symbols/${encodeURIComponent(symbol.toUpperCase())}/recent-split${qs}`);
}

export async function runAnalystWithIdeas(
  topN: number | null = null,
  ideasLimit: number | null = 10,
  region?: string | null
) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<AnalystRunIdeasResponse>(`/engines/analyst/run-with-ideas${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ top_n: topN, ideas_limit: ideasLimit }),
  });
}

export async function runAnalystPipeline(
  payload: {
    topN?: number | null;
    ideasLimit?: number | null;
    docLimit?: number | null;
    targetRunTs?: string | null;
  } = {},
  region?: string | null
) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<AnalystPipelineResponse>(`/engines/analyst/run-pipeline${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      top_n: payload.topN ?? null,
      ideas_limit: payload.ideasLimit ?? null,
      doc_limit: payload.docLimit ?? null,
      target_run_ts: payload.targetRunTs ?? null,
    }),
  });
}

export async function analystLatest(limit = 20, region?: string | null) {
  const qs = region ? `&region=${encodeURIComponent(region)}` : "";
  return fetchJson<AnalystLatestResponse>(`/engines/analyst/latest?limit=${limit}${qs}`);
}

export async function analystLatestMeta(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<AnalystLatestMetaResponse>(`/engines/analyst/latest-meta${qs}`);
}

export async function analystLatestBundle(
  limit = 20,
  ideasLimit = 10,
  region?: string | null
) {
  const qs = new URLSearchParams();
  qs.set("limit", String(limit));
  qs.set("ideas_limit", String(ideasLimit));
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<AnalystLatestBundleResponse>(`/engines/analyst/latest-bundle${suffix}`);
}

export async function analystResearch(symbol: string, region?: string | null) {
  const qs = region ? `&region=${encodeURIComponent(region)}` : "";
  return fetchJson<AnalystResearchResponse>(
    `/engines/analyst/research?symbol=${encodeURIComponent(symbol)}${qs}`
  );
}

export type SymbolTrackRecord = {
  symbol: string;
  horizon?: string;
  view?: string | null;
  evaluated_count: number;
  hits?: number;
  hit_rate: number | null;
  median_return?: number | null;
  reached_target_rate?: number | null;
  beat_sp_rate?: number | null;
  freshness_label?: string;
};

/** M2.3 — per-symbol track record for the verdict trust line ("right N of M").
 *  Public endpoint; returns a `building` shape (evaluated_count 0) when there
 *  are no completed calls yet to score. */
export async function symbolTrackRecord(symbol: string, horizon: string = "12mo") {
  return fetchJson<SymbolTrackRecord>(
    `/track-record/${encodeURIComponent(symbol)}?horizon=${encodeURIComponent(horizon)}`
  );
}

// ── Research workspaces (M2.2) — named, persistent research projects ──────
export type Workspace = {
  id: string;
  name: string;
  thesis_symbol?: string | null;
  chat_session_id?: string | null;
  investigation_id?: string | null;
  pinned_artifacts?: any[];
  status?: string;
  created_at?: string;
  updated_at?: string;
};

export async function listWorkspaces() {
  return fetchJson<{ ok: boolean; workspaces: Workspace[] }>(`/engines/workspaces`);
}
export async function createWorkspace(body: {
  name: string; thesis_symbol?: string | null; chat_session_id?: string | null; pinned_artifacts?: any[];
}) {
  return fetchJson<{ ok: boolean; workspace_id?: string }>(
    `/engines/workspaces`, { method: "POST", body: JSON.stringify(body) }
  );
}
export async function getWorkspace(id: string) {
  return fetchJson<Workspace>(`/engines/workspaces/${encodeURIComponent(id)}`);
}
export async function updateWorkspace(id: string, body: {
  name?: string; pinned_artifacts?: any[]; thesis_symbol?: string | null; chat_session_id?: string | null;
}) {
  return fetchJson<{ ok: boolean }>(
    `/engines/workspaces/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) }
  );
}
export async function deleteWorkspace(id: string) {
  return fetchJson<{ ok: boolean }>(
    `/engines/workspaces/${encodeURIComponent(id)}`, { method: "DELETE" }
  );
}

// 2026-05-20 Phase B — per-run progress snapshot for the
// AnalysisProgressChecklist. Returns null on 404 (e.g. when the run
// pre-dates the Phase B instrumentation) so callers gracefully fall
// back to the Phase A spinner UX.
export type AnalystProgressResponse = {
  ok: boolean;
  run_id: string;
  symbol: string;
  user_id: string | null;
  status: "queued" | "running" | "complete" | "failed";
  current_stage_index: number | null;
  current_stage_name: string | null;
  completed_stage_indices: number[];
  error_reason: string | null;
  started_at: string | null;
  updated_at: string | null;
  finished_at: string | null;
  elapsed_sec: number | null;
  total_stages: number;
};

export async function analystProgress(runId: string): Promise<AnalystProgressResponse | null> {
  return fetchJson<AnalystProgressResponse>(
    `/engines/analyst/progress/${encodeURIComponent(runId)}`,
    undefined,
    { directBackend: true, soft404: true, timeoutMs: 10_000 },
  );
}

// 2026-05-20 Phase B — canonical stage catalogue. Cached for the
// session (the stage list never changes between deploys; if it does,
// the user can refresh). Read-only, unauthenticated.
export type AnalystProgressStage = {
  index: number;
  name: string;
  label: string;
};

// 2026-05-20 Phase C.1 — running-analyses + notifications types
export type ActiveRun = {
  run_id: string;
  symbol: string;
  status: "queued" | "running";
  current_stage_index: number | null;
  current_stage_name: string | null;
  completed_stage_indices: number[];
  started_at: string | null;
  updated_at: string | null;
};

export async function analystRunsActive(): Promise<ActiveRun[]> {
  try {
    const resp = await fetchJson<{ ok: boolean; runs: ActiveRun[] }>(
      "/engines/analyst/runs/active",
      undefined,
      { directBackend: true, timeoutMs: 10_000 },
    );
    return resp?.runs ?? [];
  } catch {
    return [];
  }
}

export type UserNotification = {
  id: number;
  user_id: string;
  kind: string;
  payload: Record<string, any>;
  created_at: string | null;
  delivered_in_app_at: string | null;
  opened_at: string | null;
  dismissed_at: string | null;
};

export async function listNotifications(opts?: {
  limit?: number;
  onlyUnread?: boolean;
}): Promise<{ items: UserNotification[]; unread_count: number }> {
  const params = new URLSearchParams();
  if (opts?.limit) params.set("limit", String(opts.limit));
  if (opts?.onlyUnread) params.set("only_unread", "true");
  const qs = params.toString() ? `?${params.toString()}` : "";
  try {
    const resp = await fetchJson<{
      ok: boolean;
      items: UserNotification[];
      unread_count: number;
    }>(`/engines/notifications${qs}`, undefined, {
      directBackend: true,
      timeoutMs: 10_000,
    });
    return {
      items: resp?.items ?? [],
      unread_count: resp?.unread_count ?? 0,
    };
  } catch {
    return { items: [], unread_count: 0 };
  }
}

export async function markNotificationRead(notifId: number): Promise<void> {
  try {
    await fetchJson(
      `/engines/notifications/${notifId}/read`,
      { method: "POST" },
      { directBackend: true, timeoutMs: 10_000 },
    );
  } catch {
    // Best-effort; failure just means the badge stays for one more poll
  }
}

export async function dismissNotification(notifId: number): Promise<void> {
  try {
    await fetchJson(
      `/engines/notifications/${notifId}/dismiss`,
      { method: "POST" },
      { directBackend: true, timeoutMs: 10_000 },
    );
  } catch {
    // Best-effort
  }
}

/**
 * Register a device for push notifications (Item 11 — shipped DARK).
 *
 * Stores a token so the backend's engagement-notifier can later fan a
 * material-event notification out to this browser/device. Delivery is gated
 * server-side by PUSH_FANOUT_ENABLED + VAPID creds, so this is a no-op end-to-end
 * until that flag is flipped. NOT auto-invoked anywhere yet — a future opt-in UI
 * (Settings → Notifications "Enable browser push") will call it after
 * `Notification.requestPermission()` + a service-worker subscription. Kept here so
 * the wiring exists when the flag goes live.
 */
export async function registerPushToken(
  platform: "web" | "expo",
  token: string,
): Promise<boolean> {
  try {
    const r = await fetchJson<{ ok?: boolean }>(
      `/engines/notifications/push-token`,
      { method: "POST", body: JSON.stringify({ platform, token }) },
      { directBackend: true, timeoutMs: 10_000 },
    );
    return !!r?.ok;
  } catch {
    return false;
  }
}

/**
 * Subscribe this browser to web-push and register the resulting subscription.
 * Scaffold only — NOT auto-called. Returns false (gracefully) when the browser
 * lacks Push support, the user denies permission, or no VAPID public key is
 * configured (NEXT_PUBLIC_VAPID_PUBLIC_KEY). Safe to wire to an opt-in toggle
 * once the backend flag is live.
 */
export async function enableBrowserPush(): Promise<boolean> {
  try {
    if (typeof window === "undefined" || !("serviceWorker" in navigator) || !("PushManager" in window)) {
      return false;
    }
    const vapid = process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY;
    if (!vapid) return false; // no key configured → push not live yet
    const perm = await Notification.requestPermission();
    if (perm !== "granted") return false;
    const reg = await navigator.serviceWorker.register("/sw-push.js");
    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: _urlBase64ToUint8Array(vapid) as BufferSource,
    });
    return await registerPushToken("web", JSON.stringify(sub));
  } catch {
    return false;
  }
}

function _urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

let _stagesCache: AnalystProgressStage[] | null = null;
export async function analystProgressStages(): Promise<AnalystProgressStage[]> {
  if (_stagesCache) return _stagesCache;
  try {
    const resp = await fetchJson<{ ok: boolean; stages: AnalystProgressStage[] }>(
      "/engines/analyst/progress/stages",
      undefined,
      { directBackend: true, requireAuth: false, timeoutMs: 10_000 },
    );
    if (resp?.stages && Array.isArray(resp.stages)) {
      _stagesCache = resp.stages;
      return resp.stages;
    }
  } catch {
    // Fall through to a hardcoded fallback so the checklist still
    // renders if the reference endpoint is briefly unreachable.
  }
  _stagesCache = [
    { index: 0, name: "understand_symbol", label: "Reading the business" },
    { index: 1, name: "propose_scenarios", label: "Drafting bull / base / bear cases" },
    { index: 2, name: "run_scenario_valuation", label: "Running DCF + Forward P/E + peer multiples" },
    { index: 3, name: "run_scenario_stress", label: "Stress-testing assumptions" },
    // Mirrors app/engines/analyst_progress.py STAGES. Kept in step by hand, so
    // an index change here without one there renumbers the bar mid-analysis.
    // reconcile_scenario_methods removed 2026-08-29 with the blend it served.
    { index: 4, name: "submit_valuation_scorecard", label: "Bear vs bull pressure test" },
    { index: 5, name: "finalize_report", label: "Writing the thesis" },
  ];
  return _stagesCache;
}

// ---------------------------------------------------------------------------
// Phase 7 PR3 — per-symbol lazy endpoints (symbol_extras router)
// ---------------------------------------------------------------------------

export async function fetchFilingRisks(symbol: string) {
  return fetchJson<any>(`/engines/analyst/filing-risks?symbol=${encodeURIComponent(symbol)}`);
}

export async function fetchFilingOpportunities(symbol: string) {
  return fetchJson<any>(`/engines/analyst/filing-opportunities?symbol=${encodeURIComponent(symbol)}`);
}

export async function fetchTranscriptSignals(symbol: string) {
  return fetchJson<any>(`/engines/analyst/transcript-signals?symbol=${encodeURIComponent(symbol)}`);
}

export async function fetchGuidanceTrajectory(symbol: string, n = 4) {
  return fetchJson<any>(
    `/engines/analyst/guidance-trajectory?symbol=${encodeURIComponent(symbol)}&n=${n}`,
  );
}

export async function fetchGuidanceTrackRecord(symbol: string, lookbackQuarters = 8) {
  return fetchJson<any>(
    `/engines/analyst/guidance-track-record?symbol=${encodeURIComponent(symbol)}&lookback_quarters=${lookbackQuarters}`,
  );
}

export async function fetchSegments(symbol: string, n = 4) {
  return fetchJson<any>(`/engines/analyst/segments?symbol=${encodeURIComponent(symbol)}&n=${n}`);
}

export async function fetchFinancialsHistory(symbol: string, years = 8) {
  return fetchJson<any>(
    `/engines/analyst/financials-history?symbol=${encodeURIComponent(symbol)}&years=${years}`,
  );
}

export async function fetchCatalystsPlus(symbol: string, days = 180) {
  return fetchJson<any>(
    `/engines/analyst/catalysts-plus?symbol=${encodeURIComponent(symbol)}&days=${days}`,
  );
}

// ── Macro Research tab ─────────────────────────────────────────────

export async function fetchMacroSnapshot(region: string = "US") {
  return fetchJson<import("./types").MacroSnapshot>(
    `/engines/macro/snapshot?region=${encodeURIComponent(region)}`,
  );
}

export async function fetchMacroIndicator(indicator: string) {
  return fetchJson<import("./types").MacroIndicatorDetail>(
    `/engines/macro/indicator/${encodeURIComponent(indicator)}`,
  );
}

export async function fetchPortfolioMacroExposure(region = "us") {
  return fetchJson<import("./types").PortfolioMacroExposure>(
    `/portfolio/macro-exposure?region=${encodeURIComponent(region)}`,
  );
}

// Macro Research Desk — Track A3: per-symbol "macro fit" regime read.
// soft404 → null when there's no resolvable sector / no macro substrate, so the
// Brief simply renders nothing (no error surfaced).
export async function getMacroFit(
  symbol: string,
  region = "us",
): Promise<import("./types").MacroFit | null> {
  return fetchJson<import("./types").MacroFit | null>(
    `/engines/macro-fit/${encodeURIComponent(symbol)}?region=${encodeURIComponent(region)}`,
    undefined,
    { soft404: true },
  );
}

// Macro Research Desk — Track B: the top-down "deploy new capital" flow.
// (1) The house Macro View (region-level, NOT per-user) — soft404 → null when
//     no view has been persisted yet, so the surface renders nothing.
export async function getMacroView(
  region = "us",
): Promise<import("./types").MacroView | null> {
  return fetchJson<import("./types").MacroView | null>(
    `/engines/macro-view?region=${encodeURIComponent(region)}`,
    undefined,
    { directBackend: true, soft404: true, timeoutMs: 10_000 },
  );
}

// Forward sector demand for a symbol's industry — the headline demand decomposed
// into named end-markets (real-economy depth program Phase 6). soft404 → null
// when the symbol has no mapped industry or no forward-demand data yet, so the
// Brief's "What's driving demand" section simply renders nothing.
export async function forwardDemand(
  symbol: string,
): Promise<import("./types").ForwardDemand | null> {
  return fetchJson<import("./types").ForwardDemand | null>(
    `/engines/forward-demand/${encodeURIComponent(symbol)}`,
    undefined,
    { directBackend: true, soft404: true, timeoutMs: 10_000 },
  );
}

// (1b) Regime-conditional forward outcomes (the base-rate layer): for the macro
//      view's regime, what each bucket (sector / region / factor) historically
//      returned over the next N months. Region-level (NOT per-user) — soft404 →
//      null when no outcomes are persisted for that (regime, dimension), so the
//      regime playbook simply renders nothing (no error surfaced).
export async function getRegimeOutcomes(
  regime: string,
  dimension = "sector",
  region = "us",
): Promise<import("./types").RegimeOutcomes | null> {
  return fetchJson<import("./types").RegimeOutcomes | null>(
    `/engines/macro-regime-outcomes?regime=${encodeURIComponent(regime)}` +
      `&dimension=${encodeURIComponent(dimension)}` +
      `&region=${encodeURIComponent(region)}`,
    undefined,
    { directBackend: true, soft404: true, timeoutMs: 10_000 },
  );
}

// (2) Capture a top-down allocation conviction (deploy new capital across N
//     names) as ONE authoring act → N examined_conviction rows that count
//     toward ACC. Authed, NOT Pro-gated (user's own data). `reason` is required
//     (the "because →") — the server 400s on an empty reason or empty items.
export async function recordAllocationConviction(
  body: import("./types").AllocationConvictionBody,
): Promise<{ ok: boolean; batch_id?: string; symbols?: string[]; count?: number; error?: string }> {
  return fetchJson(
    "/engines/examined-conviction/allocation",
    { method: "POST", body: JSON.stringify(body) },
    { directBackend: true, timeoutMs: 10_000 },
  );
}

// (3) Run the agentic `run_research_plan` flagship directly (NOT via chat) for
//     the Macro Desk Track B builder. POST /engines/tools/execute — Pro-gated
//     at the route (require_pro_via_key_or_jwt → HTTP 403 for non-Pro JWT, demo
//     JWTs pass). The result shape is `ResearchPlanResult` (allocation, phasing,
//     steps, candidates, portfolio-fit). A non-Pro 403 is swallowed by fetchJson
//     (the `__PLAN_LIMIT__` sentinel → null); we translate null into a `gated`
//     result so the UI shows the show-don't-hide upgrade nudge, never an error.
export type RunResearchPlanParams = {
  screen_query: string;
  amount_usd?: number;
  top_n?: number;
  phased?: boolean;
  objective?: string;
};

export async function runResearchPlan(
  params: RunResearchPlanParams,
): Promise<import("@/components/chat/ResearchPlanCard").ResearchPlanResult> {
  try {
    const res = await fetchJson<import("@/components/chat/ResearchPlanCard").ResearchPlanResult | null>(
      "/engines/tools/execute",
      {
        method: "POST",
        body: JSON.stringify({ tool: "run_research_plan", params }),
      },
      { directBackend: true, timeoutMs: 120_000 },
    );
    // null = the Pro gate fired (403 → __PLAN_LIMIT__ sentinel → null) OR a soft
    // empty. Surface it as a gated preview, not an error or a blank card.
    if (res == null) {
      return {
        ok: true,
        gated: true,
        upgrade_feature: "agentic_research_plan",
        user_message:
          "Building a full deployment plan — screen, deep-dive each name, and a phased allocation — is a Pro feature.",
      };
    }
    return res;
  } catch (e) {
    return {
      ok: false,
      user_message:
        e instanceof Error
          ? e.message
          : "I couldn't build a deployment plan just now — try again in a moment.",
    };
  }
}

// ── News events (Macro tab event strip + symbol-page timeline) ────────

export async function fetchMacroNewsStream(
  region: string = "US",
  hours: number = 72,
  severityMin: "high" | "severe" = "high",
) {
  const params = new URLSearchParams({
    region,
    hours: String(hours),
    severity_min: severityMin,
  });
  return fetchJson<import("./types").NewsEventStream>(
    `/engines/news/macro-stream?${params.toString()}`,
  );
}

export async function fetchSymbolNewsEvents(
  symbol: string,
  hours: number = 168,
  severityMin: "low" | "medium" | "high" | "severe" = "medium",
) {
  const params = new URLSearchParams({
    symbol,
    hours: String(hours),
    severity_min: severityMin,
  });
  return fetchJson<import("./types").NewsEventStream>(
    `/engines/news/events?${params.toString()}`,
  );
}

// Regional flow proxy — cross-region ETF relative-strength snapshot.
export async function fetchRegionalFlow() {
  return fetchJson<import("./types").RegionalFlowSnapshot>(
    `/engines/macro/regional-flow`,
  );
}

// Symbol resolver — backs the SymbolSearchInput type-ahead.
export async function searchSymbols(q: string, limit: number = 8) {
  const params = new URLSearchParams({ q, limit: String(limit) });
  return fetchJson<import("./types").SymbolSearchResponse>(
    `/engines/symbols/search?${params.toString()}`,
  );
}

// Policy stance — recent central-bank speeches with hawkish/dovish scores.
export async function fetchPolicyStance(
  region?: "US" | "EU" | "GB" | "JP" | "CN",
  lookbackDays: number = 30,
  limit: number = 20,
) {
  const params = new URLSearchParams({
    lookback_days: String(lookbackDays),
    limit: String(limit),
  });
  if (region) params.set("region", region);
  return fetchJson<import("./types").PolicyStanceSnapshot>(
    `/engines/macro/policy-stance?${params.toString()}`,
  );
}

// Phase J2 — past earnings events for the price-chart event-dot overlay.
// Hits the existing `/engines/earnings/{symbol}/history` route which
// returns up to 20 rows from the `earnings_events` table with
// report_date + actual_json. Caller derives beat/miss/in_line client-side.
export async function fetchEarningsHistory(symbol: string) {
  return fetchJson<any[]>(
    `/engines/earnings/${encodeURIComponent(symbol)}/history`,
  );
}

export async function ideasToday(limit = 10, region?: string | null) {
  const qs = new URLSearchParams();
  qs.set("limit", String(limit));
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<IdeasTodayResponse>(`/engines/ideas/today${suffix}`);
}

export async function opportunities(limit = 20, region?: string | null) {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (region) qs.set("region", region);
  return fetchJson<import("./types").OpportunitiesResponse>(`/engines/opportunities?${qs}`);
}

export async function ideasDiscover(
  limit = 24,
  region?: string | null,
  channel?: string | null,
  refresh = false,
) {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (region) qs.set("region", region);
  if (channel) qs.set("channel", channel);
  if (refresh) qs.set("refresh", "true");
  return fetchJson<import("./types").IdeaDiscoveryResponse>(`/engines/ideas/discover?${qs.toString()}`);
}

export async function explainIdeaCandidate(symbol: string, region?: string | null) {
  const qs = new URLSearchParams();
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<{ ok: boolean; symbol?: string; idea?: import("./types").IdeaCandidate; explanation?: any; reason?: string; error?: string }>(
    `/engines/ideas/${encodeURIComponent(symbol)}/explain${suffix}`,
  );
}

export async function recordIdeaFeedback(payload: {
  symbol: string;
  action: "saved" | "dismissed" | "deep_dive_requested" | "not_relevant" | "opened";
  region?: string | null;
  channel?: string | null;
  run_id?: string | null;
  context?: Record<string, unknown> | null;
}) {
  return fetchJson<{ ok: boolean; stored?: boolean; symbol?: string; action?: string; error?: string }>(
    "/engines/ideas/feedback",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function promoteIdea(symbol: string, payload: {
  region?: string | null;
  run_id?: string | null;
} = {}) {
  return fetchJson<{ ok: boolean; symbol?: string; next?: string; promotion_path?: string; feedback?: any }>(
    `/engines/ideas/${encodeURIComponent(symbol)}/promote`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function analystChanges(limit = 10, region?: string | null) {
  const qs = new URLSearchParams();
  qs.set("limit", String(limit));
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<{ run_ts: string | null; previous_run_ts: string | null; changes: any[] }>(`/engines/analyst/changes${suffix}`);
}

export async function getAnalystConfig() {
  return fetchJson<AnalystConfigResponse>("/engines/analyst/config");
}

export async function updateAnalystConfig(config: Partial<AnalystConfig>) {
  return fetchJson<{ ok: boolean; config: AnalystConfig }>("/engines/analyst/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(config),
  });
}

export async function getRunState(runId: string) {
  return fetchJson<any>(`/engines/runs/${encodeURIComponent(runId)}`);
}

/* User Research Factory */
export async function userStrategyPlan(
  payload: {
    goalsText?: string | null;
    goalsJson?: Record<string, any> | null;
    constraintsJson?: Record<string, any> | null;
    riskProfile?: string | null;
    horizonYears?: number | null;
    liquidityNeed?: string | null;
    taxProfile?: string | null;
    useLlm?: boolean;
  },
  region?: string | null
) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<{ ok: boolean; message: string; run_id: string; run_status: string }>(
    `/engines/user/strategy/plan${qs}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        goals_text: payload.goalsText ?? null,
        goals_json: payload.goalsJson ?? null,
        constraints_json: payload.constraintsJson ?? null,
        risk_profile: payload.riskProfile ?? null,
        horizon_years: payload.horizonYears ?? null,
        liquidity_need: payload.liquidityNeed ?? null,
        tax_profile: payload.taxProfile ?? null,
        use_llm: payload.useLlm !== false,
      }),
    }
  );
}

export async function userStrategyLatest(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<UserStrategyResponse>(`/engines/user/strategy/latest${qs}`);
}

export async function userAnalystRun(
  payload: {
    candidateLimit?: number | null;
    recommendationLimit?: number | null;
    runGate?: boolean;
  } = {},
  region?: string | null
) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<{ ok: boolean; message: string; run_id: string; run_status: string }>(
    `/engines/user/analyst/run${qs}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        candidate_limit: payload.candidateLimit ?? 120,
        recommendation_limit: payload.recommendationLimit ?? 12,
        run_gate: payload.runGate !== false,
      }),
    }
  );
}

export async function userRecommendationsLatest(
  payload: { limit?: number; status?: string | null; region?: string | null; runId?: string | null } = {}
) {
  const qs = new URLSearchParams();
  qs.set("limit", String(payload.limit ?? 20));
  if (payload.status) qs.set("status", payload.status);
  if (payload.region) qs.set("region", payload.region);
  if (payload.runId) qs.set("run_id", payload.runId);
  return fetchJson<UserRecommendationsResponse>(`/engines/user/recommendations/latest?${qs.toString()}`);
}

export async function userCandidatesLatest(
  payload: { runId?: string | null; limit?: number; region?: string | null } = {}
) {
  const qs = new URLSearchParams();
  qs.set("limit", String(payload.limit ?? 60));
  if (payload.runId) qs.set("run_id", payload.runId);
  if (payload.region) qs.set("region", payload.region);
  return fetchJson<UserCandidatesResponse>(`/engines/user/candidates/latest?${qs.toString()}`);
}

export async function submitRecommendationFeedback(
  payload: {
    verdict: "agree" | "disagree" | "not_sure";
    recommendationId?: string | null;
    runId?: string | null;
    symbol?: string | null;
    reasonTags?: string[] | null;
    note?: string | null;
    contextJson?: Record<string, any> | null;
  },
  region?: string | null
) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<RecommendationFeedbackResponse>(`/engines/user/recommendations/feedback${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      verdict: payload.verdict,
      recommendation_id: payload.recommendationId ?? null,
      run_id: payload.runId ?? null,
      symbol: payload.symbol ?? null,
      reason_tags: payload.reasonTags ?? [],
      note: payload.note ?? null,
      context_json: payload.contextJson ?? {},
    }),
  });
}

export async function recommendationFeedbackLatest(
  payload: { runId?: string | null; limit?: number; region?: string | null } = {}
) {
  const qs = new URLSearchParams();
  qs.set("limit", String(payload.limit ?? 100));
  if (payload.runId) qs.set("run_id", payload.runId);
  if (payload.region) qs.set("region", payload.region);
  return fetchJson<RecommendationFeedbackLatestResponse>(
    `/engines/user/recommendations/feedback/latest?${qs.toString()}`
  );
}

/* Advisor */
export async function advisorAsk(question: string, sessionId?: string | null) {
  return fetchJson<AdvisorResponse>("/advisor/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, session_id: sessionId ?? null }),
  }, { timeoutMs: ADVISOR_FETCH_TIMEOUT_MS });
}

// Advisor sets screener config (stateful)
export async function advisorSetScreener(prompt: string) {
  return fetchJson<SetScreenerResponse>("/advisor/set-screener", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
  });
}

/* Consumer Analyst Agent (user-scoped) */
export async function createAnalystAgentSession(payload: {
  objective: string;
  strategyNote?: string | null;
  riskProfile?: string | null;
  region?: string | null;
}) {
  return fetchJson<{ ok: boolean; session: AnalystAgentSession; artifact: AnalystAgentArtifact }>(
    "/engines/analyst-agent/session",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        objective: payload.objective,
        strategy_note: payload.strategyNote ?? null,
        risk_profile: payload.riskProfile ?? null,
        region: payload.region ?? null,
      }),
    }
  );
}

export async function postAnalystAgentMessage(sessionId: string, message: string) {
  return fetchJson<{ ok: boolean; session: AnalystAgentSession }>(
    `/engines/analyst-agent/session/${encodeURIComponent(sessionId)}/message`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    }
  );
}

export async function generateAnalystAgentArtifact(
  sessionId: string,
  payload: { forceNewVersion?: boolean; useLlm?: boolean } = {}
) {
  return fetchJson<{ ok: boolean; artifact: AnalystAgentArtifact }>(
    `/engines/analyst-agent/session/${encodeURIComponent(sessionId)}/artifact`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        force_new_version: !!payload.forceNewVersion,
        use_llm: payload.useLlm !== false,
      }),
    }
  );
}

export async function runAnalystAgent(
  sessionId: string,
  payload: { artifactId?: string | null; region?: string | null } = {}
) {
  return fetchJson<{ ok: boolean; message: string; run_id: string; run_status: string; session_id: string; artifact_id?: string | null }>(
    `/engines/analyst-agent/session/${encodeURIComponent(sessionId)}/run`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        artifact_id: payload.artifactId ?? null,
        region: payload.region ?? null,
      }),
    }
  );
}

/* Portfolio */
export async function portfolioStrategy(region?: string) {
  const cacheKey = `strategy-${region || "us"}`;
  const cached = getCached<any>(cacheKey);
  if (cached) return cached;
  const qs = region ? `?region=${region}` : "";
  const result = await fetchJson<{
    ok: boolean;
    diagnosis: Record<string, unknown>;
    target_weights: { symbol: string; current_weight_pct: number; target_weight_pct: number; delta_pct: number; conviction: number; sector: string }[];
    trades: { symbol: string; action: string; current_weight_pct: number; target_weight_pct: number; delta_pct: number; dollar_amount: number; reason: string; sector: string }[];
    impact: { current_hhi: number; estimated_hhi_after: number; capital_freed: number; new_positions: number; gaps_filled: string[] };
    regime: { regime: string; exposure: string; reason: string; hedge?: string }[];
    coverage: { used: number; cap: number };
  }>(`/portfolio/strategy${qs}`, undefined, { timeoutMs: 90_000, directBackend: true });
  setCache(cacheKey, result);
  return result;
}

export async function portfolioCoverage(region?: string) {
  const qs = region ? `?region=${region}` : "";
  return fetchJson<{
    ok: boolean;
    holdings: { symbol: string; weight: number; slot_type: string }[];
    opportunities: { symbol: string; gap_reason: string; slot_type: string }[];
    cap: number;
    used: number;
    remaining: number;
    overflow_holdings: number;
  }>(`/portfolio/coverage${qs}`);
}

export async function portfolioMetrics(
  window: PortfolioMetricsResponse["window"] = "year",
  accountId?: string | null,
  region?: string | null
) {
  const qs = new URLSearchParams();
  qs.set("window", window);
  if (accountId) qs.set("account_id", accountId);
  if (region) qs.set("region", region);
  const cacheKey = `metrics-${window}-${region || ""}-${accountId || ""}`;
  const cached = getCached<PortfolioMetricsResponse>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<PortfolioMetricsResponse>(`/portfolio/metrics?${qs.toString()}`, undefined, { directBackend: true, timeoutMs: 45_000 });
  if (result) setCache(cacheKey, result);
  return result;
}

export async function portfolioPositions(accountId?: string | null, region?: string | null) {
  const q = new URLSearchParams();
  if (accountId) q.set("account_id", accountId);
  if (region) q.set("region", region);
  const qs = q.toString() ? `?${q.toString()}` : "";
  const cacheKey = `positions-${region || ""}-${accountId || ""}`;
  const cached = getCached<PortfolioPositionsResponse>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<PortfolioPositionsResponse>(`/portfolio/positions${qs}`, undefined, { directBackend: true, timeoutMs: 30_000 });
  if (result) setCache(cacheKey, result);
  return result;
}

export async function portfolioImportCsv(file: File, accountId?: string | null, mode?: string, accountType?: string | null) {
  const q = new URLSearchParams();
  if (accountId) q.set("account_id", accountId);
  if (mode) q.set("mode", mode);
  if (accountType) q.set("account_type", accountType);
  const qs = q.toString() ? `?${q.toString()}` : "";
  const form = new FormData();
  form.append("file", file);
  const result = await fetchJson<{
    ok: boolean;
    imported?: number;
    mode?: string;
    skipped?: string[];
    errors?: string[];
    warnings?: string[];
    format?: string;
    rows_upserted?: number;
    rows_inserted?: number;
    error?: string;
  }>(
    `/portfolio/import-csv${qs}`,
    {
      method: "POST",
      body: form,
    },
    { directBackend: true, timeoutMs: 120_000 },
  );
  clearApiCache();
  return result;
}

export async function setAccountType(accountId: string, accountType: string) {
  return fetchJson<{ ok: boolean; account_id: string; account_type: string }>(
    "/portfolio/account-type",
    { method: "PUT", body: JSON.stringify({ account_id: accountId, account_type: accountType }) },
    { directBackend: true },
  );
}

export async function portfolioExtractScreenshot(file: File): Promise<{
  ok: boolean;
  format?: "positions" | "transactions";
  rows?: any[];
  row_count?: number;
  error?: string;
}> {
  const form = new FormData();
  form.append("file", file);
  return fetchJson<any>(
    "/portfolio/extract-screenshot",
    { method: "POST", body: form },
    { directBackend: true, timeoutMs: 60_000 },
  );
}

export async function addPosition(symbol: string, qty: number, avgCost: number, accountId?: string) {
  const q = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const result = await fetchJson(`/portfolio/positions${q}`, {
    method: "POST",
    body: JSON.stringify({ symbol, qty, avg_cost: avgCost }),
  }, { directBackend: true });
  clearApiCache();
  return result;
}

export async function updatePosition(
  symbol: string,
  // Phase 7.33 — purchase_date is optional; null clears it, string
  // sets it (YYYY-MM-DD), omission leaves it untouched.
  updates: { qty?: number; avg_cost?: number; purchase_date?: string | null },
  accountId?: string,
) {
  const q = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const result = await fetchJson(`/portfolio/positions/${encodeURIComponent(symbol)}${q}`, {
    method: "PATCH",
    body: JSON.stringify(updates),
  }, { directBackend: true });
  clearApiCache();
  return result;
}

export async function deletePosition(symbol: string, accountId?: string) {
  const q = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const result = await fetchJson(`/portfolio/positions/${encodeURIComponent(symbol)}${q}`, {
    method: "DELETE",
  }, { directBackend: true });
  clearApiCache();
  return result;
}

export async function exportPortfolioCsv(accountId?: string) {
  const q = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const { data: { session } } = await supabase.auth.getSession();
  const headers: Record<string, string> = {};
  if (session?.access_token) headers["Authorization"] = `Bearer ${session.access_token}`;
  const res = await fetch(`${STREAM_BASE}/portfolio/export-csv${q}`, { headers });
  if (!res.ok) throw new Error(`Export failed: ${res.status}`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "portfolio.csv";
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * Export a symbol's investment memo (the "save to your world" file bridge).
 * format "md" downloads a Markdown file; "pdf" opens a print-ready HTML doc
 * in a new tab that auto-triggers the browser print dialog (Save as PDF).
 * Pro-gated server-side — throws { status: 403 } for Starter, { status: 404 }
 * when there's no analysis yet, so the caller can show the right nudge.
 */
export type DocImportResult = {
  ok: boolean;
  format?: string;
  kind?: "table" | "prose";
  char_count?: number;
  truncated?: boolean;
  text?: string;
  preview?: string;
  error?: string;
};

/**
 * M2.1 — upload a file (.csv/.xlsx/.pdf/.md/.txt) to be parsed into text for use
 * as advisor chat context. Throws { status:403 } for Starter (Pro-gated) so the
 * caller can show the upgrade nudge.
 */
export async function importDocumentContext(file: File): Promise<DocImportResult> {
  const { data: { session } } = await supabase.auth.getSession();
  const demoToken = activeDemoToken();
  const bearer = session?.access_token ?? demoToken;
  const headers: Record<string, string> = {};
  if (bearer) headers["Authorization"] = `Bearer ${bearer}`;
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${STREAM_BASE}/advisor/import-document`, { method: "POST", headers, body: form });
  if (!res.ok) {
    const err = new Error(`Document import failed: ${res.status}`) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json();
}

/**
 * Generic authenticated file download — the single source of truth for every
 * "save to your world" export button. Resolves the Supabase session (or a demo
 * token), fetches with the bearer header, and either downloads the blob as a
 * file or opens it in a new tab (print/view). Preserves `err.status` so callers
 * can show the 403 (Pro) / 404 (no analysis) nudges.
 */
export async function downloadFile(
  path: string,
  opts: { filename?: string; openInTab?: boolean; query?: string; body?: unknown } = {},
): Promise<void> {
  const { data: { session } } = await supabase.auth.getSession();
  const headers: Record<string, string> = {};
  if (session?.access_token) {
    headers["Authorization"] = `Bearer ${session.access_token}`;
  } else {
    try {
      const dt = activeDemoToken();
      if (dt) headers["Authorization"] = `Bearer ${dt}`;
    } catch { /* localStorage blocked */ }
  }
  const url0 = `${STREAM_BASE}${path}${opts.query ? `?${opts.query}` : ""}`;
  const init: RequestInit = { headers };
  if (opts.body !== undefined) {
    init.method = "POST";
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch(url0, init);
  if (!res.ok) {
    const err = new Error(`Download failed: ${res.status}`) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  if (opts.openInTab) {
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } else {
    const a = document.createElement("a");
    a.href = url;
    a.download = opts.filename || "download";
    a.click();
    URL.revokeObjectURL(url);
  }
}

export async function exportMemo(symbol: string, format: "md" | "pdf" | "xlsx" = "md") {
  const sym = symbol.trim().toUpperCase();
  const base = `/engines/export/memo/${encodeURIComponent(sym)}`;
  if (format === "pdf") {
    // Print-ready HTML in a new tab; it auto-invokes window.print().
    return downloadFile(base, { query: "format=html&print=1", openInTab: true });
  }
  if (format === "xlsx") {
    return downloadFile(base, { query: "format=xlsx", filename: `${sym}-model.xlsx` });
  }
  return downloadFile(base, { query: "format=md", filename: `${sym}-memo.md` });
}

/** Download the FULL Damodaran-style valuation model as a multi-sheet .xlsx
 * (year-by-year DCF, WACC build-up, terminal value, scenarios, sensitivity).
 * `formulas` requests the live-formula (editable-in-Excel) variant. Gated by
 * MODEL_XLSX_EXPORT_ENABLED on the backend (404 until enabled). */
/** Download the policy statement as a document — the form that survives
 *  leaving Dawo. The on-screen version is rendered natively; this is the file
 *  you keep, re-read in two years, or hand to whoever has to decide for you. */
export async function exportPolicyStatement(planId: number, version: number) {
  return downloadFile(`/transition/plans/${planId}/ips/document`, {
    query: "download=1",
    filename: `investment-policy-v${version}.md`,
  });
}

export async function exportFullModel(symbol: string, formulas = false) {
  const sym = symbol.trim().toUpperCase();
  return downloadFile(`/engines/export/model/${encodeURIComponent(sym)}`, {
    query: `formulas=${formulas ? 1 : 0}`,
    filename: `${sym}-model-full.xlsx`,
  });
}

/**
 * Round-trip: upload the edited model workbook (the user changed the Inputs
 * sheet in Excel) → Dawo parses their assumptions, reprices via the anchored
 * re-blend, and returns the `compare_my_assumptions` diff (ModelDiffCard shape).
 */
export async function importModel(symbol: string, file: File) {
  const sym = symbol.trim().toUpperCase();
  const { data: { session } } = await supabase.auth.getSession();
  const demoToken = activeDemoToken();
  const bearer = session?.access_token ?? demoToken;
  const headers: Record<string, string> = {};
  if (bearer) headers["Authorization"] = `Bearer ${bearer}`;
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${STREAM_BASE}/engines/import/model/${encodeURIComponent(sym)}`, {
    method: "POST", headers, body: form,
  });
  if (!res.ok) {
    const err = new Error(`Model import failed: ${res.status}`) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json();
}

/** GDPR / data-portability: download the user's full data bundle as JSON. */
export async function downloadMyData() {
  const today = new Date().toISOString().slice(0, 10);
  return downloadFile("/auth/data-export", { filename: `dawo-export-${today}.json` });
}

/** Download a "your model vs Dawo" comparison (the file back from the round-trip). */
export async function exportComparison(result: unknown) {
  const sym = String((result as { symbol?: string })?.symbol || "model").toUpperCase();
  return downloadFile("/engines/export/comparison", { body: result, filename: `${sym}-model-comparison.md` });
}

/** Download an agentic research plan as a Markdown memo (so it doesn't vanish with the chat). */
export async function exportResearchPlan(result: unknown) {
  return downloadFile("/engines/export/research-plan", { body: result, filename: "research-plan.md" });
}

/** Download a portfolio-level review as a Markdown memo (the multi-symbol document). */
export async function exportPortfolioMemo(accountId?: string | null) {
  const q = accountId ? `account_id=${encodeURIComponent(accountId)}` : undefined;
  return downloadFile("/engines/export/portfolio-memo", { query: q, filename: "portfolio-review.md" });
}

export async function portfolioPerformance(
  window: string = "year",
  accountId?: string | null,
  region?: string | null,
  benchmarks: string[] = ["SPY"],
  { includeSummary = false }: { includeSummary?: boolean } = {},
) {
  const q = new URLSearchParams();
  q.set("window", window);
  if (accountId) q.set("account_id", accountId);
  if (region) q.set("region", region);
  if (benchmarks.length) q.set("benchmarks", benchmarks.join(","));
  if (!includeSummary) q.set("include_summary", "false");
  return fetchJson<import("./types").PortfolioPerfResponse>(`/portfolio/performance?${q.toString()}`, undefined, { directBackend: true, timeoutMs: 30_000 });
}

export type AccountType = "taxable" | "traditional_ira" | "roth_ira" | "401k" | "403b" | "hsa" | "529" | "trust" | "joint" | "custodial" | "isa" | "sipp" | "lisa" | "gia" | "pea" | "tax_deferred_intl" | "tax_free_intl" | "other";
export type AccountInfo = { account_id: string; client_name?: string; portfolio_type?: string; account_type?: AccountType; status?: string; notes?: string; created_at?: string };

export async function portfolioAccounts() {
  return fetchJson<{ ok: boolean; accounts: AccountInfo[] }>("/portfolio/accounts", undefined, { directBackend: true });
}

export async function createPortfolioAccount(name: string, accountType: AccountType = "taxable") {
  return fetchJson<{ ok: boolean; account_id: string; name: string; account_type: string }>(
    "/portfolio/accounts",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, account_type: accountType }) },
    { directBackend: true },
  );
}

export async function updatePortfolioAccount(accountId: string, updates: { name?: string; account_type?: AccountType }) {
  return fetchJson<{ ok: boolean; account_id: string }>(
    `/portfolio/accounts/${encodeURIComponent(accountId)}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(updates) },
    { directBackend: true },
  );
}

export async function portfolioDeleteAccount(accountId: string) {
  const result = await fetchJson<{ ok: boolean; account_id: string; positions_deleted: number; lots_deleted: number }>(
    `/portfolio/accounts/${encodeURIComponent(accountId)}`,
    { method: "DELETE" },
  );
  clearApiCache();
  return result;
}

export async function portfolioListLots(accountId?: string | null) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return fetchJson<import("./types").PortfolioLotsResponse>(`/portfolio/lots${qs}`);
}

export async function portfolioAddLot(
  lot: { symbol: string; action: string; qty: number; price: number; trade_date: string; notes?: string },
  accountId?: string | null,
) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const result = await fetchJson<{ ok: boolean; lot_id: string; symbol: string; net_qty: number }>(
    `/portfolio/lots${qs}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(lot) },
  );
  clearApiCache();
  return result;
}

export async function portfolioDeleteLot(lotId: string, accountId?: string | null) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const result = await fetchJson<{ ok: boolean; lot_id: string; deleted: boolean }>(
    `/portfolio/lots/${encodeURIComponent(lotId)}${qs}`,
    { method: "DELETE" },
  );
  clearApiCache();
  return result;
}

/* Equity grants (RSU / option / ESPP) — unvested-concentration awareness. */
export interface EquityGrant {
  id?: number;
  symbol: string;
  grant_type: string;            // 'rsu' | 'option' | 'espp'
  total_shares: number;
  vested_shares: number;
  grant_date?: string | null;
  vest_end_date?: string | null;
  strike_price?: number | null;
  account_id?: string | null;
  notes?: string | null;
}

export async function getEquityGrants(accountId?: string | null) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return fetchJson<{ ok: boolean; count: number; grants: EquityGrant[] }>(
    `/portfolio/grants${qs}`, undefined, { directBackend: true },
  );
}

export async function upsertEquityGrant(grant: EquityGrant) {
  return fetchJson<{ ok: boolean; grant: EquityGrant }>(
    `/portfolio/grants`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(grant) },
    { directBackend: true },
  );
}

export async function deleteEquityGrant(id: number) {
  return fetchJson<{ ok: boolean }>(
    `/portfolio/grants/${id}`, { method: "DELETE" }, { directBackend: true },
  );
}

/* Conviction-history timeline — how Dawo's verdict + conviction evolved. */
export interface ConvictionPoint {
  run_ts: string;
  view: string | null;
  conviction: number | null;
  upside_pct: number | null;
  change: {
    view_prev: string | null;
    view_now: string | null;
    conviction_delta: number | null;
    view_changed: boolean;
  } | null;
  trigger_reason: string | null;
}

export async function getConvictionHistory(symbol: string, limit = 12) {
  return fetchJson<{ symbol: string; count: number; points: ConvictionPoint[] }>(
    `/engines/analyst/history/${encodeURIComponent(symbol)}?limit=${limit}`,
    undefined, { directBackend: true },
  );
}

/* Post-earnings recap — actual vs estimate + Dawo's pre-earnings view. */
export interface EarningsRecap {
  symbol: string;
  reported_at: string;
  actual_eps: number | null;
  estimated_eps: number | null;
  surprise_pct: number | null;
  surprise_dir: string | null;   // 'beat' | 'miss' | 'in_line'
  pre_view: string | null;
  pre_conviction: number | null;
  now_view: string | null;
  now_conviction: number | null;
  view_changed: boolean;
  guidance_band: string | null;
  guidance_reliability: number | null;
  guidance_streak: string | null;
}

export async function getEarningsRecap(symbol: string) {
  return fetchJson<{ recap: EarningsRecap | null }>(
    `/engines/earnings/recap/${encodeURIComponent(symbol)}`,
    undefined, { directBackend: true },
  );
}

/* Head-to-head compare (the #compare/A,B route) — drives compare_symbols. */
export async function compareSymbols(
  symbols: string[], dimensions?: string[], region?: string,
) {
  const qs = new URLSearchParams({ symbols: symbols.join(",") });
  if (dimensions && dimensions.length) qs.set("dimensions", dimensions.join(","));
  if (region) qs.set("region", region);
  return fetchJson<import("@/components/chat/CompareResultCard").CompareResult>(
    `/engines/compare?${qs.toString()}`,
    undefined, { directBackend: true, timeoutMs: 95_000 },
  );
}

export async function portfolioChat(
  query: string,
  accountId?: string | null,
  window: string = "year",
  region?: string | null,
) {
  return fetchJson<import("./types").PortfolioChatResponse>(
    "/portfolio/chat",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, account_id: accountId, window, region }),
    },
  );
}

/* Single-stock detail */
// 2026-05-15 — default window bumped from "year" to "5y" so the chart's
// 5Y range button actually has data to render. The hero chart filters
// client-side using the same series for all ranges (1M/3M/6M/1Y/5Y), so
// fetching the widest window once gives every shorter range for free.
// Payload size: ~1850 daily closes × ~30 bytes ≈ ~55 KB JSON — fine.
export async function stockPriceHistory(symbol: string, window = "5y", region?: string | null) {
  const qs = new URLSearchParams({ symbol, window });
  if (region) qs.set("region", region);
  return fetchJson<import("./types").StockPriceHistoryResponse>(`/engines/stock/price-history?${qs.toString()}`);
}

// Dated chart-annotation events for a symbol. Mirrors stockPriceHistory's
// window (default "5y") so event dates line up with the client-filtered
// price series. The chart degrades gracefully to no markers when this
// returns an empty list (older rows / sparse data / endpoint disabled).
export async function stockEvents(symbol: string, window = "5y", region?: string | null) {
  const qs = new URLSearchParams({ symbol, window });
  if (region) qs.set("region", region);
  return fetchJson<import("./types").SymbolEventsResponse>(`/engines/stock/events?${qs.toString()}`);
}

// Market-adjusted move attribution for the chart: which event drove each move,
// how each event's price reacted (or didn't), and which moves just tracked the
// market. Used to enrich the existing event tooltips.
export async function stockChartNarrative(symbol: string, window = "5y", region?: string | null) {
  const qs = new URLSearchParams({ symbol, window });
  if (region) qs.set("region", region);
  return fetchJson<import("./types").ChartNarrativeResponse>(`/engines/stock/chart-narrative?${qs.toString()}`);
}

export async function stockChat(symbol: string, query: string, window = "year", region?: string | null) {
  return fetchJson<import("./types").StockChatResponse>("/engines/stock/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol, query, window, region }),
  });
}

/* Watchlist */
export async function watchlistGetSymbols(region?: string | null) {
  const q = new URLSearchParams();
  if (region) q.set("region", region);
  const qs = q.toString() ? `?${q}` : "";
  return fetchJson<import("./types").WatchlistSymbolsResponse>(`/portfolio/watchlist/symbols${qs}`);
}

export async function watchlistGet(region?: string | null) {
  const q = new URLSearchParams();
  if (region) q.set("region", region);
  const qs = q.toString() ? `?${q}` : "";
  return fetchJson<import("./types").WatchlistResponse>(`/portfolio/watchlist${qs}`);
}

export async function watchlistAdd(symbol: string, notes?: string | null, region?: string | null) {
  return fetchJson<{ ok: boolean; symbol: string; already_exists: boolean }>(
    "/portfolio/watchlist",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol, notes: notes ?? null, region: region ?? "us" }),
    },
  );
}

export async function watchlistRemove(symbol: string, region?: string | null) {
  const q = new URLSearchParams();
  if (region) q.set("region", region);
  const qs = q.toString() ? `?${q}` : "";
  return fetchJson<{ ok: boolean; deleted: boolean }>(
    `/portfolio/watchlist/${encodeURIComponent(symbol)}${qs}`,
    { method: "DELETE" },
  );
}

/* Broker integrations */
export async function brokerConnections() {
  return fetchJson<import("./types").BrokerConnectionsResponse>("/portfolio/brokers/connections");
}

export async function plaidCreateLinkToken() {
  return fetchJson<{ link_token: string }>("/portfolio/brokers/plaid/link-token", { method: "POST" });
}

export async function plaidExchangeToken(publicToken: string, metadata?: Record<string, any> | null, accountId?: string | null) {
  return fetchJson<{ ok: boolean; connections_created: number }>(
    "/portfolio/brokers/plaid/exchange",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ public_token: publicToken, metadata: metadata ?? null, account_id: accountId ?? null }),
    }
  );
}

export async function schwabGetAuthUrl(accountId?: string | null) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return fetchJson<{ auth_url: string; state: string }>(`/portfolio/brokers/schwab/auth-url${qs}`);
}

export async function schwabCallback(code: string, state: string) {
  return fetchJson<{ ok: boolean; connections_created: number }>(
    "/portfolio/brokers/schwab/callback",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, state }),
    }
  );
}

export async function snaptradeConnectUrl(accountId?: string | null) {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return fetchJson<{ redirect_url: string; state: string }>(
    `/portfolio/brokers/snaptrade/connect-url${qs}`,
    { method: "POST" }
  );
}

export async function snaptradeCallback(authorizationId: string) {
  return fetchJson<{ ok: boolean; connections_created: number; status?: string }>(
    "/portfolio/brokers/snaptrade/callback",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ authorization_id: authorizationId }),
    }
  );
}

export async function snaptradeResolvePending() {
  return fetchJson<{ ok: boolean; connections_created: number; status: string }>(
    "/portfolio/brokers/snaptrade/resolve-pending",
    { method: "POST" }
  );
}

/* ── Contact form (public, no auth) ── */
export async function submitContact(body: { name: string; email: string; message: string }) {
  return fetchJsonNoAuth<{ ok: boolean; error?: string }>("/feedback/contact", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/* ── Subscription management ── */
export async function cancelSubscription() {
  return fetchJson<{ ok: boolean; cancel_at?: string }>("/billing/cancel", { method: "POST" });
}

export async function deleteAccount(confirmation: string) {
  return fetchJson<{ ok: boolean; tables_cleaned?: number }>("/auth/delete-account", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmation }),
  });
}

// ── Per-user API keys (MCP / CLI — Pro). JWT-authed; create returns plaintext once.
export type ApiKeyItem = {
  key_id: string; prefix: string; name: string | null;
  created_at: string | null; last_used_at: string | null; revoked: boolean;
};
export async function listApiKeys() {
  return fetchJson<{ ok: boolean; keys: ApiKeyItem[] }>("/auth/api-keys");
}
export async function createApiKey(name?: string) {
  return fetchJson<{ ok: boolean; key_id?: string; plaintext?: string; prefix?: string; name?: string; error?: string }>(
    "/auth/api-keys",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) },
  );
}
export async function revokeApiKey(keyId: string) {
  return fetchJson<{ ok: boolean; revoked?: boolean }>(
    `/auth/api-keys/${encodeURIComponent(keyId)}`, { method: "DELETE" },
  );
}

export async function syncBrokerConnection(connectionId: string) {
  return fetchJson<{ ok: boolean; positions_synced: number; lots_inserted: number }>(
    `/portfolio/brokers/${encodeURIComponent(connectionId)}/sync`,
    { method: "POST" }
  );
}

export async function deleteBrokerConnection(connectionId: string) {
  return fetchJson<{ ok: boolean; deleted: string }>(
    `/portfolio/brokers/${encodeURIComponent(connectionId)}`,
    { method: "DELETE" }
  );
}

/* Stock comps + monitoring */
export async function stockComps(symbol: string, region?: string | null) {
  const qs = new URLSearchParams({ symbol });
  if (region) qs.set("region", region);
  return fetchJson<import("./types").StockCompsResponse>(`/engines/stock/comps?${qs.toString()}`);
}

export async function monitoringSummary(region?: string | null) {
  const qs = new URLSearchParams();
  if (region) qs.set("region", region);
  const q = qs.toString() ? `?${qs}` : "";
  return fetchJson<import("./types").MonitoringSummaryResponse>(`/engines/monitoring/summary${q}`);
}

export async function listRuns(limit = 25) {
  return fetchJson<{ count: number; results: any[] }>(`/engines/runs?limit=${limit}`);
}

export async function opsSummary(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJson<any>(`/engines/ops/summary${qs}`, undefined, { timeoutMs: OPS_SUMMARY_TIMEOUT_MS });
}

// Ops-only service-scope APIs (no Supabase bearer token)
export async function opsHealth() {
  return fetchJsonNoAuth<{ ok: boolean }>("/health");
}

export async function opsListRuns(limit = 25) {
  return fetchJsonOps<{ count: number; results: any[] }>(`/engines/runs?limit=${limit}`);
}

// Phase 7.13 — `opsSummaryService` removed; the /ops page it drove has been
// retired. The founder dashboard at /dashboard uses opsListRuns directly.

export async function opsRunDiscovery(region?: string | null): Promise<EngineRunResponse> {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJsonOps<EngineRunResponse>(`/engines/discovery/run${qs}`, { method: "POST" });
}

export async function opsRunScreener(
  mode?: string | null,
  region?: string | null
): Promise<EngineRunResponse> {
  const qs = new URLSearchParams();
  if (mode) qs.set("mode", mode);
  if (region) qs.set("region", region);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJsonOps<EngineRunResponse>(`/engines/ops/screener/run${suffix}`, { method: "POST" });
}

export async function opsScreenerLatestMeta(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJsonOps<ScreenerLatestMetaResponse>(`/engines/ops/screener/latest-meta${qs}`);
}

export async function opsRunDocLoader(
  limit?: number | null,
  region?: string | null,
  targetRunTs?: string | null,
  mode: "all" | "missing_only" | "as_is" = "all"
): Promise<EngineRunResponse> {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJsonOps<EngineRunResponse>(`/engines/doc-loader/run${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limit: limit ?? null, target_run_ts: targetRunTs ?? null, mode }),
  });
}

export async function opsBackfillEmbeddings(
  batch?: number | null,
  targetRunTs?: string | null
) {
  return fetchJsonOps<{ ok: boolean; message?: string; batch?: number | null; target_run_ts?: string | null }>(
    "/engines/doc-loader/backfill-embeddings",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ batch: batch ?? null, target_run_ts: targetRunTs ?? null }),
    }
  );
}

export async function opsGetDocLoaderConfig() {
  return fetchJsonOps<DocLoaderConfig>("/engines/doc-loader/config");
}

export async function opsUpdateDocLoaderConfig(enabled: boolean) {
  return fetchJsonOps<{ ok: boolean; config: DocLoaderConfig }>("/engines/doc-loader/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
}

export async function opsRunAnalystPipeline(
  payload: {
    topN?: number | null;
    ideasLimit?: number | null;
    docLimit?: number | null;
    targetRunTs?: string | null;
  } = {},
  region?: string | null
) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJsonOps<AnalystPipelineResponse>(`/engines/ops/analyst/run-pipeline${qs}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      top_n: payload.topN ?? null,
      ideas_limit: payload.ideasLimit ?? null,
      doc_limit: payload.docLimit ?? null,
      target_run_ts: payload.targetRunTs ?? null,
    }),
  });
}

// ── Reanalysis manual-gate queue ────────────────────────────────────────────
export type ReanalysisQueueItem = {
  id: number;
  symbol: string;
  region: string;
  source: string;
  triggers: Record<string, unknown>;
  trigger_names: string[];
  status: string;
  detected_at: string | null;
  decided_at: string | null;
  decided_by: string | null;
  model_used: string | null;
  run_id: string | null;
  result: any;
  // Sonnet pre-screen rank/upside — present only on screening-sourced items
  // (source = sonnet_prescreen | new_eligible).
  sonnet_view?: string | null;
  sonnet_conviction?: number | null;
  sonnet_upside_pct?: number | null;
};

export type LlmProvider = "anthropic" | "openai";
export type LlmTier = "deep" | "balanced" | "fast" | "bulk";
export type LlmConfigItem = {
  use_case: string;
  label: string;
  provider: LlmProvider;
  tier: LlmTier;
  model: string;
  source: string;
  key_available: boolean;
  fallback_provider?: LlmProvider | null;
  fallback_model?: string | null;
  fallback_key_available?: boolean;
  model_override?: string | null;
  fallback_model_override?: string | null;
  options?: Record<string, unknown>;
};
export type LlmConfigResponse = {
  ok: boolean;
  providers: LlmProvider[];
  tiers: LlmTier[];
  default_models: Record<LlmProvider, Record<LlmTier, string>>;
  items: LlmConfigItem[];
};
export type LlmConfigPatch = {
  provider?: LlmProvider;
  tier?: LlmTier;
  model_override?: string | null;
  fallback_provider?: LlmProvider | null;
  fallback_model_override?: string | null;
  options_json?: Record<string, unknown>;
};

export async function opsReanalysisQueue(status = "pending", region?: string | null, limit = 200) {
  const params = new URLSearchParams({ status, limit: String(limit) });
  if (region) params.set("region", region);
  return fetchJsonOps<{ ok: boolean; count: number; items: ReanalysisQueueItem[] }>(
    `/engines/ops/reanalysis-queue?${params.toString()}`,
  );
}

export type ReanalysisApproveOptions =
  | "opus"
  | "sonnet"
  | { provider?: LlmProvider; tier?: LlmTier; modelOverride?: string | null };

export async function opsApproveReanalysis(
  queueId: number,
  options: ReanalysisApproveOptions = { tier: "deep" },
) {
  const params = new URLSearchParams();
  if (typeof options === "string") {
    params.set("model", options);
  } else {
    if (options.provider) params.set("provider", options.provider);
    if (options.tier) params.set("tier", options.tier);
    if (options.modelOverride) params.set("model_override", options.modelOverride);
  }
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return fetchJsonOps<{ ok: boolean; symbol?: string; model?: string; provider?: string; tier?: string; run_id?: string; error?: string }>(
    `/engines/ops/reanalysis-queue/${queueId}/approve${suffix}`,
    { method: "POST" },
  );
}

export async function opsLlmConfig() {
  return fetchJsonOps<LlmConfigResponse>("/engines/ops/llm-config", undefined, { timeoutMs: 30_000 });
}

export async function opsUpdateLlmConfig(useCase: string, patch: LlmConfigPatch) {
  return fetchJsonOps<{ ok: boolean; item: LlmConfigItem }>(
    `/engines/ops/llm-config/${encodeURIComponent(useCase)}`,
    { method: "PATCH", body: JSON.stringify(patch) },
    { timeoutMs: 30_000 },
  );
}

export async function opsDismissReanalysis(queueId: number) {
  return fetchJsonOps<{ ok: boolean; status?: string; error?: string }>(
    `/engines/ops/reanalysis-queue/${queueId}/dismiss`,
    { method: "POST" },
  );
}

export async function opsGetConfig() {
  return fetchJsonOps<{ config: any }>("/engines/ops/config");
}

export async function opsUpdateConfig(patch: Record<string, number | null>) {
  return fetchJsonOps<{ ok: boolean; config: any }>("/engines/ops/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
}

// Phase 7.13 — `opsRetryRun` removed (retry-run button lived only on the
// retired /ops page). The founder dashboard surfaces failed-job counts but
// doesn't expose per-run retry; operators use the CLI for that.

/* Ops Analyst Agent */
export async function opsCreateAnalystAgentSession(payload: {
  objective: string;
  strategyNote?: string | null;
  riskProfile?: string | null;
  region?: string | null;
}) {
  return fetchJsonNoAuth<{ ok: boolean; session: AnalystAgentSession; artifact: AnalystAgentArtifact }>(
    "/engines/ops/analyst-agent/session",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        objective: payload.objective,
        strategy_note: payload.strategyNote ?? null,
        risk_profile: payload.riskProfile ?? null,
        region: payload.region ?? null,
      }),
    }
  );
}

export async function opsGetAnalystAgentSession(sessionId: string) {
  return fetchJsonNoAuth<{ session: AnalystAgentSession }>(
    `/engines/ops/analyst-agent/session/${encodeURIComponent(sessionId)}`
  );
}

export async function opsPostAnalystAgentMessage(sessionId: string, message: string) {
  return fetchJsonNoAuth<{ ok: boolean; session: AnalystAgentSession }>(
    `/engines/ops/analyst-agent/session/${encodeURIComponent(sessionId)}/message`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    }
  );
}

export async function opsGenerateAnalystAgentArtifact(
  sessionId: string,
  payload: { forceNewVersion?: boolean; useLlm?: boolean } = {}
) {
  return fetchJsonNoAuth<{ ok: boolean; artifact: AnalystAgentArtifact }>(
    `/engines/ops/analyst-agent/session/${encodeURIComponent(sessionId)}/artifact`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        force_new_version: !!payload.forceNewVersion,
        use_llm: payload.useLlm !== false,
      }),
    }
  );
}

export async function opsListAnalystAgentArtifacts(sessionId: string, limit = 20) {
  return fetchJsonNoAuth<{ count: number; results: AnalystAgentArtifact[] }>(
    `/engines/ops/analyst-agent/session/${encodeURIComponent(sessionId)}/artifacts?limit=${limit}`
  );
}

export async function opsGetAnalystAgentArtifact(artifactId: string) {
  return fetchJsonNoAuth<{ artifact: AnalystAgentArtifact }>(
    `/engines/ops/analyst-agent/artifacts/${encodeURIComponent(artifactId)}`
  );
}

export async function opsRunAnalystAgent(
  sessionId: string,
  payload: { artifactId?: string | null; region?: string | null } = {}
) {
  return fetchJsonNoAuth<{ ok: boolean; message: string; run_id: string; run_status: string; session_id: string; artifact_id?: string | null }>(
    `/engines/ops/analyst-agent/session/${encodeURIComponent(sessionId)}/run`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        artifact_id: payload.artifactId ?? null,
        region: payload.region ?? null,
      }),
    }
  );
}

// ── Per-symbol research (stock detail panel tabs) ────────────────────────────

export async function stockDemo(symbol: string) {
  return fetchJsonNoAuth<import("./types").AnalystResearchResponse>(`/stock/demo/${symbol.toUpperCase()}`);
}

export async function stockForensic(symbol: string) {
  return fetchJson<ForensicSignalsResponse>(`/engines/forensic/${symbol.toUpperCase()}`);
}

// ConsensusTrend (WSJ-style time-series consensus panel)
export type ConsensusTrendRatingSlot = {
  as_of: string;
  strong_buy: number;
  buy: number;
  hold: number;
  sell: number;
  strong_sell: number;
  consensus_rating: number | null;
  partial: boolean;
};
export type ConsensusTrendEstimateTrend = {
  period_end: string;
  label: string;
  current: number | null;
  one_month_ago: number | null;
  three_months_ago: number | null;
  trend: "raising" | "cutting" | "stable";
};
export type ConsensusTrendQuarterHistory = {
  period_end: string;
  label: string;
  actual: number | null;
  consensus: number | null;
  range_low: number | null;
  range_high: number | null;
  surprise_pct: number | null;
};
export type ConsensusTrendFutureQuarter = {
  period_end: string;
  label: string;
  consensus: number | null;
  range_low: number | null;
  range_high: number | null;
};
export type ConsensusTrendPriceTarget = {
  high: number | null;
  median: number | null;
  low: number | null;
  average: number | null;
  current_price: number | null;
  as_of: string | null;
};
export type ConsensusTrendRatingFullRow = {
  as_of: string;
  strong_buy: number;
  buy: number;
  hold: number;
  sell: number;
  strong_sell: number;
  consensus_rating: number | null;
  target_mean: number | null;
  target_high: number | null;
  target_low: number | null;
};
export type ConsensusTrendResponse = {
  ok: boolean;
  symbol?: string;
  error?: string;
  rating_history?: ConsensusTrendRatingSlot[];
  /** All sell_side_ratings rows in the last 12 months (chronological).
   *  Drives the Hero ConsensusSparklines. Distinct from `rating_history`
   *  which carries only 3 time slices for the Valuation grid. */
  rating_history_full?: ConsensusTrendRatingFullRow[];
  estimate_trends?: ConsensusTrendEstimateTrend[];
  quarterly_history?: ConsensusTrendQuarterHistory[];
  future_quarters?: ConsensusTrendFutureQuarter[];
  price_target?: ConsensusTrendPriceTarget | null;
  next_report_date?: string | null;
};
export async function getConsensusTrend(symbol: string) {
  // directBackend: the Vercel proxy was observed to hang on
  // `/engines/consensus-trend/*` paths (Cold-start / route-rewrite quirk;
  // other engine routes work through the proxy). Direct-to-Fly fetch
  // bypasses the proxy and matches the working pattern used by
  // screener / portfolio helpers above.
  return fetchJson<ConsensusTrendResponse>(
    `/engines/consensus-trend/${symbol.toUpperCase()}`,
    undefined,
    { directBackend: true, timeoutMs: 15_000 },
  );
}
export async function stockInsider(symbol: string, region = "us") {
  return fetchJson<InsiderSignalsResponse>(`/engines/insider/${symbol.toUpperCase()}?region=${region}`);
}
export async function stockForwardModel(symbol: string, region = "us") {
  return fetchJson<ForwardModelResponse>(`/engines/forward-model/${symbol.toUpperCase()}?region=${region}`);
}
export async function stockThesis(symbol: string) {
  return fetchJson<ThesisResponse>(`/engines/thesis/${symbol.toUpperCase()}`);
}
export async function stockThesisHistory(symbol: string) {
  return fetchJson<ThesisResponse[]>(`/engines/thesis/${symbol.toUpperCase()}/history`);
}
export async function stockKnowledge(symbol: string) {
  return fetchJson<KnowledgeEntry[]>(`/engines/knowledge/${symbol.toUpperCase()}`);
}
export async function stockCatalysts(symbol: string) {
  return fetchJson<CatalystItem[]>(`/engines/catalysts/${symbol.toUpperCase()}`);
}
export async function stockEarningsPreview(symbol: string) {
  return fetchJson<EarningsPreviewResponse>(`/engines/earnings/${symbol.toUpperCase()}/preview`);
}

// ── Portfolio-level ───────────────────────────────────────────────────────────

export async function portfolioFactorExposure(accountId?: string) {
  const qs = accountId ? `?account_id=${accountId}` : "";
  const cacheKey = `factors-${accountId || ""}`;
  const cached = getCached<FactorExposureResponse>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<FactorExposureResponse>(`/portfolio/factor-exposure${qs}`, undefined, { directBackend: true, timeoutMs: 60_000 });
  if (result) setCache(cacheKey, result);
  return result;
}
export async function portfolioAttribution(period = "1y") {
  return fetchJson<AttributionResponse>(`/engines/attribution?period=${period}`);
}
export async function portfolioXray(accountId?: string, region?: string, displayCurrency?: string) {
  const cacheKey = `xray-${region || ""}-${accountId || ""}-${displayCurrency || ""}`;
  const cached = getCached<PortfolioXrayResponse>(cacheKey);
  if (cached) return cached;
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (region) params.set("region", region);
  if (displayCurrency) params.set("display_currency", displayCurrency);
  // Demo sessions need cache bypass so freshly seeded data is used
  if (activeDemoToken()) params.set("no_cache", "true");
  const qs = params.toString() ? `?${params}` : "";
  const result = await fetchJson<PortfolioXrayResponse>(`/portfolio/xray${qs}`, undefined, { directBackend: true, timeoutMs: 45_000 });
  // Don't cache degraded responses (data still warming up after import)
  const xray = (result as any)?.xray;
  const isDegraded = (result as any)?.data_warming
    || !xray?.sector_weights?.length
    || xray?.sector_weights?.every((s: any) => s.sector === "Unknown");
  if (!isDegraded) setCache(cacheKey, result);
  return result;
}

// ── Coverage Management ──────────────────────────────────────────────────────

export async function coverageSummary(region = "us") {
  return fetchJson<CoverageSummaryResponse>(`/engines/coverage/summary?region=${encodeURIComponent(region)}`);
}

export async function addCoverage(symbol: string, tier = "active_coverage", region = "us") {
  return fetchJson<CoverageUpdateResponse>(`/engines/coverage?region=${encodeURIComponent(region)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol, tier }),
  });
}

export async function removeCoverage(symbol: string, region = "us") {
  return fetchJson<CoverageUpdateResponse>(`/engines/coverage/${encodeURIComponent(symbol)}?region=${encodeURIComponent(region)}`, {
    method: "DELETE",
  });
}

export async function updateCoverageTier(symbol: string, tier: string, region = "us") {
  return fetchJson<CoverageUpdateResponse>(`/engines/coverage/${encodeURIComponent(symbol)}?region=${encodeURIComponent(region)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tier }),
  });
}

// ── Feeds ────────────────────────────────────────────────────────────────────

export async function recentMarketEvents(limit = 20) {
  return fetchJson<MarketEvent[]>(`/engines/events/recent?limit=${limit}`);
}
export async function earningsCalendar() {
  return fetchJson<{ ok: boolean; items: EarningsCalendarItem[] }>(`/engines/earnings/calendar`);
}
export async function warningFlagStocks() {
  return fetchJson<{ ok: boolean; candidates: ShortCandidate[] }>(`/engines/analyst/short-ideas`);
}
export async function myScreenerRankings(region = "us", topN = 100) {
  return fetchJson<MyRankingsResponse>(
    `/engines/screener/my-rankings?region=${encodeURIComponent(region)}&top_n=${topN}`
  );
}
export async function refreshMyScreenerRankings(region = "us") {
  return fetchJson<{ ok: boolean; count?: number; methodology?: string }>(
    `/engines/screener/my-rankings/refresh?region=${encodeURIComponent(region)}`,
    { method: "POST" }
  );
}
export async function portfolioEnrichedHoldings(accountId?: string, region = "us") {
  const cacheKey = `enriched-holdings-${region}-${accountId || ""}`;
  const cached = getCached<{ ok: boolean; holdings: EnrichedHolding[] }>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<{ ok: boolean; holdings: EnrichedHolding[] }>(
    `/portfolio/enriched-holdings?region=${encodeURIComponent(region)}${accountId ? `&account_id=${accountId}` : ""}`,
    undefined,
    { timeoutMs: 90_000, directBackend: true },
  );
  // Always cache if we got holdings — stale data is better than 30s blank screen
  const holdings = result?.holdings || [];
  if (holdings.length > 0) setCache(cacheKey, result);
  return result;
}

/**
 * SWR wrapper: returns stale cached data instantly, fires background refetch,
 * calls onFresh when new data arrives. Use for instant render on tab switch.
 */
export function portfolioEnrichedHoldingsSWR(
  onFresh: (data: { ok: boolean; holdings: EnrichedHolding[] }) => void,
  accountId?: string, region = "us"
): { ok: boolean; holdings: EnrichedHolding[] } | null {
  const cacheKey = `enriched-holdings-${region}-${accountId || ""}`;
  const stale = _apiCache.get(cacheKey); // raw entry, ignore TTL
  // Always fire background refetch
  portfolioEnrichedHoldings(accountId, region).then(onFresh).catch(() => {});
  return stale ? (stale.data as { ok: boolean; holdings: EnrichedHolding[] }) : null;
}
export async function portfolioRebalancePlan(accountId?: string, region = "us") {
  return fetchJson<RebalancePlan>(
    `/portfolio/rebalance-plan?region=${encodeURIComponent(region)}${accountId ? `&account_id=${accountId}` : ""}`,
    undefined,
    { timeoutMs: 90_000, directBackend: true },
  );
}
export async function portfolioEtfStrategy() {
  const cacheKey = "etf-strategy";
  const cached = getCached<{ ok: boolean; etf_details: any[] }>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<{ ok: boolean; etf_details: any[] }>(
    `/portfolio/etf-strategy`,
    undefined,
    { directBackend: true },
  );
  if (result?.ok) setCache(cacheKey, result);
  return result;
}
export async function portfolioRebalancing(accountId?: string, region = "us") {
  const cacheKey = `rebalancing-${region}-${accountId || ""}`;
  const cached = getCached<{ ok: boolean; rebalancing: any }>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<{ ok: boolean; rebalancing: any }>(
    `/portfolio/rebalancing?region=${encodeURIComponent(region)}${accountId ? `&account_id=${accountId}` : ""}`,
    undefined,
    { timeoutMs: 60_000, directBackend: true },
  );
  if (result?.ok) setCache(cacheKey, result);
  return result;
}
export async function portfolioHealthCheck(accountId?: string, region = "us") {
  return fetchJson<PortfolioHealth>(
    `/portfolio/health?region=${encodeURIComponent(region)}${accountId ? `&account_id=${accountId}` : ""}`,
    undefined,
    { directBackend: true },
  );
}
export async function portfolioReview(accountId?: string, region = "us") {
  const params = new URLSearchParams({ region });
  if (accountId) params.set("account_id", accountId);
  const cacheKey = `review-${region}-${accountId || ""}`;
  const cached = getCached<import("@/lib/types").PortfolioReviewResponse>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<import("@/lib/types").PortfolioReviewResponse>(
    `/portfolio/review?${params}`,
    undefined,
    { directBackend: true, timeoutMs: 30_000 },
  );
  if (result) setCache(cacheKey, result);
  return result;
}
export async function newMoneyAllocation(amount: number, accountId?: string, region = "us") {
  const params = new URLSearchParams({ amount: String(amount), region });
  if (accountId) params.set("account_id", accountId);
  return fetchJson<import("@/lib/types").NewMoneyResponse>(
    `/portfolio/new-money?${params}`,
    undefined,
    { timeoutMs: 30_000, directBackend: true },
  );
}

// ─── Investment Goals API ─────────────────────────────────────────────────────

export async function fetchGoals() {
  return fetchJson<import("@/lib/types").InvestmentGoalsResponse>(
    "/portfolio/goals",
  );
}

export async function createGoal(data: {
  name: string;
  goal_type?: string;
  target_amount: number;
  timeline_years: number;
  monthly_contribution?: number;
  current_value?: number;
  priority?: number;
}) {
  return fetchJson<{ ok: boolean; goal: import("@/lib/types").InvestmentGoal }>(
    "/portfolio/goals",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) },
  );
}

export async function updateGoal(goalId: number, data: Record<string, unknown>) {
  return fetchJson<{ ok: boolean; goal: import("@/lib/types").InvestmentGoal }>(
    `/portfolio/goals/${goalId}`,
    { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) },
  );
}

export async function deleteGoal(goalId: number) {
  return fetchJson<{ ok: boolean }>(
    `/portfolio/goals/${goalId}`,
    { method: "DELETE" },
  );
}

// ─── Auth / Preferences ──────────────────────────────────────────────────────

export type NotifyCadence = "daily" | "weekly" | "off";
export type NotifyDepth = "concise" | "detailed";

export async function getMe() {
  return fetchJson<{
    user_id: string;
    email: string | null;
    country_code: string;
    display_currency: string;
    locale: string;
    onboarding_done?: boolean;
    notify_cadence?: NotifyCadence;
    notify_depth?: NotifyDepth;
    email_optout?: boolean;
  } | null>("/auth/me", undefined, { soft404: true });
}

export async function updatePreferences(prefs: {
  country_code?: string;
  display_currency?: string;
  locale?: string;
  onboarding_done?: boolean;
  notify_cadence?: NotifyCadence;
  notify_depth?: NotifyDepth;
  email_optout?: boolean;
}) {
  return fetchJson<{
    country_code: string; display_currency: string; locale: string; onboarding_done?: boolean;
    notify_cadence?: NotifyCadence; notify_depth?: NotifyDepth; email_optout?: boolean;
  }>(
    "/auth/preferences",
    { method: "PATCH", body: JSON.stringify(prefs), headers: { "Content-Type": "application/json" } },
  );
}

// ─── Billing API ──────────────────────────────────────────────────────────────

export async function getUserPlan() {
  return fetchJson<{
    ok: boolean;
    tier: string;
    status: string;
    trialing: boolean;
    days_remaining: number | null;
    trial_ends_at: string | null;
    current_period_end: string | null;
  } | null>("/billing/plan", undefined, { soft404: true });
}

export async function getAdvisorUsage() {
  return fetchJson<{
    ok: boolean;
    chat: { used: number; limit: number; remaining: number };
    research: { used: number; limit: number; remaining: number };
    date: string;
  }>("/advisor/usage", undefined, { directBackend: true });
}

export async function activateTrial(tier: string) {
  return fetchJson<{ ok: boolean; tier: string; trial_ends_at: string }>(
    "/billing/trial/activate",
    { method: "POST", body: JSON.stringify({ tier }) }
  );
}

export async function createCheckoutSession(
  tier: string,
  opts?: { billingPeriod?: "monthly" | "annual"; successUrl?: string; cancelUrl?: string },
) {
  return fetchJson<{ ok: boolean; checkout_url: string }>(
    "/billing/checkout",
    {
      method: "POST",
      body: JSON.stringify({
        tier,
        billing_period: opts?.billingPeriod ?? "monthly",
        success_url: opts?.successUrl ?? window.location.origin + "/settings?upgraded=1",
        cancel_url: opts?.cancelUrl ?? window.location.href,
      }),
    }
  );
}

export async function getBillingPortalUrl() {
  return fetchJson<{ ok: boolean; portal_url: string }>(
    "/billing/portal",
    { method: "POST", body: JSON.stringify({
      return_url: window.location.origin + "/settings",
    }) }
  );
}

// ─── ETF Reference ───────────────────────────────────────────────────────────

export type EtfReference = {
  symbol: string;
  name: string;
  asset_class: string;
  sector: string | null;
  country: string | null;
  industry: string | null;
  expense_ratio: number | null;
  dividend_yield: number | null;
  aum: number | null;
  risk_level: string | null;
};

export async function fetchEtfReference(symbol: string): Promise<EtfReference | null> {
  try {
    return await fetchJson<EtfReference>(`/engines/etf-reference/${symbol.toUpperCase()}`);
  } catch {
    return null;
  }
}

// ─── Advisor streaming ────────────────────────────────────────────────────────

export function streamAdvisorMessage(
  message: string,
  sessionId: string | null,
  onToken: (token: string) => void,
  onDone: () => void,
  onError: (err: string) => void,
  history?: { role: string; content: string }[],
  onThinking?: (text: string) => void,
): () => void {
  let aborted = false;
  const controller = new AbortController();

  (async () => {
    try {
      const headers: Record<string, string> = {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
      };
      // Phase 7.24/Bug1: demo sessions use a demo token stored in
      // localStorage; Supabase session is empty for demo users. Both
      // must be checked so the demo chat on /demo doesn't 401.
      const { data: { session } } = await supabase.auth.getSession();
      const demoToken = activeDemoToken();
      const bearer = session?.access_token ?? demoToken;
      if (bearer) {
        headers["Authorization"] = `Bearer ${bearer}`;
      }
      const body = JSON.stringify({
        message,
        session_id: sessionId,
        history: history || [],
      });
      // IMPORTANT: Stream MUST go direct to Fly — NOT through /api proxy (Vercel 10s timeout kills SSE)
      const streamUrl = typeof window !== "undefined" && window.location.hostname !== "localhost"
        ? "https://api-morning-silence-6501.fly.dev/advisor/stream"
        : `${STREAM_BASE}/advisor/stream`;

      // 2026-05-18 — retry-once on PRE-stream connection failures only.
      // A TypeError ("Failed to fetch") means the request never produced
      // a response — almost always a TCP-level drop before the server
      // started processing. Safe to retry without duplicating Claude
      // calls.
      //
      // We do NOT retry on 5xx because the server clearly received the
      // request and may have begun the (expensive) Claude stream before
      // failing. Retrying would double the cost.
      //
      // Once we start reading SSE tokens, this retry layer is no longer
      // in scope — partial-stream failures are surfaced to the caller
      // as-is.
      async function _streamFetchOnce(): Promise<Response> {
        return await fetch(streamUrl, {
          method: "POST",
          headers,
          body,
          signal: controller.signal,
        });
      }
      let res: Response;
      try {
        res = await _streamFetchOnce();
      } catch (firstErr: any) {
        if (aborted) throw firstErr;
        if (firstErr?.name === "TypeError") {
          // Connection-level failure with no response — likely TCP reset
          // during a Fly machine cold-start or transient platform stutter.
          // Wait briefly and retry once.
          await new Promise((r) => setTimeout(r, 600));
          try {
            // Sentry breadcrumb: this is the retry path
            // @ts-ignore — optional dep
            const Sentry = typeof window !== "undefined" ? (window as any).Sentry : null;
            Sentry?.addBreadcrumb?.({
              category: "fetch",
              level: "info",
              message: "POST /advisor/stream → retrying after TypeError",
              data: { path: "/advisor/stream", method: "POST", retries: 1 },
            });
          } catch { /* never break on telemetry */ }
          res = await _streamFetchOnce();
        } else {
          throw firstErr;
        }
      }
      if (!res.ok || !res.body) {
        if (res.status === 429) {
          try {
            const detail = await res.json();
            if (detail?.detail?.detail === "upgrade_required") {
              onError("__UPGRADE_REQUIRED__:" + JSON.stringify(detail.detail));
              return;
            }
          } catch { /* fall through */ }
        }
        onError(`Advisor stream error ${res.status}`);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done || aborted) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const chunk = JSON.parse(line.slice(6));
            if (chunk.type === "thinking" && chunk.thinking && onThinking) {
              onThinking(chunk.thinking);
            } else if (chunk.type === "thinking_start" && onThinking) {
              // signal thinking started (no-op, just marks start)
            } else if (chunk.token) {
              onToken(chunk.token);
            }
            if (chunk.done) {
              onDone();
              return;
            }
          } catch {
            // skip malformed chunk
          }
        }
      }
      if (!aborted) onDone();
    } catch (err: unknown) {
      if (!aborted) {
        onError(err instanceof Error ? err.message : "Stream failed");
      }
    }
  })();

  return () => {
    aborted = true;
    controller.abort();
  };
}

// ─── Agentic Analysis Stream ──────────────────────────────────────────────────

export function streamAnalysis(
  message: string,
  sessionId: string | null,
  onToolStart: (tool: string, id: string) => void,
  onToolComplete: (tool: string, id: string, result: any, summary: string) => void,
  onToolError: (tool: string, id: string, error: string) => void,
  onToken: (token: string) => void,
  onDone: () => void,
  onError: (err: string) => void,
  history?: { role: string; content: string }[],
  investigationId?: string | null,
  onFindingsUpdate?: (findings: any[]) => void,
  onThinking?: (text: string) => void,
  depth?: string,
  accountId?: string | null,
  viewContext?: {
    screen?: string;
    currentSymbol?: string;
    greeting?: boolean;
    documentContext?: string;
    decisionContext?: DecisionAssistantContext;
    reviewContext?: ReviewAssistantContext;
  },
  onSources?: (payload: any) => void,
  // A1/A2 (2026-06-29) — stream meta events: { type: 'stream_id'|'steer_ack'|'agent_step', ... }.
  // Appended last to stay backward-compatible with existing positional callers.
  onMeta?: (event: any) => void,
): () => void {
  let aborted = false;
  const controller = new AbortController();

  (async () => {
    try {
      const headers: Record<string, string> = {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
      };
      // Phase 7.24/Bug1: same demo-token fallback as streamAdvisor.
      const { data: { session } } = await supabase.auth.getSession();
      const demoToken = activeDemoToken();
      const bearer = session?.access_token ?? demoToken;
      if (bearer) {
        headers["Authorization"] = `Bearer ${bearer}`;
      }
      const payload: any = {
        message,
        session_id: sessionId,
        history: history || [],
      };
      if (investigationId) payload.investigation_id = investigationId;
      if (depth && depth !== "auto") payload.depth = depth;
      // Pass account context so advisor can tailor per-account insights
      const acctId = accountId ?? (typeof window !== "undefined" ? localStorage.getItem("dawo_selected_account") : null);
      if (acctId) payload.account_id = acctId;
      if (viewContext?.screen) payload.screen = viewContext.screen;
      if (viewContext?.currentSymbol) payload.current_symbol = viewContext.currentSymbol;
      if (viewContext?.greeting) payload.greeting = true;
      if (viewContext?.documentContext) payload.document_context = viewContext.documentContext;
      if (viewContext?.decisionContext) payload.decision_context = viewContext.decisionContext;
      if (viewContext?.reviewContext) payload.review_context = viewContext.reviewContext;
      const body = JSON.stringify(payload);
      const streamUrl = typeof window !== "undefined" && window.location.hostname !== "localhost"
        ? "https://api-morning-silence-6501.fly.dev/advisor/analysis-stream"
        : `${STREAM_BASE}/advisor/analysis-stream`;
      // 2026-05-18 — same retry-once-on-TypeError pattern as
      // streamAdvisorMessage. Only retry pre-stream connection failures
      // (TCP drop before any response headers); never retry 5xx
      // because the server may have already begun the expensive Claude
      // + tool-loop work.
      async function _analysisFetchOnce(): Promise<Response> {
        return await fetch(streamUrl, {
          method: "POST",
          headers,
          body,
          signal: controller.signal,
        });
      }
      let res: Response;
      try {
        res = await _analysisFetchOnce();
      } catch (firstErr: any) {
        if (aborted) throw firstErr;
        if (firstErr?.name === "TypeError") {
          await new Promise((r) => setTimeout(r, 600));
          try {
            // @ts-ignore — optional dep
            const Sentry = typeof window !== "undefined" ? (window as any).Sentry : null;
            Sentry?.addBreadcrumb?.({
              category: "fetch",
              level: "info",
              message: "POST /advisor/analysis-stream → retrying after TypeError",
              data: { path: "/advisor/analysis-stream", method: "POST", retries: 1 },
            });
          } catch { /* never break on telemetry */ }
          res = await _analysisFetchOnce();
        } else {
          throw firstErr;
        }
      }
      if (!res.ok || !res.body) {
        onError(`Analysis stream error ${res.status}`);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done || aborted) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const event = JSON.parse(line.slice(6));
            if (event.type === "thinking") {
              onThinking?.(event.thinking || "");
            } else if (event.type === "tool_start") {
              onToolStart(event.tool, event.id || "");
            } else if (event.type === "tool_complete") {
              onToolComplete(event.tool, event.id || "", event.result || {}, event.summary || "");
            } else if (event.type === "tool_error") {
              onToolError(event.tool, event.id || "", event.error || "Unknown error");
            } else if (event.type === "token") {
              onToken(event.token || "");
            } else if (event.type === "findings_update") {
              onFindingsUpdate?.(event.findings || []);
            } else if (event.type === "sources") {
              // Strip the SSE transport field so only the data shape
              // (symbols / by_symbol / ungrounded_figure_count) is stored.
              const { type: _t, ...sourcesPayload } = event;
              onSources?.(sourcesPayload);
            } else if (event.type === "stream_id" || event.type === "steer_ack" || event.type === "agent_step") {
              // A1/A2 — stream meta. stream_id lets the client target steering
              // at this exact run; steer_ack confirms a redirect landed.
              onMeta?.(event);
            } else if (event.type === "done") {
              onDone();
              return;
            }
            // Legacy format fallback
            else if (event.token !== undefined) {
              onToken(event.token);
              if (event.done) {
                onDone();
                return;
              }
            }
          } catch {
            // skip malformed chunk
          }
        }
      }
      if (!aborted) onDone();
    } catch (err: unknown) {
      if (!aborted) {
        onError(err instanceof Error ? err.message : "Stream failed");
      }
    }
  })();

  return () => {
    aborted = true;
    controller.abort();
  };
}

// ─── Advisor insights ─────────────────────────────────────────────────────────

export async function getAdvisorInsights() {
  return fetchJson<{
    ok: boolean;
    insights: Array<{
      id: number;
      type: string;
      symbol: string | null;
      headline: string;
      detail: string | null;
      action: string | null;
      urgency: string;
    }>;
    count: number;
    gated?: boolean;
    upgrade_feature?: string;
  }>("/advisor/insights", undefined, { timeoutMs: 60_000, directBackend: true });
}

export async function dismissAdvisorInsight(insightId: number) {
  return fetchJson<{ ok: boolean }>(
    `/advisor/insights/${insightId}/dismiss`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) },
  );
}

// ---------------------------------------------------------------------------
// Morning Brief
// ---------------------------------------------------------------------------

import type { FrontierResponse, BarHistory } from "./types";
import type { MorningBrief, DriverConsultation, DriverReprice } from "./types";

export async function fetchMorningBrief() {
  return fetchJson<MorningBrief>("/advisor/brief/morning", undefined, {
    timeoutMs: 30_000,
    directBackend: true,
  });
}

export async function markBriefRead() {
  return fetchJson<{ ok: boolean; streak: { current: number; longest: number; frost_available: boolean }; already_read?: boolean }>(
    "/advisor/brief/morning/read",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) },
  );
}

// 2026-05-18 — Updates rebuild C2 helpers.

export type InsightFeedItem = {
  id: number;
  insight_date: string;
  type: string;
  symbol: string | null;
  headline: string;
  detail: string | null;
  action: string | null;
  action_type?: string | null;
  urgency: string;
  data_json: Record<string, unknown> | null;
  viewed_at: string | null;
  acted_on: boolean | null;
  reaction: string | null;
  created_at: string;
};

export async function getInsightsFeed(opts?: { sinceDays?: number; limit?: number }) {
  const sinceDays = opts?.sinceDays ?? 7;
  const limit = opts?.limit ?? 50;
  return fetchJson<{
    ok: boolean;
    items: InsightFeedItem[];
    count: number;
    gated?: boolean;
    upgrade_feature?: string;
  }>(`/advisor/insights/feed?since_days=${sinceDays}&limit=${limit}`, undefined, {
    timeoutMs: 30_000,
    directBackend: true,
  });
}

export async function getInsightsUnreadCount() {
  return fetchJson<{ ok: boolean; count: number }>(
    "/advisor/insights/unread-count",
    undefined,
    { timeoutMs: 10_000, directBackend: true, soft404: true },
  );
}

export async function viewInsight(insightId: number) {
  return fetchJson<{ ok: boolean }>(
    `/advisor/insights/${insightId}/view`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) },
    { directBackend: true },
  );
}

export async function reactToInsight(insightId: number, reaction: "useful" | "not_useful") {
  return fetchJson<{ ok: boolean; reaction: string }>(
    `/advisor/insights/${insightId}/react`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reaction }) },
    { directBackend: true },
  );
}

export async function actOnInsight(insightId: number) {
  return fetchJson<{ ok: boolean }>(
    `/advisor/insights/${insightId}/act`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) },
    { directBackend: true },
  );
}

// ── Action Items ───────────────────────────────────────────────────────���─────

export async function syncActionItems() {
  return fetchJson<{ ok: boolean; created: number; skipped_duplicates: number }>(
    "/portfolio/actions/sync",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) },
  );
}

export async function listActionItems(status?: string) {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  const qs = params.toString();
  return fetchJson<{ ok: boolean; items: any[] }>(`/portfolio/actions${qs ? `?${qs}` : ""}`);
}

export async function completeAction(actionId: string, lotData?: {
  symbol?: string;
  action?: string;
  qty?: number;
  price?: number;
  trade_date?: string;
}) {
  return fetchJson<{ ok: boolean; action_id: string; lot_id: string | null }>(
    `/portfolio/actions/${actionId}/complete`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(lotData || {}) },
  );
}

export async function skipAction(actionId: string, reason?: string) {
  return fetchJson<{ ok: boolean; action_id: string }>(
    `/portfolio/actions/${actionId}/skip`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason }) },
  );
}

// Filing sentiment (NLP from SEC filings)
export async function filingSentiment(symbol: string) {
  return fetchJson<import("./types").FilingSentimentResponse>(`/engines/filing-sentiment/${symbol}`);
}

// Company profile — plain-English business description for the "what is this
// company" hover explainer. Public endpoint; resolves to null on miss/error so
// callers can fall back to whatever metadata they already have.
export async function getCompanyProfile(
  symbol: string,
  region = "us",
): Promise<import("./types").CompanyProfile | null> {
  try {
    return await fetchJson<import("./types").CompanyProfile>(
      `/engines/company-profile/${encodeURIComponent(symbol)}?region=${encodeURIComponent(region)}`,
      undefined,
      { requireAuth: false },
    );
  } catch {
    return null;
  }
}

// Portfolio risk analytics (VaR, CVaR, correlation, diversification)
export async function portfolioRiskAnalytics(accountId?: string) {
  const q = accountId ? `?account_id=${accountId}` : "";
  const cacheKey = `risk-${accountId || ""}`;
  const cached = getCached<import("./types").PortfolioRiskAnalyticsResponse>(cacheKey);
  if (cached) return cached;
  const result = await fetchJson<import("./types").PortfolioRiskAnalyticsResponse>(`/portfolio/risk-analytics${q}`, undefined, { directBackend: true, timeoutMs: 45_000 });
  if (result) setCache(cacheKey, result);
  return result;
}

export async function portfolioActionPlan(accountId?: string) {
  const q = accountId ? `?account_id=${accountId}` : "";
  return fetchJson<any>(`/portfolio/action-plan${q}`);
}

export async function portfolioIdeas(limit = 5) {
  return fetchJson<any>(`/portfolio/ideas?limit=${limit}`);
}

// ── Analysis Workbench ────────────────────────────────────────────────────────

export async function portfolioStressTest(scenario = "market_crash", region = "us") {
  return fetchJson<any>(`/portfolio/stress-test?scenario=${scenario}&region=${region}`, undefined, { directBackend: true });
}

export async function portfolioStressTestAll(region = "us") {
  return fetchJson<any>(`/portfolio/stress-test/all?region=${region}`, undefined, { directBackend: true, timeoutMs: 90_000 });
}

export async function portfolioMonteCarlo(
  region = "us",
  horizonDays = 126,
  simulations?: number,
  driftMode?: "blended" | "historical",
  overlay?: { swap_pct: number; target_symbol: string },
) {
  const sims = simulations ? `&simulations=${simulations}` : "";
  const drift = driftMode ? `&drift_mode=${driftMode}` : "";
  const ov = overlay ? `&swap_pct=${overlay.swap_pct}&target_symbol=${overlay.target_symbol}` : "";
  return fetchJson<any>(`/portfolio/monte-carlo?region=${region}&horizon_days=${horizonDays}${sims}${drift}${ov}`, undefined, { directBackend: true, timeoutMs: 60_000 });
}

// Phase 7.55-E2: unified risk overview (orchestrates stress + MC + replay).
export async function portfolioRiskOverview(opts?: { horizonDays?: number; historicalScenario?: string }) {
  const qs = new URLSearchParams();
  if (opts?.horizonDays) qs.set("horizon_days", String(opts.horizonDays));
  if (opts?.historicalScenario) qs.set("historical_scenario", opts.historicalScenario);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return fetchJson<any>(`/portfolio/risk-overview${suffix}`, undefined, { directBackend: true, timeoutMs: 90_000 });
}

// Phase 7.55-B1: self-serve historical replay.
export async function portfolioHistoricalReplayScenarios() {
  return fetchJson<{ ok: boolean; scenarios: { id: string; label: string; start: string; end: string; benchmark_return_pct: number }[] }>(
    `/portfolio/historical-replay/scenarios`,
    undefined,
    { directBackend: true },
  );
}

export async function portfolioHistoricalReplay(
  scenario: string,
  opts?: { start?: string; end?: string; label?: string; swap_pct?: number; target_symbol?: string },
) {
  const qs = new URLSearchParams({ scenario });
  if (opts?.start) qs.set("start", opts.start);
  if (opts?.end) qs.set("end", opts.end);
  if (opts?.label) qs.set("label", opts.label);
  if (opts?.swap_pct != null && opts?.target_symbol) {
    qs.set("swap_pct", String(opts.swap_pct));
    qs.set("target_symbol", opts.target_symbol);
  }
  return fetchJson<any>(`/portfolio/historical-replay?${qs.toString()}`, undefined, { directBackend: true, timeoutMs: 60_000 });
}

export async function portfolioEarningsOutlook(region = "us") {
  return fetchJson<any>(`/portfolio/earnings-outlook?region=${region}`, undefined, { directBackend: true });
}


export async function nlScreen(query: string, region = "us") {
  return fetchJson<any>(`/portfolio/nl-screen?region=${region}`, {
    method: "POST",
    body: JSON.stringify({ query }),
  }, { directBackend: true });
}

// ── Investigation workspace API ────────────────────────────────────────────

export async function listInvestigations(status?: string) {
  const params = status ? `?status=${status}` : "";
  return fetchJson<any>(`/investigations${params}`, undefined, { directBackend: true });
}

export async function createInvestigation(title: string, question?: string, type?: string) {
  return fetchJson<any>("/investigations", {
    method: "POST",
    body: JSON.stringify({ title, question, investigation_type: type || "custom" }),
  }, { directBackend: true });
}

export async function getInvestigation(id: string) {
  return fetchJson<any>(`/investigations/${id}`, undefined, { directBackend: true });
}

export async function concludeInvestigation(id: string, conclusion: string) {
  return fetchJson<any>(`/investigations/${id}/conclude`, {
    method: "POST",
    body: JSON.stringify({ conclusion }),
  }, { directBackend: true });
}

export async function listFindings(investigationId?: string, status = "active") {
  const params = new URLSearchParams({ status });
  if (investigationId) params.set("investigation_id", investigationId);
  return fetchJson<any>(`/investigations/findings?${params}`, undefined, { directBackend: true });
}

export async function acknowledgeFinding(id: string) {
  return fetchJson<any>(`/investigations/findings/${id}/acknowledge`, { method: "POST" }, { directBackend: true });
}

export async function dismissFinding(id: string) {
  return fetchJson<any>(`/investigations/findings/${id}/dismiss`, { method: "POST" }, { directBackend: true });
}

export async function suggestInvestigations() {
  return fetchJson<any>("/investigations/suggest", undefined, { directBackend: true });
}

export async function createChangeSet(title: string, changes: any[], investigationId?: string) {
  return fetchJson<any>("/investigations/change-sets", {
    method: "POST",
    body: JSON.stringify({ title, changes, investigation_id: investigationId }),
  }, { directBackend: true });
}

export async function evaluateChangeSet(id: string) {
  return fetchJson<any>(`/investigations/change-sets/${id}/evaluate`, { method: "POST" }, { directBackend: true });
}

// ── Ops functions (repo-only) ──────────────────────────────────────────────

export async function opsDataFreshness() {
  return fetchJsonNoAuth<any>("/health/freshness");
}

export async function opsUserExperience() {
  return fetchJsonNoAuth<any>("/health/user-experience");
}

// Phase 7.13 — `opsRefreshHeld` + `opsRefreshHeldSource` removed. These
// manual operator buttons lived on /ops; the orchestrated_refresh cron
// already runs every 15 min so the manual-nudge surface added no founder
// signal. Backend endpoints still exist for ops-CLI use.

export async function opsRunPhase1Sources(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJsonOps<any>(`/ops/phase1/sources/refresh${qs}`, { method: "POST" });
}

export async function opsRunMarketDataSync(region?: string | null) {
  const qs = region ? `?region=${encodeURIComponent(region)}` : "";
  return fetchJsonOps<any>(`/ops/market-data/sync/run${qs}`, { method: "POST" });
}

// Phase 7.13 — pruned 6 eval helpers that only served the retired /evals
// page: opsEvalBenchmarks, opsEvalSuiteCategories, opsEvalSuiteRunCategory,
// opsEvalSuiteRunAll, opsEvalValuationBacktest, opsEvalExternalValidation.
// Backend routes still exist for direct API use (e.g. /accuracy page reads
// /engines/ops/eval/benchmarks via fetch directly).

export async function opsEvalHolistic(quick = true) {
  return fetchJsonOps<any>(`/engines/ops/eval/holistic?quick=${quick}`, undefined, { timeoutMs: 120_000 });
}

export async function opsEvalPredictiveAccuracy(region = "us") {
  return fetchJsonOps<any>(`/engines/ops/eval/predictive-accuracy?region=${region}`, undefined, { timeoutMs: 120_000 });
}

/** Public track record — no auth required. */
export type ReadLedgerCounts = {
    reads: number; names: number; read_days: number; pending: number; above: number; below: number; at: number; first_read: string | null; last_read: string | null;
    market?: {
      scored: number;
      confirmed: number;
      business_cleared_market_disagreed: number;
      business_missed_market_rose: number;
      inconclusive: number;
      no_market_data: number;
      pending_print: number;
    };
};

export type ReadLedger = {
  ok: boolean;
  region: string;
  generated_at: string;
  counts: ReadLedgerCounts;
  historical_counts?: ReadLedgerCounts;
  rule: { claim: string; score: string; seal: string; not_a_call: string; tolerance: string };
  rows: {
    symbol: string; read_at: string; structure_version: number | null; driver_id: string; driver_label: string | null; unit: string | null; kind: string | null;
    price_needs: number; trend: number | null; last_print: number | null; last_print_period: string | null; spot: number | null; digest: string;
    next_print: number | null; next_print_period: string | null; next_print_source: string | null; outcome: "pending" | "above" | "below" | "at"; scored_at: string | null;
    claim_mode?: "forward" | "historical_replay";
    next_print_published_at?: string | null;
    market_reaction?: {
      status: "pending_print" | "scored" | "pending_market_window" | "no_market_data" | "no_event_date" | string;
      classification: "pending_print" | "confirmed" | "business_cleared_market_disagreed" | "business_missed_market_rose" | "inconclusive" | "no_market_data" | string;
      event_date?: string | null;
      event_date_source?: "source_date" | "scored_at" | "period_end" | string | null;
      window_days?: number;
      entry_date?: string | null;
      exit_date?: string | null;
      stock_return?: number | null;
      benchmark_symbol?: string | null;
      benchmark_return?: number | null;
      excess_return?: number | null;
      basis?: "benchmark_adjusted" | "absolute" | string;
    };
  }[];
};

/** The read ledger: every read's claim per driver, sealed on the day, scored by the company's next print. */
export async function getReadLedger(region = "us", limit = 500, allDrivers = false): Promise<ReadLedger> {
  return fetchJsonNoAuth<ReadLedger>(`/engines/ledger/reads?region=${region}&limit=${limit}${allDrivers ? "&all_drivers=true" : ""}`, undefined, { timeoutMs: 30_000 });
}

export async function getPublicTrackRecord(region = "us") {
  return fetchJsonNoAuth<any>(`/engines/accuracy/track-record?region=${region}`, undefined, { timeoutMs: 60_000 });
}

/**
 * Phase 7.37 — public hit-rate aggregation for the /track-record page.
 * Returns bucketed hit rate, median return, beat-S&P rate, best/worst
 * calls, and the threshold methodology so the page can render the
 * methodology box from the same source of truth.
 */
export async function getTrackRecordSummary(horizon: "3mo" | "6mo" | "12mo" = "12mo", region = "us") {
  return fetchJsonNoAuth<any>(
    `/track-record/summary?horizon=${horizon}&region=${region}`,
    undefined,
    { timeoutMs: 30_000 },
  );
}

/** How a sealed anchor was timed relative to its outcome window (the forward-vs-backtest honesty guard). */
export type SealProvenance = "forward" | "backtest" | "unverified";
/** How an arm/book's LLM signals were generated (the current-LLM-only honesty guard). */
export type LlmProvenance = "llm_current" | "llm_dated" | "deterministic";

export type ForwardLedgerAnchor = {
  anchor_date: string;
  sealed_predictions: number;
  settled: number;
  matures_on: string;
  status: "sealed" | "matured" | "settled";
  provenance?: SealProvenance;
  commitment_digest: string | null;
  current_digest?: string | null;
  commitment_verified?: boolean | null;
  committed_at?: string | null;
};

export type ForwardLedgerArm = {
  model_version: string;
  reasoning_model: string;
  llm_provenance?: LlmProvenance;
  total_sealed: number;
  anchors: ForwardLedgerAnchor[];
  performance: { ensemble_ic?: { raw: number | null; orth_to_qv: number | null } } | null;
  performance_note: string | null;
};

export type ForwardGuard = { grace_days: number; rule: string };

export type ForwardLedgerRecord = {
  ok: boolean;
  horizon_days: number;
  as_of: string;
  maturity_cutoff: string;
  universe: string;
  arms: ForwardLedgerArm[];
  current_llm_model?: string;
  forward_guard?: ForwardGuard;
  methodology?: Record<string, string>;
  error?: string;
};

// ---- Book-level public record (the paper/prop book, forward-guarded, no weights) ----
export type BookPerf = {
  n_periods: number;
  sharpe?: number | null;
  ann_return?: number | null;
  ann_vol?: number | null;
  max_drawdown?: number | null;
  hit_rate?: number | null;
} | null;

export type BookAnchor = {
  anchor_date: string;
  n_positions: number;
  settled_positions: number;
  matures_on: string;
  status: "sealed" | "matured" | "settled";
  provenance: SealProvenance;
  commitment_digest: string | null;
  current_digest: string | null;
  commitment_verified: boolean | null;
  committed_at: string | null;
  book_return_365d: number | null;
};

export type BookRecordBook = {
  model_version: string;
  book_type: string;
  reasoning_model: string;
  llm_provenance: LlmProvenance;
  n_anchors: number;
  anchors: BookAnchor[];
  performance: BookPerf;
  backtest_performance: BookPerf;
  has_settled_backtest: boolean;
  performance_note: string | null;
};

export type BookPublicRecord = {
  ok: boolean;
  horizon_days: number;
  as_of: string;
  maturity_cutoff: string;
  universe: string;
  current_llm_model?: string;
  forward_guard?: ForwardGuard;
  books: BookRecordBook[];
  archival_backtest_books: BookRecordBook[];
  disclaimer?: string;
  error?: string;
};

/**
 * The paper/prop BOOK as a public, auditable record (Track-Along Gap 1). Serves pod roster,
 * per-anchor seal commitments + status, and FORWARD-sealed settled returns only — no position
 * weights (those are the Pro replication surface). Dated-LLM books are partitioned into
 * `archival_backtest_books` and never presented as the live forward record.
 */
export async function getBookPublicRecord(horizon = 365) {
  return fetchJsonNoAuth<BookPublicRecord>(
    `/track-record/book?horizon=${horizon}`,
    undefined,
    { timeoutMs: 30_000 },
  );
}

// ---- "Verify it yourself": the sealed signal rows + digest recipe (public) ----
export type AnchorRows = {
  ok: boolean;
  anchor_date: string;
  model_version: string;
  reasoning_model: string;
  llm_provenance: LlmProvenance;
  n: number;
  rows: Array<Record<string, number | string | null>>;
  current_digest: string | null;
  committed_digest: string | null;
  committed_at: string | null;
  commitment_verified: boolean | null;
  provenance: SealProvenance;
  digest_recipe: {
    hash: string;
    columns_prefix: string[];
    digest_columns: string[];
    float_format: string;
    field_delimiter: string;
    row_terminator: string;
    row_order: string;
    note: string;
  };
  error?: string;
};

/** The sealed prediction rows + exact SHA-256 recipe for one signal-ledger anchor, so a skeptic can
 * re-derive the digest and confirm nothing moved. Public; signal components only (never book weights). */
export async function getAnchorRows(anchor: string, modelVersion = "assumption_formation_ledger:frontier_v1") {
  return fetchJsonNoAuth<AnchorRows>(
    `/track-record/anchor-rows?anchor=${encodeURIComponent(anchor)}&model_version=${encodeURIComponent(modelVersion)}`,
    undefined,
    { timeoutMs: 30_000 },
  );
}

// ---- Paid (Pro-gated) Track-Along replication surface ----
export type ProxySleeve = {
  sleeve: string;
  book_pods: string[];
  etfs: [string, number][];
  fidelity: string;
  lost: string;
};
export type ProxyFidelity = {
  ok: boolean;
  window?: { start: string; end: string; months: number };
  priced_etfs?: string[];
  unpriced_etfs_omitted?: string[];
  proxy_performance?: Record<string, number | null>;
  spy_performance?: Record<string, number | null>;
  vs_sp500?: {
    beta_to_spy: number | null;
    correlation_to_spy: number | null;
    tracking_error_ann: number | null;
    ann_excess_return: number | null;
  };
  fidelity_gap?: { structural: string[]; omitted_pods: { pod: string; reason: string }[] };
  caveats?: string[];
  error?: string;
};
export type RetailProxy = {
  ok?: boolean;
  book_type: string;
  model_version: string;
  version: string;
  sleeves: ProxySleeve[];
  weights: Record<string, number>;
  n_etfs: number;
  total_weight: number;
  omitted_pods: { pod: string; reason: string }[];
  design_note: Record<string, string>;
  disclaimer: string;
  fidelity_backtest?: ProxyFidelity;
  not_advice?: string;
  error?: string;
};

export type BookPosition = { symbol: string; weight: number | null; sector: string | null };
export type BookPositions = {
  ok: boolean;
  book_type: string;
  model_version: string;
  anchor_date: string;
  provenance: SealProvenance;
  committed_at: string | null;
  commitment_digest: string | null;
  reasoning_model: string;
  llm_provenance: LlmProvenance;
  n: number;
  positions: BookPosition[];
  disclaimer: string;
  not_advice?: string;
  error?: string;
};

export type RebalanceChange = {
  symbol: string;
  change: "added" | "removed" | "increased" | "decreased";
  prev_weight: number;
  new_weight: number;
  delta: number;
};
export type BookRebalances = {
  ok: boolean;
  book_type: string;
  model_version: string;
  reasoning_model: string;
  llm_provenance: LlmProvenance;
  rebalances: { anchor_date: string; prev_anchor: string; n_changes: number; changes: RebalanceChange[] }[];
  not_advice?: string;
  error?: string;
};

/** The retail ETF-proxy kit + fidelity backtest (Pro). */
export async function getRetailProxy() {
  return fetchJson<RetailProxy>(`/track-along/proxy`, undefined, { timeoutMs: 30_000 });
}
/** Current target weights per name at the latest anchor for a book (Pro). */
export async function getBookPositions(bookType: string) {
  return fetchJson<BookPositions>(`/track-along/book/${encodeURIComponent(bookType)}/positions`, undefined, { timeoutMs: 30_000 });
}
/** The monthly rebalance diff timeline for a book (Pro). */
export async function getBookRebalances(bookType: string, limit = 6) {
  return fetchJson<BookRebalances>(`/track-along/book/${encodeURIComponent(bookType)}/rebalances?limit=${limit}`, undefined, { timeoutMs: 30_000 });
}

/**
 * The sealed forward ledger — public, no auth. Predictions are committed at
 * their anchor date (before the outcome exists) and each anchor carries a
 * SHA-256 digest so the record can be re-derived and checked later. Anchors
 * that have not matured report `sealed` and claim no performance.
 */
export async function getForwardLedgerRecord(horizon = 365) {
  return fetchJsonNoAuth<ForwardLedgerRecord>(
    `/track-record/forward-ledger?horizon=${horizon}`,
    undefined,
    { timeoutMs: 30_000 },
  );
}

// Phase 7.13 — `opsEvalDataReadiness` + `opsEvalFillGaps` removed (only
// the retired /evals page consumed them).

// Phase 7.13 — founder dashboard data sources
export async function opsLlmCost(days = 7, region = "us") {
  return fetchJsonOps<any>(`/engines/ops/llm-cost?days=${days}&region=${region}`, undefined, { timeoutMs: 60_000 });
}

export async function opsLlmJudgeRecent(days = 30, region = "us") {
  return fetchJsonOps<any>(`/engines/ops/llm-judge/recent?days=${days}&region=${region}`, undefined, { timeoutMs: 30_000 });
}

export async function opsPitBacktestRecent(region = "us") {
  return fetchJsonOps<any>(`/engines/ops/pit-backtest/recent?region=${region}`, undefined, { timeoutMs: 30_000 });
}

/** Phase Q8d (2026-05-13) — forward-PE accuracy backtest. Returns the
 *  Haiku-judge + quantitative-error aggregate from
 *  `forward_pe_backtest_runs`. Empty windows return
 *  `{ok: true, skipped: true, reason: ...}`. Surfaces on the founder
 *  dashboard under the eval suite for manual review. */
export async function opsForwardPeBacktestRecent(days = 30, region = "us") {
  return fetchJsonOps<any>(
    `/engines/ops/forward-pe-backtest/recent?days=${days}&region=${region}`,
    undefined,
    { timeoutMs: 30_000 },
  );
}

/** Section A — list every symbol with a fresh `lead_analyst:v1` row in the
 *  last `lookback_days` and report per-symbol prereq matrix + verdict +
 *  narrative source + F8 contract status. Used by /dashboard's
 *  "Latest pipeline cohort" panel. */
export async function opsLatestPipelineCohort(lookbackDays = 7, region = "us") {
  return fetchJsonOps<any>(
    `/engines/ops/eval/latest-pipeline-cohort?region=${region}&lookback_days=${lookbackDays}`,
    undefined,
    { timeoutMs: 60_000 },
  );
}

/** Section C — multi-horizon directional accuracy of LA-v2 POSITIVE/NEGATIVE
 *  calls vs benchmark. Returns hit-rate breakdowns at 30/60/90/180-day
 *  horizons. Used by /dashboard's "Forward prediction tracker" panel. */
export async function opsForwardPredictionAccuracy(benchmark = "SPY", region = "us") {
  return fetchJsonOps<any>(
    `/engines/ops/eval/forward-prediction-accuracy?region=${region}&benchmark=${benchmark}`,
    undefined,
    { timeoutMs: 60_000 },
  );
}

export async function opsStaleJobs(region = "us") {
  return fetchJsonOps<any>(`/engines/ops/stale-jobs?region=${region}`, undefined, { timeoutMs: 15_000 });
}

export async function opsCoveredUniverse(region = "us") {
  return fetchJsonOps<any>(`/engines/ops/covered-universe?region=${region}`, undefined, { timeoutMs: 30_000 });
}

// ── Additional engine endpoints ────────────────────────────────────────────

export async function getConsensusEstimates(symbol: string) {
  return fetchJson<any>(`/engines/consensus/${symbol}`);
}

export async function getEarningsCalendar(days = 14) {
  return fetchJson<any>(`/engines/earnings/calendar?days=${days}`);
}

export async function getEarningsPreview(symbol: string) {
  return fetchJson<any>(`/engines/earnings/${symbol}/preview`);
}

export async function getCatalystsCalendar(days = 30) {
  return fetchJson<any>(`/engines/catalysts/calendar?days=${days}`);
}

export async function getShortIdeas(limit = 10) {
  return fetchJson<any>(`/engines/analyst/short-ideas?limit=${limit}`);
}

export async function getUniverseTop(limit = 50) {
  return fetchJson<any>(`/engines/universe/top?limit=${limit}`);
}

export async function portfolioRiskBudget(accountId?: string) {
  const q = accountId ? `?account_id=${accountId}` : "";
  return fetchJson<any>(`/portfolio/risk-budget${q}`);
}

// ── ETF Analysis ───────────────────────────────────────────────────────────

export async function etfAnalysis(symbol: string, region?: string) {
  const qs = region ? `?region=${region}` : "";
  return fetchJson<import("./types").EtfAnalysisResponse>(`/engines/etf-analysis/${encodeURIComponent(symbol)}${qs}`);
}

// ── Treasury Yield Curve ──────────────────────────────────────────────────

export async function getTreasuryYieldCurve() {
  return fetchJson<{ ok: boolean; date: string | null; curve: { tenor: string; yield_pct: number }[] }>("/engines/treasury/yield-curve");
}

// ── Tax Intelligence ───────────────────────────────────────────────────────

export async function getTaxConfig() {
  return fetchJson<import("./types").TaxConfig>("/portfolio/tax/config");
}

export async function updateTaxConfig(config: Partial<import("./types").TaxConfig>) {
  return fetchJson<import("./types").TaxConfig>("/portfolio/tax/config", {
    method: "PUT",
    body: JSON.stringify(config),
  });
}

// ── Tax Profile (free for all tiers) ──────────────────────────────────────

export async function getTaxProfile() {
  return fetchJson<{ ok: boolean; citizenship: string; tax_residence: string; state?: string }>("/portfolio/tax/profile");
}

export async function saveTaxResidence(citizenship: string, taxResidence: string, state?: string) {
  return fetchJson<{ ok: boolean; citizenship: string; tax_residence: string; state?: string }>("/portfolio/tax/profile", {
    method: "PUT",
    body: JSON.stringify({ citizenship, tax_residence: taxResidence, ...(state != null ? { state } : {}) }),
  });
}

export async function getDerivedTaxRates(params: {
  tax_residence?: string; state?: string; filing_status?: string; income_bracket?: string;
}) {
  const qs = new URLSearchParams();
  if (params.tax_residence) qs.set("tax_residence", params.tax_residence);
  if (params.state) qs.set("state", params.state);
  if (params.filing_status) qs.set("filing_status", params.filing_status);
  if (params.income_bracket) qs.set("income_bracket", params.income_bracket);
  return fetchJson<Record<string, any>>(`/portfolio/tax/derived-rates?${qs.toString()}`);
}

export async function getTaxUnrealized(method: string = "fifo") {
  return fetchJson<import("./types").UnrealizedGainsResponse>(`/portfolio/tax/unrealized?method=${method}`);
}

export async function getTaxRealized(year?: number) {
  const qs = year ? `?year=${year}` : "";
  return fetchJson<import("./types").RealizedGainsResponse>(`/portfolio/tax/realized${qs}`);
}

export async function getTaxLiability() {
  return fetchJson<import("./types").TaxLiabilityResponse>("/portfolio/tax/liability");
}

export async function getTaxHarvestCandidates() {
  return fetchJson<import("./types").HarvestCandidatesResponse>("/portfolio/tax/harvest-candidates");
}

export async function getTaxWashSales() {
  return fetchJson<import("./types").WashSalesResponse>("/portfolio/tax/wash-sales");
}

export async function getUkCgt(taxYear?: number) {
  const qs = taxYear ? `?tax_year=${taxYear}` : "";
  return fetchJson<import("./types").UkCgtResponse>(`/portfolio/tax/uk-cgt${qs}`);
}

export async function getSection104Pools() {
  return fetchJson<import("./types").Section104PoolsResponse>("/portfolio/tax/section-104-pools");
}

// ── Feedback ────────────────────────────────────────────────────────────────

export async function sendFeedback(body: { category: string; message: string; page?: string }) {
  return fetchJson<{ ok: boolean }>("/feedback", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// ── Chat persistence ──────────────────────────────────────────────────────

export async function listChatSessions() {
  return fetchJson<{ ok: boolean; sessions: any[] }>("/advisor/chat/sessions", undefined, { directBackend: true });
}

export async function upsertChatSession(sessionId: string, data: { title?: string; last_message?: string; updated_at?: number }) {
  return fetchJson<{ ok: boolean }>(`/advisor/chat/sessions/${sessionId}`, {
    method: "PUT",
    body: JSON.stringify(data),
  }, { directBackend: true });
}

export async function deleteChatSession(sessionId: string) {
  return fetchJson<{ ok: boolean }>(`/advisor/chat/sessions/${sessionId}`, { method: "DELETE" }, { directBackend: true });
}

export async function getChatMessages(sessionId: string) {
  return fetchJson<{ ok: boolean; messages: any[] }>(`/advisor/chat/sessions/${sessionId}/messages`, undefined, { directBackend: true });
}

export async function upsertChatMessages(sessionId: string, messages: any[]) {
  return fetchJson<{ ok: boolean; count: number }>(`/advisor/chat/sessions/${sessionId}/messages`, {
    method: "PUT",
    body: JSON.stringify({ messages }),
  }, { directBackend: true });
}

export async function fetchPriceSnapshot(symbol: string) {
  return fetchJson<{ ok: boolean; symbol: string; price_snapshot: any }>(`/engines/price-snapshot/${symbol}`);
}

/* Wallet (Phase 7.45 — pay-per-use) */
export type WalletSnapshot = {
  balance_cents: number;
  balance_usd: number;
  monthly_free_runs: number;
  last_refill_ts: string | null;
  lifetime_topped_up_cents: number;
  lifetime_spent_cents: number;
  analysis_cost_cents: number;
  enforcement_enabled: boolean;
};

export type WalletLedgerEntry = {
  id: number;
  ts: string;
  delta_cents: number;
  free_runs_delta: number;
  balance_cents_after: number;
  free_runs_after: number;
  reason: string;
  ref_type: string | null;
  ref_id: string | null;
  metadata: Record<string, any> | null;
};

export type WalletConfig = {
  analysis_cost_cents: number;
  min_topup_cents: number;
  max_topup_cents: number;
  enforcement_enabled: boolean;
};

export async function getWalletBalance() {
  return fetchJson<WalletSnapshot>("/wallet/balance");
}

export async function getWalletHistory(limit = 50) {
  return fetchJson<{ count: number; entries: WalletLedgerEntry[] }>(`/wallet/history?limit=${limit}`);
}

export async function getWalletConfig() {
  return fetchJson<WalletConfig>("/wallet/config");
}

export async function createWalletTopup(amountCents: number, successUrl: string, cancelUrl: string) {
  return fetchJson<{ url: string }>("/wallet/topup", {
    method: "POST",
    body: JSON.stringify({
      amount_cents: Math.round(amountCents),
      success_url: successUrl,
      cancel_url: cancelUrl,
    }),
  });
}

export async function sectorResearch() {
  return fetchJson<any>("/engines/sector-research");
}

export async function sectorDetail(sector: string) {
  return fetchJson<any>(`/engines/sector-research/${encodeURIComponent(sector)}`);
}

// ── Live DCF Recalc ─────────────────────────────────────────────────

export type DCFRecalcResult = {
  ok: boolean;
  symbol: string;
  scenario: string;
  implied_price: number | null;
  current_price: number | null;
  upside_pct: number | null;
  revenue_cagr: number | null;
  ebitda_margin_y5: number | null;
  wacc_used: number;
  terminal_value: number | null;
  fcf_projections: number[] | null;
  /** Dawo's current values for the full-numeric inputs (seed for Advanced inputs). */
  baseline?: Record<string, number> | null;
  overrides_applied: Record<string, number | number[]>;
  /** The post-rail assumptions the DCF actually priced. */
  effective_assumptions?: Record<string, number | null>;
  error?: string;
};

export async function recalcDCF(
  symbol: string,
  scenario: string,
  // number[] for per-year arrays (growth_path / margin_path).
  overrides: Record<string, number | number[]>,
): Promise<DCFRecalcResult> {
  return fetchJson<DCFRecalcResult>("/engines/valuation/dcf-recalc", {
    method: "POST",
    body: JSON.stringify({ symbol, scenario, overrides }),
  });
}

// Interactive Valuation (Phase 1) — live re-blend of the analyst's persisted
// per-method scenario prices. Zero model runs (pure arithmetic on the backend);
// mirrors recalcDCF. `mode` selects which input the user is changing:
//   'reweight'      — new method weights (DCF / Fwd P/E / peer / PT / PEG)
//   'reprobability' — new bull/base/bear probabilities
export async function blendValuation(
  symbol: string,
  opts: {
    methodWeights?: Record<string, number>;
    probabilities?: Record<string, number>;
    /** reassume: {scenario: {assumption_overrides: {param: value}}} — only the
     *  parameters the user actually changed. */
    scenarios?: Record<string, { assumption_overrides: Record<string, number> }>;
    /** Catalyst layer — {driver_name: probability 0-1}. Additive EV overlay
     *  applied on top of the composed expected price (Idea Lab unification).
     *  Empty/absent → output unchanged. */
    driverOverrides?: Record<string, number>;
    mode?: "reweight" | "reprobability" | "reassume";
  } = {},
): Promise<import("./symbolTypes").BlendResult> {
  return fetchJson<import("./symbolTypes").BlendResult>("/engines/valuation/blend", {
    method: "POST",
    body: JSON.stringify({
      symbol,
      mode: opts.mode ?? "reweight",
      method_weights: opts.methodWeights ?? null,
      probabilities: opts.probabilities ?? null,
      scenarios: opts.scenarios ?? null,
      driver_overrides: opts.driverOverrides ?? null,
    }),
  });
}

// ── XE UX Phase C2 — Expectations-Engine driver reprice ("form your own view")
// Re-price the engine's DETERMINISTIC MC-DCF with the user's ABSOLUTE driver
// overrides (growth_y1 | growth_2_5 | margin | terminal | wacc) → the user's
// fair-value distribution + Dawo's PUBLISHED posterior + per-driver clamp/sigma
// info. Mirrors blendValuation; Pro-gated; ship-dark (returns invertible:false,
// reason:'ship_dark' until XE_REPRICE_ENABLED). A 403 surfaces by letting
// fetchJson throw (caller catches); a soft backend failure returns ok:false.
export type XeRepriceResult = {
  ok: boolean;
  invertible?: boolean;
  symbol?: string;
  spot?: number | null;
  reason?: string;
  dawo?: {
    quantiles?: { p10?: number | null; p50?: number | null; p90?: number | null };
    expected_return?: Record<string, number | null> | null;
  } | null;
  user?: {
    quantiles?: { p10?: number | null; p50?: number | null; p90?: number | null };
    mean?: number | null;
    expected_return?: Record<string, number | null> | null;
  } | null;
  applied_overrides?: Record<string, number>;
  clamped?: Record<string, string>;
  sigma_distance?: Record<string, number>;
  deltas?: { p50_pct?: number; upside_pct?: number };
  error?: string;
};

export async function xeReprice(
  symbol: string,
  opts: {
    /** ABSOLUTE driver target means keyed by engine driver
     *  (growth_y1 | growth_2_5 | margin | terminal | wacc). */
    driverOverrides?: Record<string, number>;
    /** 'absolute' (target level, default) or 'sigma' (z-delta off the prior). */
    units?: "absolute" | "sigma";
  } = {},
): Promise<XeRepriceResult> {
  return fetchJson<XeRepriceResult>("/engines/valuation/xe-reprice", {
    method: "POST",
    body: JSON.stringify({
      symbol,
      driver_overrides: opts.driverOverrides ?? {},
      units: opts.units ?? "absolute",
    }),
  });
}

// ── Run simulation (on-demand server Monte Carlo) ───────────────
// Idea Lab — fire a REAL server Monte Carlo over the user's EDITED assumptions
// (the live pin shows a client-side estimate while dragging; this swaps it for
// the real curve on demand). Same body shape as blendValuation, so the real
// simulation is consistent with the cards' repriced bear/base/bull. Pro-gated:
// a 403/404 surfaces by letting fetchJson throw (the caller catches); a soft
// backend failure returns ok:false.
export async function runMonteCarlo(
  symbol: string,
  opts: {
    methodWeights?: Record<string, number>;
    probabilities?: Record<string, number>;
    scenarios?: Record<string, { assumption_overrides: Record<string, number> }>;
    driverOverrides?: Record<string, number>;
    mode?: "reweight" | "reprobability" | "reassume";
  } = {},
): Promise<import("./symbolTypes").UserMonteCarloResult> {
  return fetchJson<import("./symbolTypes").UserMonteCarloResult>("/engines/valuation/monte-carlo", {
    method: "POST",
    body: JSON.stringify({
      symbol,
      mode: opts.mode ?? "reassume",
      method_weights: opts.methodWeights ?? null,
      probabilities: opts.probabilities ?? null,
      scenarios: opts.scenarios ?? null,
      driver_overrides: opts.driverOverrides ?? null,
    }),
  });
}

// ── Compare to Dawo (in-app diff) ───────────────────────────────
// Diff the user's edited base-case assumptions against Dawo's analyst base and
// reprice — the same `compare_my_assumptions` result the Excel round-trip
// returns, but with no download/upload. Rendered by ModelDiffCard.
export type AssumptionDiff = {
  key: string;
  label: string;
  analyst_value: number | null;
  your_value: number;
  is_pct?: boolean;
  direction?: "higher" | "lower" | null;
  /** Catalyst-odds path only: $ EV contribution = (your − Dawo) × magnitude. */
  contribution?: number;
};

export type CompareResult = {
  ok?: boolean;
  symbol?: string;
  matches?: boolean;
  diffs?: AssumptionDiff[];
  analyst_expected?: number | null;
  new_expected?: number | null;
  answer?: string;
  overrides?: { scenario?: string; deltas?: Record<string, number>; label?: string };
  /** Catalyst-odds path only: per-driver EV contributions. */
  contributions?: { name: string; baseline_prob: number; your_prob: number; magnitude_dollar: number; contribution: number }[];
  /** Idea Lab unified-blend path only: the user's repriced scenario ladder
   *  (anchored per-scenario display prices). Null for scenarios the user didn't
   *  move (e.g. driver-only edits) — the Your card falls back to Dawo's ladder. */
  your_bear?: number | null;
  your_base?: number | null;
  your_bull?: number | null;
  error?: string;
  reason?: string;
};

/** Catalyst-odds "Compare to Dawo": re-set named drivers' likelihoods and
 *  reprice the expected value via the EV overlay. Returns the same CompareResult
 *  shape (diffs carry an extra per-row `contribution`). */
export async function driverCompare(
  symbol: string,
  driverOverrides: Record<string, number>,
): Promise<CompareResult> {
  return fetchJson<CompareResult>("/engines/valuation/driver-compare", {
    method: "POST",
    body: JSON.stringify({ symbol: symbol.trim().toUpperCase(), driver_overrides: driverOverrides }),
  });
}

/** Compare the user's edited assumptions (canonical paramKeys, only-changed is
 *  fine) to Dawo's base case and reprice. `save` is off by default — Compare is
 *  informational, not a "Save my model" action. */
export async function compareAssumptions(
  symbol: string,
  assumptions: Record<string, number>,
  opts: { save?: boolean } = {},
): Promise<CompareResult> {
  return fetchJson<CompareResult>("/engines/valuation/compare", {
    method: "POST",
    body: JSON.stringify({ symbol: symbol.trim().toUpperCase(), assumptions, save: opts.save ?? false }),
  });
}

// ── Valuation edits (persist "my model") ────────────────────────
export type SavedValuationEdits = {
  found?: boolean;
  symbol?: string;
  assumptions?: Record<string, Record<string, number>> | null;
  method_weights?: Record<string, number> | null;
  probabilities?: Record<string, number> | null;
  updated_at?: string | null;
};

/** Persist the user's reworked valuation for a symbol ("Save my model"). Empty edits clears it. */
export async function saveValuationEdits(
  symbol: string,
  edits: { assumptions?: unknown; method_weights?: unknown; probabilities?: unknown },
): Promise<{ ok?: boolean; symbol?: string; error?: string }> {
  const sym = symbol.trim().toUpperCase();
  return fetchJson(`/engines/valuation-edits/${encodeURIComponent(sym)}`, {
    method: "POST",
    body: JSON.stringify(edits),
  });
}

/** Fetch the user's saved valuation edits for a symbol (rehydrate the editors). */
export async function getValuationEdits(symbol: string): Promise<SavedValuationEdits> {
  const sym = symbol.trim().toUpperCase();
  return fetchJson(`/engines/valuation-edits/${encodeURIComponent(sym)}`);
}

// ── Authored conviction (ACC Phase 0 — "confident hold, because →") ─────
// Records a user-authored conviction artifact: the *capture* step of the
// Answer→Capture→Revisit→Compound loop. Authed, NOT Pro-gated (it's the
// user's own data). The server 400s on an empty `reason`.

/** What this caller may do.
 *
 *  Readable without an account, deliberately: an anonymous visitor gets the
 *  honest answer about what is open and what an account is for. Everything is
 *  free during beta — `available` is about ownership, not payment.
 */
export type Entitlements = {
  ok: boolean;
  model: string;
  everything_free: boolean;
  authenticated: boolean;
  anonymous_features: string[];
  account_features: string[];
  /** The single feature that needs the email address rather than just an account. */
  email_required_for: string;
  available: Record<string, boolean>;
  conviction: {
    capacity: number | null;   // null = unlimited
    held: number | null;
    at_capacity?: boolean;
  } | null;
};

/** A diagnosis of a portfolio typed from memory. No account needed. */
export type SketchDiagnosis = {
  ok: boolean;
  holdings: {
    symbol: string; weight: number;
    sector: string | null; country: string | null; asset_class: string | null;
  }[];
  count: number;
  concentration: {
    largest_symbol: string; largest_weight: number;
    band: string; note: string; top_three_share: number;
  };
  by_asset_class: Record<string, number>;
  by_sector: Record<string, number>;
  by_country: Record<string, number>;
  unplaced: { symbols: string[]; share: number; note: string | null };
  standouts: { kind: string; share: number; subject: string; fact: string }[];
  first_question: { about: string; question: string; why_this_one: string } | null;
  cannot_say: string[];
  notes: string[];
};

export async function diagnoseSketch(
  holdings: { symbol: string; weight: number }[],
): Promise<SketchDiagnosis> {
  return fetchJson(
    "/transition/diagnose/sketch",
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ holdings }) },
    { requireAuth: false },
  );
}

export async function getEntitlements(): Promise<Entitlements> {
  return fetchJson("/engines/entitlements", undefined, { requireAuth: false });
}

/** Append a user-authored conviction artifact for a symbol. `reason` is required. */
export async function recordExaminedConviction(
  body: ExaminedConviction,
): Promise<{ ok: boolean; symbol?: string; error?: string }> {
  return fetchJson(
    "/engines/thesis/examined-conviction",
    { method: "POST", body: JSON.stringify(body) },
    { directBackend: true, timeoutMs: 10_000 },
  );
}

// ── XE UX Phase C3 — the engine's bear trigger as a ready-to-adopt revisit
// condition, so the capture UI can pre-fill "watch for X" (a machine-resolvable
// falsifier). Authed, NOT Pro-gated. Returns {ok, suggestion|null}; absence
// (legacy row / burn-in) is a valid state (suggestion: null), never a 404.
export type SuggestedRevisit = {
  metric: string | null;
  comparator: string | null;
  threshold: number | null;
  unit: string | null;
  deadline: string | null;
  prose: string | null;
  source_run_ts?: string | null;
  kind?: string;
};

export async function getSuggestedRevisit(
  symbol: string,
  region = "us",
): Promise<{ ok: boolean; symbol?: string; suggestion?: SuggestedRevisit | null }> {
  const sym = symbol.trim().toUpperCase();
  return fetchJson(
    `/engines/thesis/suggested-revisit/${encodeURIComponent(sym)}?region=${encodeURIComponent(region)}`,
    undefined,
    { directBackend: true, timeoutMs: 10_000 },
  );
}

/** The user's current ACC (share of portfolio under an authored conviction). */
export async function getAcc(region = "us"): Promise<ACCSummary> {
  return fetchJson(
    `/engines/thesis/acc?region=${encodeURIComponent(region)}`,
    undefined,
    { directBackend: true, timeoutMs: 10_000 },
  );
}

export type PortfolioAgentReview = {
  verdict: "KEEP" | "REBALANCE" | "PIVOT" | null;
  the_one_thing: string | null;
  confidence: number | null;
  rationale: string | null;
  portfolio_bear_case: string | null;
  priorities: string[];
  cross_holding_conflicts: string[];
  run_ts: string | null;
  source: string;
};

/** The holistic Portfolio Review Agent verdict (KEEP/REBALANCE/PIVOT). Pro-gated;
 *  {ok:false, reason:'no_review_yet'} until the agent has run for the user. */
export async function getPortfolioAgentReview(
  region = "us",
): Promise<{ ok: boolean; reason?: string; review?: PortfolioAgentReview }> {
  return fetchJson(
    `/portfolio/agent-review?region=${encodeURIComponent(region)}`,
    undefined,
    { directBackend: true, timeoutMs: 10_000, soft404: true },
  );
}

export type AgentStageEvent = { index: number; label: string | null; name: string | null; total: number | null };

/** On-demand trigger for the Portfolio Review Agent — runs it server-side and
 *  streams stages live, then the verdict. Returns an abort fn. Pro-gated. */
export function streamPortfolioReview(
  callbacks: {
    onStage?: (s: AgentStageEvent) => void;
    onVerdict?: (v: PortfolioAgentReview) => void;
    onError?: (reason: string) => void;
    onDone?: () => void;
  },
  region = "us",
): () => void {
  const controller = new AbortController();
  let aborted = false;
  (async () => {
    try {
      const headers: Record<string, string> = { Accept: "text/event-stream", "Content-Type": "application/json" };
      const { data: { session } } = await supabase.auth.getSession();
      const demoToken = activeDemoToken();
      const bearer = session?.access_token ?? demoToken;
      if (bearer) headers["Authorization"] = `Bearer ${bearer}`;
      const res = await fetch(`${STREAM_BASE}/portfolio/agent-review/run?region=${encodeURIComponent(region)}`, {
        method: "POST", headers, signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        callbacks.onError?.(res.status === 403 ? "pro_required" : `http_${res.status}`);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done || aborted) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const ev = JSON.parse(line.slice(6));
            if (ev.type === "stage") callbacks.onStage?.(ev);
            else if (ev.type === "verdict") callbacks.onVerdict?.(ev.verdict);
            else if (ev.type === "error") callbacks.onError?.(ev.reason || "error");
            else if (ev.type === "done") { callbacks.onDone?.(); return; }
          } catch { /* skip malformed */ }
        }
      }
      if (!aborted) callbacks.onDone?.();
    } catch (err: unknown) {
      if (!aborted) callbacks.onError?.(err instanceof Error ? err.message : "stream failed");
    }
  })();
  return () => { aborted = true; controller.abort(); };
}

export type DeployVerificationVerdict = {
  verdict: "PROCEED" | "ADJUST" | "RECONSIDER" | null;
  plan_risks: string[];
  sizing_critique: string | null;
  worst_case_drawdown: string | null;
  regime_fit: string | null;
  rationale: string | null;
};

/** B3 — adversarially pressure-test a proposed allocation before capture. Runs
 *  the Deploy Verification agent synchronously (~10-30s). Pro-gated. */
export async function runDeployVerification(
  plan: unknown,
  allocationBatchId?: string,
): Promise<{ ok: boolean; reason?: string; verdict?: DeployVerificationVerdict }> {
  return fetchJson(
    `/engines/deploy/verify`,
    { method: "POST", body: JSON.stringify({ plan, allocation_batch_id: allocationBatchId }) },
    { directBackend: true, timeoutMs: 120_000, soft404: true },
  );
}

export type DeployVerifyStage = { index: number; label: string | null; name: string | null; total: number | null };

/** Streaming variant — runs the agent in a worker thread server-side and streams
 *  its stages live, then the verdict. Returns an abort fn. */
export function streamDeployVerification(
  plan: unknown,
  callbacks: {
    onStage?: (s: DeployVerifyStage) => void;
    onVerdict?: (v: DeployVerificationVerdict) => void;
    onError?: (reason: string) => void;
    onDone?: () => void;
  },
  allocationBatchId?: string,
): () => void {
  const controller = new AbortController();
  let aborted = false;
  (async () => {
    try {
      const headers: Record<string, string> = { Accept: "text/event-stream", "Content-Type": "application/json" };
      const { data: { session } } = await supabase.auth.getSession();
      const demoToken = activeDemoToken();
      const bearer = session?.access_token ?? demoToken;
      if (bearer) headers["Authorization"] = `Bearer ${bearer}`;
      const res = await fetch(`${STREAM_BASE}/engines/deploy/verify-stream`, {
        method: "POST",
        headers,
        body: JSON.stringify({ plan, allocation_batch_id: allocationBatchId }),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        callbacks.onError?.(res.status === 403 ? "pro_required" : `http_${res.status}`);
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done || aborted) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const ev = JSON.parse(line.slice(6));
            if (ev.type === "stage") callbacks.onStage?.(ev);
            else if (ev.type === "verdict") callbacks.onVerdict?.(ev.verdict);
            else if (ev.type === "error") callbacks.onError?.(ev.reason || "error");
            else if (ev.type === "done") { callbacks.onDone?.(); return; }
          } catch { /* skip malformed */ }
        }
      }
      if (!aborted) callbacks.onDone?.();
    } catch (err: unknown) {
      if (!aborted) callbacks.onError?.(err instanceof Error ? err.message : "stream failed");
    }
  })();
  return () => { aborted = true; controller.abort(); };
}

export type MarketRead = {
  regime: string | null;
  regime_confidence: string | null;
  thesis: string | null;
  variant_vs_consensus: string | null;
  market_bear_case: string | null;
  favored_sectors: string[];
  avoided_sectors: string[];
  name_shortlist: string[];
  run_ts: string | null;
  source: string;
};

/** The Top-Down Orchestrator's persisted market read (regime → favored sectors
 *  → name shortlist). Region-level; {ok:false, reason:'no_read_yet'} until run. */
export async function getMarketRead(
  region = "us",
): Promise<{ ok: boolean; reason?: string; read?: MarketRead }> {
  return fetchJson(
    `/engines/market/read?region=${encodeURIComponent(region)}`,
    undefined,
    { directBackend: true, timeoutMs: 10_000, soft404: true },
  );
}

// ── Themes: comprehension discovery surface (research-not-advice) ──────────
// The `NEXT_PUBLIC_THEME_DEV_SAMPLE=1` flag (default off, dev-only) serves a bundled
// sample when the backend route is absent (e.g. previewing against a backend that hasn't
// deployed the theme engine yet) so the surface can be built/verified offline. It NEVER
// activates in prod (flag defaults off) and only fills in when the real call returns null.
const THEME_DEV_SAMPLE = process.env.NEXT_PUBLIC_THEME_DEV_SAMPLE === "1";

/** Curated catalog of durable secular themes + per-theme freshness. Research, not advice. */
export async function getThemes(): Promise<import("./types").ThemesResponse> {
  const r = await fetchJson<import("./types").ThemesResponse>(
    `/engines/themes`,
    undefined,
    { directBackend: true, timeoutMs: 10_000, soft404: true },
  );
  if ((!r || !r.ok) && THEME_DEV_SAMPLE) {
    const { THEME_SAMPLE_CATALOG } = await import("./themeDevSample");
    return { ok: true, themes: THEME_SAMPLE_CATALOG, disclaimer: THEME_SAMPLE_DISCLAIMER };
  }
  return r || { ok: false, themes: [] };
}

/** Full verified analysis for one catalog theme (value-chain map + exposed + second-order
 *  + crowded down-rank + mechanism + falsifiers). `soft404 → null` for unknown/undeployed. */
export async function getThemeDetail(slug: string): Promise<import("./types").ThemeDetail | null> {
  const r = await fetchJson<import("./types").ThemeDetail>(
    `/engines/themes/${encodeURIComponent(slug)}`,
    undefined,
    { directBackend: true, timeoutMs: 20_000, soft404: true },
  );
  if ((!r || !r.ok) && THEME_DEV_SAMPLE) {
    const { THEME_SAMPLE_DETAIL } = await import("./themeDevSample");
    return THEME_SAMPLE_DETAIL[slug] || null;
  }
  return r;
}

const THEME_SAMPLE_DISCLAIMER =
  "Research, not advice. Themes and companies to EXAMINE — not recommendations to buy. Baskets, not single names. A human forms the conviction.";

/** A2 — queue a mid-stream steering redirect for a running agentic analysis,
 *  targeting the stream's nonce (from the 'stream_id' meta event). Fire-and-
 *  forget; the loop folds it in at the next iteration. */
export async function sendSteerMessage(
  streamId: string,
  message: string,
): Promise<{ ok: boolean; reason?: string }> {
  return fetchJson(
    `/advisor/steer/${encodeURIComponent(streamId)}`,
    { method: "POST", body: JSON.stringify({ message }) },
    { directBackend: true, timeoutMs: 8_000 },
  );
}

// ── The visible conviction record (ACC M1) ──────────────────────────────
// Reads the user's *own* authored calls back out: per-symbol history (the
// "Your calls on {SYM}" block on the Brief) + the portfolio "open questions"
// (held positions with no fresh authored conviction — the reason to return).
// Both authed, NOT Pro-gated — it's the user's own record, not advice.

/** The user's authored calls on one symbol, newest first. */
export async function getExaminedConvictions(
  symbol: string,
): Promise<ExaminedConvictionsResponse> {
  const sym = symbol.trim().toUpperCase();
  return fetchJson(
    `/engines/thesis/examined-conviction/${encodeURIComponent(sym)}`,
    undefined,
    { directBackend: true, timeoutMs: 10_000 },
  );
}

/** Held positions with no fresh authored conviction (biggest open question first). */
export async function getOpenQuestions(): Promise<OpenQuestions> {
  return fetchJson(
    "/engines/thesis/open-questions",
    undefined,
    { directBackend: true, timeoutMs: 10_000 },
  );
}

export type SensitivityGrid = {
  ok: boolean;
  symbol: string;
  current_price: number | null;
  wacc_values: number[];
  tg_values: number[];
  grid: (number | null)[][];
  base_wacc_pct: number;
  error?: string;
};

// ── Saved Analyses ──────────────────────────────────────────────

export async function saveAnalysis(symbol: string | null, title: string, data: any) {
  return fetchJson<{ ok: boolean }>("/portfolio/saved-analyses", {
    method: "POST",
    body: JSON.stringify({ symbol, title, data, source: "terminal" }),
  });
}

export async function listSavedAnalyses(limit = 50) {
  return fetchJson<any[]>(`/portfolio/saved-analyses?limit=${limit}`);
}

export async function deleteSavedAnalysis(id: number) {
  return fetchJson<{ ok: boolean }>(`/portfolio/saved-analyses/${id}`, { method: "DELETE" });
}

export async function dcfSensitivity(
  symbol: string,
  scenario?: string,
): Promise<SensitivityGrid> {
  return fetchJson<SensitivityGrid>("/engines/valuation/dcf-sensitivity", {
    method: "POST",
    body: JSON.stringify({ symbol, scenario: scenario || "base" }),
  });
}

// ── IPO Research ────────────────────────────────────────────────────────────

export async function ipoCalendar(
  daysAhead = 90,
  daysBack = 90,
) {
  return fetchJson<import("./types").IpoCalendarResponse>(
    `/engines/ipo/calendar?days_ahead=${daysAhead}&days_back=${daysBack}`,
  );
}

export async function ipoResearch(symbol: string) {
  return fetchJson<import("./types").IpoResearch>(
    `/engines/ipo/research/${encodeURIComponent(symbol)}`,
  );
}

export async function ipoInfo(symbol: string) {
  return fetchJson<import("./types").IpoCalendarEntry>(
    `/engines/ipo/info/${encodeURIComponent(symbol)}`,
  );
}

export async function ipoPeers(symbol: string) {
  return fetchJson<import("./types").IpoPeersResponse>(
    `/engines/ipo/peers/${encodeURIComponent(symbol)}`,
  );
}

export async function triggerIpoAnalysis(symbol: string) {
  return fetchJson<{ ok: boolean; view?: string; error?: string }>(
    `/engines/ipo/analyze/${encodeURIComponent(symbol)}`,
    { method: "POST" },
  );
}

export async function ipoProspectus(symbol: string) {
  return fetchJson<Record<string, unknown>>(
    `/engines/ipo/prospectus/${encodeURIComponent(symbol)}`,
  );
}

export async function ipoS1Filings() {
  return fetchJson<{ ok: boolean; filings: import("./types").IpoCalendarEntry[] }>(
    "/engines/ipo/s1-filings",
  );
}

export async function ipoWatchlist() {
  return fetchJson<{ ok: boolean; entries: import("./types").IpoWatchlistEntry[] }>(
    "/engines/ipo/watchlist",
  );
}

export async function ipoWatchlistAdd(entry: Partial<import("./types").IpoWatchlistEntry>) {
  return fetchJson<{ ok: boolean }>("/engines/ipo/watchlist", {
    method: "POST",
    body: JSON.stringify(entry),
  });
}

export async function ipoWatchlistSeed() {
  return fetchJson<{ ok: boolean; count: number }>(
    "/engines/ipo/watchlist/seed",
    { method: "POST" },
  );
}

// ── Transition plan ─────────────────────────────────────────────────────────
// The product's spine: one plan object, six stages, every screen a view of it.
// Note there is deliberately no "suggest a target" call. The target is always
// authored by the person and travels in the request body.

export type AssetClass = "equity" | "bond_long" | "bill";

export type PositionHolding = {
  symbol: string;
  account_id: string | null;
  quantity: number;
  average_cost: number;
  market_price: number;
  market_value: number;
  cost_basis: number;
  unrealised_gain: number | null;
  currency: string;
  weight: number;
};

export type PositionSnapshot = {
  /** Held with a quantity but no market value; not in total_value (register 35). */
  unpriced?: { symbol: string; quantity: number }[];
  ok: boolean;
  captured_at: string;
  total_value: number;
  holding_count: number;
  holdings: PositionHolding[];
  concentration: {
    largest_symbol: string | null;
    largest_weight: number | null;
    top_three_weight: number;
    band: string;
    note: string;
  };
  by_currency: Record<string, { value: number; weight: number }>;
};

export type TransitionPlan = {
  id: number;
  name: string;
  stage: "position" | "choices" | "compare" | "target" | "path" | "tracking";
  account_id: string | null;
  residence: string | null;
  base_currency: string;
  position: PositionSnapshot | null;
  target: {
    risk_point: string | null;
    name: string | null;
    weights: Record<string, number>;
    position_targets?: Record<string, number>;
    equity_share: number;
    vocabulary: "sleeves" | "lab_assets";
    source: "researched_point" | "lab_mix";
    authored_by: string;
    authored_at: string;
  } | null;
  rationale: string | null;
  created_at: string;
  updated_at: string;
};

export type RollingWindow = {
  horizon_years: number;
  windows: number;
  worst_annualised: number;
  p25_annualised: number;
  median_annualised: number;
  p75_annualised: number;
  best_annualised: number;
  windows_ending_below_start: number;
  share_ending_below_start: number;
  worst_window: { start_year: number; end_year: number };
  best_window: { start_year: number; end_year: number };
};

export type AllocationEvidence = {
  ok: boolean;
  country: string;
  basis: "real" | "nominal";
  weights: Record<string, number>;
  period: { year_min: number; year_max: number; observations: number; gaps: any[] };
  annualised_return: number;
  volatility: number;
  worst_year: { year: number; return: number };
  best_year: { year: number; return: number };
  drawdown: {
    max_drawdown: number;
    peak_year: number | null;
    trough_year: number | null;
    recovery_year: number | null;
    years_to_recover: number | null;
    recovered: boolean;
  };
  rolling: RollingWindow[];
  extreme_years: { year: number; return: number }[];
  measurement_notes: string[];
};

export type TransitionRoute = {
  years: number;
  label: string;
  steps: {
    step_index: number;
    tax_year: number;
    sales: any[];
    proceeds: number;
    realised_gain: number;
    gains_breakdown: Record<string, number>;
    estimated_tax: number | null;
    tax_note: string | null;
    transaction_cost: number;
    net_proceeds: number;
  }[];
  total_proceeds: number;
  total_transaction_cost: number;
  total_net_proceeds: number;
  cost_bps: number;
  cost_basis_method: "lot_selection" | "section_104_pool";
  total_realised_gain: number;
  total_estimated_tax: number | null;
  total_cost_of_route: number | null;
  tax_fully_estimated: boolean;
  unfilled_amount: number;
  exposure_note: string;
};

export type TransitionPath = {
  ok: boolean;
  plan_id: number;
  residence: string | null;
  gap: {
    total_value: number;
    legs: {
      asset_class: string;
      /** Present on a single-name leg: the company above the policy's limit. */
      symbol?: string;
      label?: string;
      kind?: string;
      class_of?: string | null;
      current_value: number;
      current_weight: number;
      target_weight: number;
      target_value: number;
      delta_value: number;
    }[];
    reduce: any[];
    name_reductions?: any[];
    single_name_limit?: number | null;
    position_targets?: Record<string, number>;
    increase: any[];
  };
  routes: TransitionRoute[];
  already_at_target: boolean;
  target_translation?: PointTranslation | null;
  lots_approaching_long_term: {
    symbol: string;
    lot_id: string;
    market_value: number;
    unrealised_gain: number;
    days_to_long_term: number;
    acquired: string | null;
  }[];
  cross_border_flags: {
    regime: string;
    applies_to: string;
    consequence: string;
    computed_by: string | null;
    applied?: boolean;
    how?: string;
    not_applied?: string;
  }[];
  wash_sales: {
    applies: boolean;
    reason?: string;
    regime?: string;
    rule?: string;
    window_days?: number;
    already_disallowed?: {
      symbol: string;
      loss_at_stake: number;
      purchases_in_window: { trade_date: string; quantity: number; price: number }[];
      consequence: string;
      earliest_clean_sale_date: string;
    }[];
    losses_to_protect?: { symbol: string; loss_at_stake: number; tax_year: number }[];
    constraint?: string | null;
    not_checked?: string;
  };
  cost_assumption: { bps: number; note: string; excluded: string };
  currency: {
    tax_currency: string;
    converted: string[];
    excluded_lots: {
      symbol: string;
      lot_id: string;
      native_currency: string | null;
      acquired: string | null;
      market_value_native: number;
      reason: string;
    }[];
    note: string | null;
    excluded_note: string | null;
  };
  tax_currency: string;
  measurement_notes: string[];
};

export type RiskPoint = {
  point: string;
  name: string;
  gist: string | null;
  target_volatility_hint: number;
  sleeves: Record<string, number>;
  equity_share: number;
  deep_proxy: Record<string, number> | null;
  deep_history: {
    countries: number;
    deepest_real_drawdown_median: number | null;
    deepest_real_drawdown_worst: number | null;
    deepest_real_drawdown_best: number | null;
    recovery_years_median: number | null;
    recovery_years_worst: number | null;
    recovery_years_censored_worst: number | null;
  } | null;
  modern: {
    annualised_return: number | null;
    volatility: number | null;
    max_drawdown: number | null;
    recovery_months: number | null;
    expected_shortfall_5pct: number | null;
    annual_turnover: number | null;
    annual_trading_cost: number | null;
    variants: number | null;
  } | null;
};

export type EvidenceLayer = {
  name: string;
  span: string;
  countries?: number;
  answers: string;
  caveat: string;
  disclaimers?: string[];
  limitations?: string[];
};

export type FrontierEpisode = {
  key: string;
  label: string;
  layer: "deep" | "modern";
  window?: string;
  by_point: Record<string, Record<string, number | null>>;
};

export type Frontier = {
  points: RiskPoint[];
  sleeves: { key: string; label: string }[];
  episodes: { deep: FrontierEpisode[]; modern: FrontierEpisode[] };
  adjacent_regret: { from_point: string; to_point: string; detail: any }[];
  layers: { deep: EvidenceLayer; modern: EvidenceLayer };
  axis_note: string;
};

export type SleeveTranslation = {
  sleeve: string;
  label: string;
  weight: number;
  held_as: string;
  note: string;
  friction: { friction: string; detail: string; computed_by: string | null } | null;
};

export type PointTranslation = {
  point: string;
  residence: string | null;
  jurisdiction: string | null;
  wrapper_note: string | null;
  portfolio_wide: { friction: string; detail: string; computed_by: string | null } | null;
  sleeves: SleeveTranslation[];
  notes: string[];
};

export async function getFrontier(): Promise<Frontier> {
  return fetchJson("/transition/frontier", undefined, { requireAuth: false });
}

export async function getRiskPoint(
  point: string,
  residence?: string | null
): Promise<{
  point: RiskPoint;
  episodes: { deep: any[]; modern: any[] };
  layers: { deep: EvidenceLayer; modern: EvidenceLayer };
  axis_note: string;
  translation?: PointTranslation | null;
}> {
  const q = residence ? `?residence=${encodeURIComponent(residence)}` : "";
  return fetchJson(`/transition/frontier/${encodeURIComponent(point)}${q}`);
}

export type ScatterPoint = {
  point: string;
  volatility: number;
  annualised_return: number;
  max_drawdown: number | null;
  equity_share: number;
};

export async function getFrontierScatter(
  country = "USA",
  basis: "real" | "nominal" = "real"
): Promise<{
  modern: ScatterPoint[];
  deep: ScatterPoint[];
  axes: { x: string; y: string; note: string };
}> {
  return fetchJson(
    `/transition/frontier-scatter?country=${encodeURIComponent(country)}&basis=${basis}`
  );
}

export async function evaluateCustomMix(body: {
  sleeves: Record<string, number>;
  country?: string;
  basis?: "real" | "nominal";
  label?: string;
}): Promise<{
  label: string;
  sleeves: Record<string, number>;
  equity_share: number;
  deep_proxy: Record<string, number>;
  deep_history: AllocationEvidence;
  modern: null;
  modern_absence_reason: string;
  nearest_points: { point: string; equity_share: number; modern: any; deep_history: any }[];
  proxy_note: string;
}> {
  return fetchJson("/transition/frontier-custom", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

// ── Strategy lab ────────────────────────────────────────────────────────────

export type LabAsset = {
  asset_id: string;
  label: string;
  family: string;
  description: string | null;
  instrument: string | null;
  currency: string | null;
  first_month: string;
  last_month: string;
  observations: number;
  caveat: string | null;
  is_cash: number;
};

export type LabWindow = {
  first_month: string;
  last_month: string;
  months: number;
  years: number;
  limited_by: string;
  limited_by_label: string;
  confidence: "reportable" | "thin" | "too_short";
};

export type LabBacktest = {
  ok: boolean;
  label: string;
  weights: Record<string, number>;
  window: LabWindow;
  annualised_return: number | null;
  volatility: number | null;
  sharpe: number | null;
  total_growth: number;
  drawdown: {
    max_drawdown: number;
    peak_month: string | null;
    trough_month: string | null;
    recovery_month: string | null;
    months_to_recover: number | null;
    recovered: boolean;
  };
  worst_month: { month: string; return: number };
  best_month: { month: string; return: number };
  rolling: {
    horizon_years: number;
    windows: number;
    worst_annualised: number;
    median_annualised: number;
    best_annualised: number;
    share_ending_below_start: number;
  }[];
  monthly_path: { month: string; return: number }[];
  notes: string[];
  stress?: {
    ok: boolean;
    episodes: {
      key: string; label: string; what: string; first: string; last: string;
      covered: boolean; return: number | null; worst_point?: number;
      partial_note: string | null;
    }[];
    absent_from_window: string;
  };
};

export async function getLabAssets(): Promise<{
  assets: LabAsset[];
  families: string[];
  not_priced: Record<string, string>;
}> {
  return fetchJson("/transition/lab/assets", undefined, { requireAuth: false });
}

export async function getLabPresets(): Promise<{
  presets: { point: string; name: string; gist: string; weights: Record<string, number> }[];
  mapping_note: string;
}> {
  return fetchJson("/transition/lab/presets", undefined, { requireAuth: false });
}

export async function runLabBacktest(body: {
  weights: Record<string, number>;
  label?: string;
  include_stress?: boolean;
  /** The currency the book is kept in; the Sharpe note names the rate it used. */
  book_currency?: string;
}): Promise<LabBacktest> {
  return fetchJson("/transition/lab/backtest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

// --- Position: what you actually own ------------------------------------------

export type PositionSeed = {
  ok: boolean;
  weights: Record<string, number>;
  total_value: number;
  classified_value: number;
  coverage: number;
  reliable: boolean;
  unclassified: { symbol: string; value: number; weight_of_portfolio: number }[];
  /** What each class is made of: the names behind the weight. */
  lines?: Record<string, { symbol: string; weight_of_portfolio: number }[]>;
  basis: string;
  note: string | null;
};

export type TrueConcentration = {
  ok: boolean;
  /** Null when every meaningful line is a fund — there is no single company. */
  symbol: string | null;
  all_pooled?: boolean;
  /** Fractional weights (`0.0097` means 0.97%). */
  broker_weight?: number;
  unvested_value?: number;
  true_weight?: number;
  via_funds_weight?: number | null;
  combined_weight?: number;
  notable: boolean;
  understated_by?: number;
  headline: string;
  lookthrough_available?: boolean;
  lookthrough_status?: "available" | "no_funds" | "unavailable" | string;
  basis: string;
};

export type NextStep = {
  ok: boolean;
  step: "import" | "examine" | "target" | "policy" | "path" | "review" | "hold";
  title: string;
  why: string;
  cta: string | null;
};

export type Decision = {
  id: number | string;
  record_id?: number | null;
  plan_id?: number | null;
  decision_key?: string | null;
  decision_kind?: "holding" | "portfolio_policy" | string;
  symbol: string;
  stance: string | null;
  action: string | null;
  conviction: number | null;
  reason: string | null;
  revisit_condition: string | null;
  revisit_by: string | null;
  resolved_outcome: string | null;
  resolved_at: string | null;
  decided_on: string | null;
  state: "resolved" | "due" | "open";
  record_status?: "recorded" | "quiet" | "needs_review" | "revisited" | "resolved" | string;
  revisited_at?: string | null;
  resolution_note?: string | null;
  revisit_conditions?: string[];
  target?: TransitionPlan["target"] | null;
  evidence?: Record<string, any> | null;
  drift_band_pct?: number | null;
  single_name_limit_pct?: number | null;
  review_cadence?: string | null;
  events?: Array<{
    type: "recorded" | "revised" | "reviewed" | "reopened" | "resolved" | "status_changed" | string;
    status?: string | null;
    outcome?: string | null;
    note?: string | null;
    metadata?: Record<string, any>;
    at?: string | null;
  }>;
};

export type DecisionRecord = {
  ok: boolean;
  total: number;
  open: number;
  due: number;
  decisions: Decision[];
  due_now: Decision[];
  track_record: {
    resolved: number;
    rated?: number;
    held: number;
    broke: number;
    minimum_for_a_rate: number;
    enough_to_rate: boolean;
    held_rate: number | null;
    note: string;
  };
  basis?: string;
  empty_note?: string | null;
};

/** Your own decisions and what became of them. No hit rate below the sample
 *  that could support one — 100% off three decisions is the most confident
 *  thing on a screen and the least supported. */
export async function getDecisionRecord(): Promise<DecisionRecord> {
  return fetchJson("/transition/decisions");
}

export type PortfolioMove = {
  date: string;
  change: number;
  change_points: number;
  coverage: number;
  explained_enough: boolean;
  residual_points: number;
  top_contributors: { symbol: string; weight: number; return: number; contribution_points: number }[];
  breadth: { moved_with: number; of: number; broad: boolean };
  benchmark: {
    symbol: string;
    change: number | null;
    available: boolean;
    excess_points: number | null;
    market_driven: boolean | null;
  };
};

export type PortfolioMoves = {
  ok: boolean;
  window: string;
  symbols_priced: number;
  symbols_held: number;
  moves: PortfolioMove[];
  threshold_pct: number;
  basis: string;
};

/** What moved the portfolio, and which holdings did it — the whole-book
 *  answer to the question a symbol chart already answers. */
export async function getPortfolioMoves(window = "ytd"): Promise<PortfolioMoves> {
  return fetchJson(`/engines/portfolio/moves?window=${encodeURIComponent(window)}&limit=60`);
}

export type TodayCheck = {
  ok: boolean;
  has_portfolio: boolean;
  all_clear: boolean;
  headline: string;
  checked: { name: string; ran: boolean; detail: string }[];
  checks?: Record<string, any>;
  basis?: string;
};

/** What touches your money today. The best answer is nothing — and `checked`
 *  says what that nothing covers, because an all-clear that examined nothing
 *  is reassurance the software has not earned. */
export async function getTodayCheck(): Promise<TodayCheck> {
  return fetchJson("/transition/today");
}

export type SymbolFit = {
  ok: boolean;
  symbol: string;
  has_portfolio: boolean;
  note?: string;
  already_owned?: {
    directly: number;
    through_funds: number | null;
    lookthrough_available: boolean;
    total: number;
    material: boolean;
  };
  asset_class?: string | null;
  policy?: { has_policy: boolean; reason?: string; drift_band_pct?: number | null };
  if_you_added?: {
    added: number;
    direct_weight: number;
    via_funds_weight: number | null;
    owned_weight: number;
  } | null;
  band_breach?: {
    asset_class: string;
    target_weight: number;
    weight_after: number;
    drift_points: number;
    band_points: number | null;
    outside_band: boolean;
  } | null;
  basis?: string;
};

/** What a name already is to this user, and what buying more would do to the
 *  policy they wrote. The half of "should I buy X" that only Dawo can answer. */
export async function getSymbolFit(symbol: string, addAmount?: number): Promise<SymbolFit> {
  const q = addAmount ? `?add_amount=${encodeURIComponent(addAmount)}` : "";
  return fetchJson(`/transition/position/fit/${encodeURIComponent(symbol.toUpperCase())}${q}`);
}

export type ReduceCost = {
  ok: boolean;
  symbol: string;
  currency?: string;
  current_weight: number;
  current_value?: number;
  to_weight: number;
  nothing_to_do: boolean;
  detail?: string;
  sell_value?: number;
  shortfall?: number;
  realised_gain?: number;
  estimated_tax?: number;
  trading_cost?: number;
  total_cost?: number;
  cost_per_pound_moved?: number | null;
  lots_used?: number;
  /** The lots behind the figure, in the order they are drawn (cheapest gain first). */
  lots?: ReduceLot[];
  /** The same sale costed after its near-term lots turn long-term; null when none do. */
  if_waited?: ReduceIfWaited | null;
  wash_sale_risks?: WashSaleRisks | null;
  unconvertible_lots?: any[];
  basis?: string;
};

export type WashSaleRisks = {
  applies: boolean;
  reason?: string;
  regime?: "wash_sale" | "bed_and_breakfasting" | string;
  rule?: string;
  window_days?: number;
  already_disallowed?: Array<{
    symbol: string;
    loss_at_stake: number;
    purchases_in_window?: Array<{ trade_date: string; quantity: number; price: number }>;
    consequence?: string;
    earliest_clean_sale_date?: string;
  }>;
  losses_to_protect?: Array<{ symbol: string; loss_at_stake: number; tax_year: number }>;
  constraint?: string | null;
  not_checked?: string;
};

export type ReduceLot = {
  acquired: string | null;
  quantity: number;
  proceeds: number;
  realised_gain: number;
  term: "short" | "long" | null;
  days_to_long_term: number | null;
  fraction_of_lot: number;
};

export type ReduceIfWaited = {
  days: number;
  lots_crossing: number;
  estimated_tax: number;
  total_cost: number;
  basis: string;
};

export type TaxCostMapFrontierPoint = {
  to_weight: number;
  nothing_to_do: boolean;
  sell_value: number;
  realised_gain: number;
  estimated_tax: number;
  trading_cost: number;
  total_cost: number;
  shortfall: number;
  lots_used: number;
  cost_per_pound_moved: number | null;
  exposure_points_moved: number;
  cost_per_weight_point: number | null;
};

export type TaxCostMap = {
  ok: boolean;
  map_version?: string;
  symbol: string;
  currency?: string;
  current_weight: number;
  current_value?: number;
  points: ReduceCost[];
  frontier: TaxCostMapFrontierPoint[];
  lot_waterfall?: ReduceLot[];
  timing_cliffs?: Array<{
    to_weight: number;
    days: number;
    lots_crossing: number;
    total_cost_today: number;
    total_cost_if_waited: number;
    delta: number;
    basis?: string;
  }>;
  data_quality?: {
    status: string;
    holding_value: number;
    mapped_lot_value: number;
    unmapped_value: number;
    overmapped_value: number;
    lot_coverage: number;
    lot_count: number;
    unconvertible_lots: number;
  };
  cost_assumption?: { basis_points: number; basis: string };
  basis?: string;
};

const _taxCostMapInflight = new Map<string, Promise<TaxCostMap>>();

function taxCostMapCacheKey(body: { symbol: string; weights?: number[]; residence?: string | null }): string {
  return `tax-cost-map:${JSON.stringify({
    symbol: String(body.symbol || "").toUpperCase(),
    weights: body.weights || null,
    residence: body.residence || null,
  })}`;
}

/** What trimming one holding would actually cost, lot by lot — the tax path
 *  without needing a target. This is the question that stops people acting. */
export async function getCostToReduce(body: {
  symbol: string;
  to_weight: number;
  residence?: string | null;
}): Promise<ReduceCost> {
  return fetchJson("/transition/position/cost-to-reduce", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function getTaxCostMap(body: {
  symbol: string;
  weights?: number[];
  residence?: string | null;
}): Promise<TaxCostMap> {
  const normalized = { ...body, symbol: String(body.symbol || "").toUpperCase() };
  const cacheKey = taxCostMapCacheKey(normalized);
  const cached = getCached<TaxCostMap>(cacheKey);
  if (cached?.ok) return cached;
  const existing = _taxCostMapInflight.get(cacheKey);
  if (existing) return existing;
  const promise = fetchJson<TaxCostMap>("/transition/position/tax-cost-map", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(normalized),
  }, { timeoutMs: 45_000 }).then((result) => {
    if (result?.ok) setCache(cacheKey, result);
    return result;
  }).finally(() => {
    _taxCostMapInflight.delete(cacheKey);
  });
  _taxCostMapInflight.set(cacheKey, promise);
  return promise;
}

export function preloadTaxCostMap(body: {
  symbol: string;
  weights?: number[];
  residence?: string | null;
}): Promise<TaxCostMap | null> {
  return getTaxCostMap(body).catch(() => null);
}

export async function getPositionSeed(accountId?: string | null): Promise<PositionSeed> {
  const q = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return fetchJson(`/transition/position/seed${q}`);
}

export async function getTrueConcentration(): Promise<TrueConcentration> {
  return fetchJson("/transition/position/concentration");
}

export async function getNextStep(): Promise<NextStep> {
  return fetchJson("/transition/position/next-step");
}

// --- Client-owned wealth review workspace -----------------------------------

export type WealthRelationship = {
  id: string;
  management_style: "advised" | "hybrid" | "self_directed";
  adviser_name: string | null;
  firm_name: string | null;
  adviser_email: string | null;
  base_currency: string;
  review_cadence: string;
  next_review_at: string | null;
  status: string;
};

export type WealthReview = {
  id: string;
  title: string;
  scheduled_for: string | null;
  status: "preparing" | "ready" | "held" | "complete" | "cancelled";
  meeting_notes: string | null;
  outcome_summary: string | null;
  completed_at: string | null;
  updated_at: string;
};

export type WealthReviewItem = {
  id: string;
  review_id: string;
  item_type: "priority" | "question" | "note" | "commitment";
  title: string;
  detail: string | null;
  source_ref: string | null;
  owner_role: "client" | "adviser" | "shared";
  status: "open" | "discussed" | "done" | "deferred";
  sort_order: number;
  due_at: string | null;
  created_at: string;
};

export type WealthProposal = {
  id: string;
  review_id: string;
  title: string;
  source_filename: string | null;
  source_format: string | null;
  source_text: string | null;
  extraction_status: "review_required" | "verified" | "incomplete";
  unresolved_notes: string | null;
  status: "draft" | "ready" | "discussed" | "accepted" | "declined";
  updated_at: string;
};

export type WealthReviewWorkspace = {
  ok: boolean;
  relationship: WealthRelationship | null;
  active_review: WealthReview | null;
  followup_review: WealthReview | null;
  items: WealthReviewItem[];
  proposals: WealthProposal[];
  recent_reviews: WealthReview[];
  events: Array<Record<string, unknown>>;
  summary: {
    open_questions: number;
    priorities: number;
    open_commitments: number;
    proposals: number;
  };
};

export async function getWealthReviewWorkspace(): Promise<WealthReviewWorkspace> {
  return fetchJson("/reviews/workspace");
}

export type WealthReviewToday = {
  ok: boolean;
  all_clear: boolean;
  headline: string;
  review: WealthReview | null;
  days_until_review: number | null;
  commitments: Array<WealthReviewItem & { days_until_due: number | null }>;
  unresolved_proposals: WealthProposal[];
};

export async function getWealthReviewToday(): Promise<WealthReviewToday> {
  return fetchJson("/reviews/today");
}

export async function saveWealthRelationship(body: {
  management_style: "advised" | "hybrid" | "self_directed";
  adviser_name?: string | null;
  firm_name?: string | null;
  adviser_email?: string | null;
  base_currency?: string;
  review_cadence?: "monthly" | "quarterly" | "semiannual" | "annual" | "as_needed";
  next_review_at?: string | null;
}): Promise<{ ok: boolean; relationship: WealthRelationship }> {
  return fetchJson("/reviews/relationship", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function createWealthReview(body: {
  title: string;
  scheduled_for?: string | null;
}): Promise<{ ok: boolean; review: WealthReview }> {
  return fetchJson("/reviews", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function updateWealthReview(
  reviewId: string,
  body: Partial<Pick<WealthReview, "title" | "scheduled_for" | "status" | "meeting_notes" | "outcome_summary">>,
): Promise<{ ok: boolean; review: WealthReview }> {
  return fetchJson(`/reviews/${encodeURIComponent(reviewId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function addWealthReviewItem(
  reviewId: string,
  body: {
    item_type: WealthReviewItem["item_type"];
    title: string;
    detail?: string | null;
    source_ref?: string | null;
    owner_role?: WealthReviewItem["owner_role"];
    due_at?: string | null;
    sort_order?: number;
  },
): Promise<{ ok: boolean; item: WealthReviewItem }> {
  return fetchJson(`/reviews/${encodeURIComponent(reviewId)}/items`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function updateWealthReviewItem(
  itemId: string,
  body: Partial<Pick<WealthReviewItem, "title" | "detail" | "owner_role" | "status" | "sort_order" | "due_at">>,
): Promise<{ ok: boolean; item: WealthReviewItem }> {
  return fetchJson(`/reviews/items/${encodeURIComponent(itemId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function deleteWealthReviewItem(itemId: string): Promise<{ ok: boolean }> {
  return fetchJson(`/reviews/items/${encodeURIComponent(itemId)}`, { method: "DELETE" });
}

export async function addWealthProposal(
  reviewId: string,
  body: {
    title: string;
    source_filename?: string | null;
    source_format?: string | null;
    source_text?: string | null;
    unresolved_notes?: string | null;
  },
): Promise<{ ok: boolean; proposal: WealthProposal }> {
  return fetchJson(`/reviews/${encodeURIComponent(reviewId)}/proposals`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function updateWealthProposal(
  proposalId: string,
  body: Partial<Pick<WealthProposal, "title" | "extraction_status" | "unresolved_notes" | "status">>,
): Promise<{ ok: boolean; proposal: WealthProposal }> {
  return fetchJson(`/reviews/proposals/${encodeURIComponent(proposalId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// --- Overlays: fund research offered for someone else to test -----------------

export type OverlayStatus = {
  admitted: boolean;
  dose_selected: boolean;
  evidence_state: string;
  headline: string;
  expectation: string;
};

export type OverlayLadderCell = {
  point: string;
  name: string;
  dose: number;
  equity_share: number;
  overlay_share_of_portfolio: number;
  historical: {
    annualised_return: number;
    volatility: number;
    sharpe: number;
    max_drawdown: number;
    worst_quarter: number;
    longest_underwater_quarters: number;
    observations: number;
    years: number;
    delta_vs_no_overlay: {
      annualised_return: number;
      volatility: number;
      sharpe: number;
      max_drawdown: number;
    };
    return_interval_95: { lower: number; upper: number };
  };
  named_events: Record<string, number>;
  largest_single_name_of_portfolio: number | null;
};

export type OverlayActiveReturn = {
  annual_mean: number;
  interval_95: { lower: number; upper: number };
  contains_zero: boolean;
  tracking_error: number;
  information_ratio: number;
  quarters_ahead: number;
  quarters_behind: number;
  best_quarter: number;
  worst_quarter: number;
  worst_four_quarter_run: { value: number; started: string };
  span: string;
  observations: number;
  in_crisis: number;
  in_strong_equity_markets: number;
  in_2022_inflation: number;
  basis: string;
};

export type Overlay = {
  ok: boolean;
  overlay_id: string;
  label: string;
  base_asset: string;
  doses: number[];
  what_it_is: string;
  status: OverlayStatus;
  active_return: OverlayActiveReturn;
  measured_window: {
    span: string;
    observations: number;
    per_unit_annual_return: number;
    per_unit_range: [number, number];
    note: string;
  };
  ladder: OverlayLadderCell[];
  measured_points: string[];
  limitations: string[];
};

export type OverlayApplied = {
  ok: boolean;
  overlay_id: string;
  label?: string;
  dose: number;
  applicable: boolean;
  not_applicable_reason?: string;
  exposure?: {
    base_asset: string;
    base_weight: number;
    overlay_share_of_portfolio: number;
    remaining_broad_equity: number;
    basis: string;
  };
  expected_effect?: {
    annual_return_change: number;
    interval_95: { lower: number; upper: number };
    contains_zero: boolean;
    in_measured_window: number;
    kind: string;
    basis: string;
  };
  measured_cell: OverlayLadderCell | null;
  measured_cell_absence_reason: string | null;
  status: OverlayStatus;
  active_return?: OverlayActiveReturn;
  limitations?: string[];
};

export async function getLabOverlay(overlayId = "quality_value"): Promise<Overlay> {
  return fetchJson(`/transition/lab/overlay/${overlayId}`, undefined, { requireAuth: false });
}

export async function applyLabOverlay(body: {
  weights: Record<string, number>;
  dose: number;
  overlay_id?: string;
}): Promise<OverlayApplied> {
  return fetchJson("/transition/lab/overlay-apply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function compareLabMixes(
  mixes: { weights: Record<string, number>; label: string }[]
): Promise<{
  comparisons: { label: string; position: number; result: LabBacktest }[];
  common_window: boolean;
  windows_differ_note: string | null;
  ranking: null;
  ranking_note: string;
}> {
  return fetchJson("/transition/lab/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mixes: mixes.map((m) => ({ ...m, include_stress: false })) }),
  }, { requireAuth: false });
}

export type SavedMix = {
  id: number;
  label: string;
  weights: Record<string, number>;
  note: string | null;
  from_preset: string | null;
  created_at: string;
};

export type CenturyView = {
  ok: boolean;
  proxy: Record<string, number>;
  collapsed: { leg: string; collapsed: string[]; note: string }[];
  result: AllocationEvidence;
  what_this_answers: string;
};

export type IpsVersion = {
  id: number;
  version: number;
  decision_key?: string;
  target: any;
  evidence: any;
  rationale: string;
  drift_band_pct: number | null;
  /** No single company above this share of the portfolio (register 34). */
  single_name_limit_pct?: number | null;
  review_cadence: string;
  revisit: string[];
  status?: "recorded" | "quiet" | "needs_review" | "revisited" | "resolved";
  revisited_at?: string | null;
  resolved_outcome?: "reaffirmed" | "revised" | "retired" | "confirmed" | "refuted" | null;
  resolved_at?: string | null;
  resolution_note?: string | null;
  superseded_at: string | null;
  created_at: string;
};

export async function getLabShelf(): Promise<{ mixes: SavedMix[]; limit: number }> {
  return fetchJson("/transition/lab/shelf");
}

export async function saveLabMix(body: {
  label: string;
  weights: Record<string, number>;
  note?: string | null;
  plan_id?: number | null;
  from_preset?: string | null;
}): Promise<{ mixes: SavedMix[]; limit: number }> {
  return fetchJson("/transition/lab/shelf", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function removeLabMix(mixId: number): Promise<{ mixes: SavedMix[] }> {
  return fetchJson(`/transition/lab/shelf/${mixId}`, { method: "DELETE" });
}

export async function getLabCenturyView(body: {
  weights: Record<string, number>;
  country?: string;
  basis?: "real" | "nominal";
}): Promise<CenturyView> {
  return fetchJson("/transition/lab/century", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function getIps(planId: number, options?: { decisionKey?: string | null; decisionId?: number | null }): Promise<{
  current: IpsVersion;
  history: IpsVersion[];
  note: string;
} | null> {
  const params = new URLSearchParams();
  if (options?.decisionKey) params.set("decision_key", options.decisionKey);
  if (options?.decisionId != null) params.set("decision_id", String(options.decisionId));
  const query = params.toString();
  return fetchJson(`/transition/plans/${planId}/ips${query ? `?${query}` : ""}`, undefined, { soft404: true });
}

export async function commitIps(
  planId: number,
  body: {
    rationale: string;
    drift_band_pct?: number | null;
    single_name_limit_pct?: number | null;
    review_cadence?: string;
    revisit?: string[];
    evidence?: any;
  }
): Promise<{ current: IpsVersion; history: IpsVersion[]; note: string }> {
  return fetchJson(`/transition/plans/${planId}/ips`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function updateDecisionRecordStatus(
  planId: number,
  body: {
    status: "recorded" | "quiet" | "needs_review" | "revisited" | "resolved";
    outcome?: "reaffirmed" | "revised" | "retired" | "confirmed" | "refuted" | null;
    note?: string | null;
    decision_id?: number | null;
    decision_key?: string | null;
  },
): Promise<{ current: IpsVersion; history: IpsVersion[]; note: string }> {
  return fetchJson(`/transition/plans/${planId}/ips/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export type ScenarioLeg = {
  asset_id: string; label: string; weight: number;
  stated_rate: number; period_return: number; contribution: number; assumed_flat: boolean;
};

export type ScenarioResult = {
  ok: boolean;
  label: string;
  horizon_years: number;
  legs: ScenarioLeg[];
  assumed_flat: string[];
  nominal_return: number;
  annualised_nominal: number;
  inflation: number | null;
  real_return: number | null;
  is_forecast: false;
  what_this_is: string;
  refusals: string[];
  historical_analogue?: {
    ok: boolean; months?: number; windows?: number;
    worst?: { first_month: string; last_month: string; return: number };
    best?: { first_month: string; last_month: string; return: number };
    note?: string; error?: string; detail?: string;
  };
};

export type ScenarioTemplate = {
  key: string; label: string; gist: string;
  horizon_years: number; shocks: Record<string, number>; inflation: number;
};

export type DispersionResult = {
  ok: boolean;
  assumed_annual_return: number;
  horizon_years: number;
  paths: number;
  method: {
    block_length_months: number;
    shared_cross_sleeve_blocks: boolean;
    historical_return_level_removed: boolean;
    resampled_from: { first_month: string; last_month: string; months: number; blocks: number };
  };
  terminal_multiple: Record<string, number>;
  annualised: Record<string, number>;
  worst_drawdown: Record<string, number>;
  share_below_start: number;
  is_forecast: false;
  cannot_draw: string;
  refusals: string[];
};

export type AnalogueResult = {
  ok: boolean;
  condition: { field: string; operator: string; threshold: number; window_years: number };
  searched: { first_year: number; last_year: number; years: number };
  matches: { first_year: number; last_year: number; condition_average: number; annualised: number }[];
  match_count: number;
  distinct_episodes: number;
  summary: {
    worst_annualised: number; median_annualised: number;
    best_annualised: number; share_negative: number;
  } | null;
  independence_note: string;
  what_this_is: string;
};

export async function getScenarioTemplates(): Promise<{
  templates: ScenarioTemplate[]; refusals: string[]; note: string;
}> {
  return fetchJson("/transition/lab/scenario-templates", undefined, { requireAuth: false });
}

export async function runScenario(body: {
  weights: Record<string, number>;
  shocks: Record<string, number>;
  horizon_years?: number;
  inflation?: number | null;
  label?: string;
  rates_are_annualised?: boolean;
}): Promise<ScenarioResult> {
  return fetchJson("/transition/lab/scenario", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function runDispersion(body: {
  weights: Record<string, number>;
  assumed_annual_return: number;
  horizon_years?: number;
  paths?: number;
}): Promise<DispersionResult> {
  return fetchJson("/transition/lab/dispersion", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function findAnalogues(body: {
  weights: Record<string, number>;
  field?: string;
  operator?: string;
  threshold?: number;
  window_years?: number;
}): Promise<AnalogueResult> {
  return fetchJson("/transition/lab/analogue", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function getLabConditions(): Promise<{
  conditions: { key: string; label: string; field: string; operator: string; threshold: number }[];
}> {
  return fetchJson("/transition/lab/conditions", undefined, { requireAuth: false });
}

export async function getIpsDraft(planId: number): Promise<{
  target: any;
  rationale: string | null;
  sections: { key: string; title: string; filled: boolean; prompt: string }[];
}> {
  return fetchJson(`/transition/plans/${planId}/ips/draft`);
}

export async function getEvidenceCoverage(): Promise<{
  countries: { country_iso: string; year_min: number; year_max: number; observations: number }[];
  series: { asset_class: string; display_name: string; definition: string; is_total_return: number; caveat: string | null }[];
  asset_classes: AssetClass[];
}> {
  return fetchJson("/transition/evidence/coverage", undefined, { requireAuth: false });
}

export async function evaluateAllocation(body: {
  weights: Record<string, number>;
  country?: string;
  basis?: "real" | "nominal";
  year_min?: number | null;
  year_max?: number | null;
}): Promise<AllocationEvidence> {
  return fetchJson("/transition/evidence/evaluate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function compareAllocations(body: {
  candidates: { label: string; weights: Record<string, number> }[];
  country?: string;
  basis?: "real" | "nominal";
}): Promise<{
  comparisons: { label: string; position: number; result: AllocationEvidence }[];
  common_period: boolean;
  periods_differ_note: string | null;
  ranking: null;
  ranking_note: string;
}> {
  return fetchJson("/transition/evidence/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, { requireAuth: false });
}

export async function listTransitionPlans(): Promise<{ plans: TransitionPlan[] }> {
  return fetchJson("/transition/plans");
}

export async function createTransitionPlan(body: {
  account_id?: string | null;
  residence?: string | null;
  base_currency?: string;
  name?: string;
}): Promise<{ plan: TransitionPlan }> {
  return fetchJson("/transition/plans", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function getTransitionPlan(planId: number): Promise<{ plan: TransitionPlan }> {
  return fetchJson(`/transition/plans/${planId}`);
}

export async function setTransitionTarget(
  planId: number,
  target: { risk_point?: string | null; weights?: Record<string, number> | null; position_targets?: Record<string, number> | null; label?: string | null },
  rationale: string
): Promise<{ plan: TransitionPlan }> {
  return fetchJson(`/transition/plans/${planId}/target`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...target, rationale }),
  });
}

export async function setTransitionStage(
  planId: number,
  stage: string
): Promise<{ plan: TransitionPlan }> {
  return fetchJson(`/transition/plans/${planId}/stage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ stage }),
  });
}

export async function getTransitionPath(
  planId: number,
  years = "1,2,3"
): Promise<TransitionPath> {
  return fetchJson(`/transition/plans/${planId}/path?years=${encodeURIComponent(years)}`);
}

// ---------------------------------------------------------------------------
// Implied expectations — what today's price requires of the business
// ---------------------------------------------------------------------------

export type ImpliedExpectationsPathYear = {
  year: number;
  revenue: number;
  revenue_growth: number;
  ebitda_margin: number;
};

export type ImpliedExpectations =
  | {
      symbol: string;
      invertible: false;
      reason?: string | null;
      use_instead?: string[] | null;
      as_of?: string | null;
    }
  | {
      symbol: string;
      invertible: true;
      as_of?: string | null;
      kernel_id?: string | null;
      cohort_snapshot_id?: string | null;
      spot?: number | null;
      /** Where the business is TODAY — the anchor the requirement is measured
       *  from. A rate alone ("22.1% for five years") is abstract; "$216bn has to
       *  become $586bn" is a claim the reader can argue with. */
      revenue_now?: number | null;
      margin_now?: number | null;
      required_path: ImpliedExpectationsPathYear[];
      implied_5y_cagr?: number | null;
      terminal_margin?: number | null;
      growth_percentile?: number | null;
      percentiles?: Record<string, number | null> | null;
      cohort?: {
        key?: string | null;
        n?: number | null;
        level?: string | null;
        low_confidence?: boolean | null;
        fell_back?: boolean | null;
      } | null;
      range?: {
        cagr_min?: number | null;
        cagr_max?: number | null;
        at_flat_margin_cagr?: number | null;
        is_slice_not_manifold?: boolean | null;
      } | null;
      fragility?: {
        headroom_pp?: number | null;
        required_growth_y1?: number | null;
        cohort_growth_cap?: number | null;
        reading?: string | null;
      } | null;
      segment_requirement?: { ok?: boolean; [k: string]: unknown } | null;
      /** Where the analyst's authored base case sits relative to the range the
       *  price allows, recorded at publication. `null` means NOT RECORDED YET
       *  (the symbol has not been re-analysed since positions landed) — it does
       *  not mean on-frontier, and must not be rendered as agreement. */
      position?: {
        scenario: string;
        as_of?: string | null;
        authored_growth_cagr?: number | null;
        authored_margin_y5?: number | null;
        frontier_position: "on_frontier" | "off_frontier";
        frontier_cagr_lo?: number | null;
        frontier_cagr_hi?: number | null;
        distance_outside_pp?: number | null;
        distance_frac_of_span?: number | null;
        required_growth_pctile?: number | null;
      } | null;
      /** Is what the price requires reachable — scored on BOTH legs against
       *  their own cohorts. `null` when no cohort prior resolves; a missing
       *  feasibility is NOT a pass. A leg that could not be scored is `null`
       *  rather than absent-and-assumed-fine. */
      feasibility?: {
        growth?: FeasibilityLeg | null;
        margin?: FeasibilityLeg | null;
        binding_leg?: "growth" | "margin";
        binding_percentile?: number | null;
        /** "reachability" — the price's demand carries the burden.
         *  "disagreement" — doubting an ordinary requirement carries it. */
        burden?: "reachability" | "disagreement";
        verdict?: "not_supported" | "demanding" | "ordinary";
        both_legs_scored?: boolean;
        /** The least demanding combination anywhere on the curve — allocation
         *  free, so it answers "you picked a convenient point" with a number.
         *  `materially_easier` is false when trading along the curve buys
         *  nothing, which is the measured default. */
        best_on_curve?: {
          percentile: number;
          margin_delta_pp?: number | null;
          growth_percentile?: number | null;
          margin_percentile?: number | null;
          materially_easier?: boolean;
        } | null;
      } | null;
      /** The company's OWN record, the second reference frame. The cohort says
       *  how unusual the required path is among comparable firms and cannot say
       *  how unusual it is FOR THIS COMPANY — measured on the demo eight the two
       *  disagree sharply (NVDA needs 0.32x its own pace at cohort p92; AAPL
       *  needs 4.47x at p91). `null` when the history is too thin to compare. */
      own_history?: {
        own_rev_cagr_5y?: number | null;
        required_vs_own_ratio?: number | null;
        reading?: "undemanding" | "in line" | "demanding" | "far above its own record" | null;
        margin_latest?: number | null;
        margin_avg_5y?: number | null;
        margin_trend?: string | null;
        required_margin?: number | null;
        margin_direction?: "easing" | "expansion" | null;
        years_available?: number | null;
        revenue_volatility?: number | null;
      } | null;
      /** Present ONLY for an off-frontier case: the value the same kernel
       *  returns if the business does what we think instead of what the price
       *  needs. A conditional, never a target. */
      disagreement?: {
        ok?: boolean;
        spot?: number | null;
        value_under_our_view?: number | null;
        our_five_year_cagr?: number | null;
        market_value_of_driver?: number | null;
        holding_fixed?: string | null;
        is_conditional_not_a_target?: boolean;
      } | null;
      /** Prose explaining the path. Present only when already generated for
       *  THIS card — the read path never spends an LLM call. */
      narration?: {
        why: string;
        cited_claim_ids?: string[];
        model?: string | null;
        created_at?: string | null;
        cached?: boolean;
      } | null;
    };

export type FeasibilityLeg = {
  required: number;
  percentile: number;
  cohort_median?: number | null;
  cohort_n?: number | null;
  low_confidence?: boolean;
  fell_back?: boolean;
  reading: "extreme" | "demanding" | "ordinary";
};

export type ExpectationsDisagreement = {
  symbol: string;
  your_cagr: number;
  frontier_cagr_lo?: number | null;
  frontier_cagr_hi?: number | null;
  position: "on_frontier" | "off_frontier";
  gap_pp?: number | null;
  direction?: "below" | "above" | null;
  disagreement?: {
    spot?: number | null;
    value_under_our_view?: number | null;
    holding_fixed?: string | null;
    is_conditional_not_a_target?: boolean;
  } | null;
};

/** Price the USER's growth view against the same kernel. Architecture v1.3:
 *  the off-frontier number is theirs, not ours — there is no sanctioned source
 *  for an "our view" figure under Track A alone. */
export async function getExpectationsDisagreement(
  symbol: string,
  cagr: number,
  region = "us",
): Promise<ExpectationsDisagreement | null> {
  try {
    return await fetchJson<ExpectationsDisagreement>(
      `/engines/expectations/${encodeURIComponent(symbol)}/disagreement` +
        `?cagr=${encodeURIComponent(String(cagr))}&region=${region}`,
    );
  } catch {
    return null;
  }
}

/** L2 — every price on the page, from one call.
 *
 *  Methods at their own assumptions, the three driver-composed cases, the
 *  street beside them, the spread between them. A surface drawing the
 *  valuation section should call this and nothing else; needing a second
 *  request is how two surfaces end up publishing two different bull cases for
 *  one company. */
export type ValuationCaseDriver = {
  name?: string | null;
  mechanism?: string | null;
  maps_to?: string | null;
  move_pct?: number | null;
  probability_band?: string | null;
};

/** A lever's contribution to one side. The number belongs to the lever; the
 *  named drivers are what the model says act through it. */
export type CaseLever = {
  lever: string;
  label?: string | null;
  move_pct: number;
  /** Why the shock was that size — "one standard deviation of its own growth". */
  shock?: string | null;
  drivers?: (string | null)[] | null;
};

export type ValuationCase = {
  kind: "bear" | "base" | "bull";
  price: number;
  vs_base_price_pct?: number | null;
  vs_spot_pct?: number | null;
  /** Present on the lever composition. */
  levers?: CaseLever[] | null;
  /** Present only on the legacy per-driver fallback. */
  drivers?: ValuationCaseDriver[] | null;
};

export type SymbolValuation = {
  ok: boolean;
  symbol: string;
  spot?: number | null;
  as_of?: string | null;
  source_model_version?: string | null;
  /** The deterministic DCF the cases are built on — history plus a computed
   *  WACC, no authored assumptions. NOT the DCF the methods table publishes. */
  baseline?: { price: number; basis?: string | null } | null;
  sensitivity_rows?: Array<Record<string, unknown>> | null;
  methods?: Array<Record<string, unknown>> | null;
  comparison?: Record<string, unknown> | null;
  disagreement?: Record<string, unknown> | null;
  methods_vs_price?: Record<string, unknown> | null;
  cases?: {
    base_price: number;
    scenarios: ValuationCase[];
    levers_used?: number | null;
    /** Levers the model could not respond to, with the bound named. */
    at_bound?: Array<{ lever: string; detail?: string | null }> | null;
    drivers_used?: number | null;
    drivers_unpriced?: (string | null)[] | null;
    basis?: string | null;
  } | null;
  /** Specific by design: "dcf_not_trusted_for_this_symbol" (the run zeroed it),
   *  "no_dcf_inputs" (no history to build one), "no_priced_drivers" (nothing
   *  named). One shared label would present three different gaps as one. */
  cases_unavailable_reason?: string | null;
  cases_unavailable_detail?: string | null;
  anchor?: {
    cases_anchored_on?: number | null;
    anchor_basis?: string | null;
    published_dcf_base?: number | null;
    anchor_vs_published_dcf_pct?: number | null;
    why_they_differ?: string | null;
    vs_spot_pct?: number | null;
  } | null;
};

/** L4 — the case. Prose only; every number on the page comes from elsewhere.
 *
 *  Read-only: the endpoint never generates, so a card with no case yet is an
 *  absence rather than a paid call. */
export type SymbolCase = {
  ok: boolean;
  card_id?: string | null;
  story?: string | null;
  bear_mechanism?: string | null;
  base_mechanism?: string | null;
  bull_mechanism?: string | null;
  street_where_we_differ?: string | null;
  street_driving_assumption?: string | null;
  drivers?: Array<{
    name?: string | null;
    direction?: "up" | "down" | null;
    mechanism?: string | null;
    maps_to?: string | null;
    unpriceable_reason?: string | null;
    probability_band?: string | null;
  }> | null;
  model?: string | null;
  cached?: boolean;
};

/** The cases re-anchored on the user's own assumptions.
 *  Both anchors always come back — a surface must show ours beside theirs and
 *  never silently replace one with the other. */
export type RepricedValuation = {
  ok: boolean;
  spot?: number | null;
  applied?: Record<string, number>;
  /** The model caps growth. Above the cap the handle stops responding, so the
   *  clamp is reported rather than swallowed — a control that silently stops
   *  working reads as broken. */
  clamped?: Record<string, { requested: number; applied: number; limit: number }> | null;
  user_anchor?: number | null;
  our_anchor?: number | null;
  delta_vs_ours_pct?: number | null;
  cases?: { base_price: number; scenarios: ValuationCase[] } | null;
  is_conditional_not_a_target?: boolean;
};

export async function repriceValuation(
  symbol: string,
  assumptions: { base_growth?: number; margin_y5?: number; wacc?: number },
  region = "us",
): Promise<RepricedValuation | null> {
  try {
    return await fetchJson<RepricedValuation>(
      `/engines/research/valuation/${encodeURIComponent(symbol)}/reprice?region=${region}`,
      { method: "POST", body: JSON.stringify(assumptions) },
    );
  } catch {
    // An assumption that breaks the model is a 422, and refusing is correct —
    // a negative fair value is not a bear case.
    return null;
  }
}

/** What you said, and what has changed since. */
export type ConvictionPayback = {
  ok: boolean;
  symbol: string;
  prior: {
    action: string; reason: string;
    revisit_condition?: string | null; recorded_at: string;
  };
  then_required_cagr?: number | null;
  now_required_cagr?: number | null;
  bar_moved_pp?: number | null;
  reasons_under_pressure?: string[];
  spot?: number | null;
  then_spot?: number | null;
  verdict_on_the_call?: null;
};

export async function getConvictionPayback(
  symbol: string, region = "us",
): Promise<ConvictionPayback | null> {
  try {
    return await fetchJson<ConvictionPayback>(
      `/engines/conviction/${encodeURIComponent(symbol)}/payback?region=${region}`,
    );
  } catch {
    return null;   // no prior conviction is the normal case
  }
}

export async function getSymbolCase(
  symbol: string,
  region = "us",
): Promise<SymbolCase | null> {
  try {
    return await fetchJson<SymbolCase>(
      `/engines/research/case/${encodeURIComponent(symbol)}?region=${region}`,
    );
  } catch {
    // No case for this card is normal — it is generated in batch, not on read.
    return null;
  }
}

/** An occasion — something that happened to money the user actually holds.
 *  Held names only, dollar-ranked, capped, open until resolved. */
export type Occasion = {
  /** Numeric for a holding occasion (a row that can be resolved); a policy
   *  card is computed per request and carries a string id. */
  id: number | string;
  occasion_id?: number;
  altitude?: "holding" | "portfolio";
  symbol: string;
  region?: string;
  kind: string;
  headline?: string | null;
  detail?: Record<string, unknown> | null;
  exposure_pct?: number | null;
  materiality?: number | null;
  surfaced_at?: string | null;
  opened_at?: string | null;
};

export type TriageCheck = { name: string; ran: boolean; detail?: string | null; reason?: string | null };

export async function getOccasions(region = "us"): Promise<{
  ok: boolean; occasions: Occasion[]; cap: number;
  /** What was actually examined. An all-clear is only worth something beside
   *  the list of things it covers. */
  checked: TriageCheck[];
  all_clear: boolean;
  nothing_examined: boolean;
  held_over: number;
  nothing_needs_you: boolean;
} | null> {
  try {
    return await fetchJson(`/engines/occasions?region=${region}`);
  } catch {
    return null;
  }
}

/** First open only — the numerator of return-on-trigger, not consultation. */
export async function markOccasionOpened(id: number | string): Promise<void> {
  try {
    await fetchJson(`/engines/occasions/${id}/opened`, { method: "POST" });
  } catch {
    /* a lost signal must never block the user */
  }
}

/** `how` carries the evidence, and consultation requires BOTH an open and one
 *  of these. A dismissal with a reason is the cheapest honest capture there is. */
export type OccasionResolution =
  | "unchanged" | "recorded" | "asked" | "adjusted" | "traded" | "exported";

export async function resolveOccasion(
  id: number | string, how: OccasionResolution,
): Promise<void> {
  try {
    await fetchJson(`/engines/occasions/${id}/resolve?how=${how}`, { method: "POST" });
  } catch {
    /* same */
  }
}

export async function getSymbolValuation(
  symbol: string,
  region = "us",
): Promise<SymbolValuation | null> {
  try {
    return await fetchJson<SymbolValuation>(
      `/engines/research/valuation/${encodeURIComponent(symbol)}?region=${region}`,
    );
  } catch {
    // No valuation is a normal outcome for a name with no research row.
    return null;
  }
}

export async function getImpliedExpectations(
  symbol: string,
  region = "us",
): Promise<ImpliedExpectations | null> {
  try {
    return await fetchJson<ImpliedExpectations>(
      `/engines/expectations/${encodeURIComponent(symbol)}?region=${region}`,
    );
  } catch {
    // A name with no expectations read is a normal outcome, not an error —
    // ~43% of the universe does not FCF-invert by design.
    return null;
  }
}


// ── Driver model (Phase 3/4): the consultation read + reprice ───────────────
export async function reviewDriverStructure(symbol: string, version: number, action: "activate" | "reject", region = "us"): Promise<{ ok: boolean; reason?: string }> {
  return fetchJson(`/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/review?region=${region}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version, action }) }, { directBackend: true });
}
export async function getDriverClaims(symbol: string, region = "us"): Promise<{ ok: boolean; claims: Array<{ claim_id: string; source: string; tier: string; claim_text: string; driver_id?: string | null; driver_polarity?: string | null; tag_source?: string | null; tag_confidence?: number | null }>; driver_tags?: Record<string, number> }> {
  return fetchJson(`/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/claims?region=${region}`, undefined, { directBackend: true, timeoutMs: 45_000 });
}
export async function overrideDriverTag(symbol: string, claimId: string, driverId: string | null, polarity: string, claimText?: string, region = "us"): Promise<{ ok: boolean; reason?: string }> {
  return fetchJson(`/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/tag/${encodeURIComponent(claimId)}?region=${region}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ driver_id: driverId, polarity, claim_text: claimText }) }, { directBackend: true });
}
export async function getWatchSeries(): Promise<{ ok: boolean; series: Array<{ series_id: string; label: string; tier: number; source_name: string; unit?: string | null; cadence?: string | null; fetch?: string; last_print?: { period: string; value: number } | null }> }> {
  return fetchJson(`/engines/watch-series`, undefined, { directBackend: true });
}
export async function recordWatchPrint(seriesId: string, period: string, value: number, sourceRef: string): Promise<{ ok: boolean }> {
  return fetchJson(`/engines/watch-series/${encodeURIComponent(seriesId)}/prints`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ period, value, source_ref: sourceRef }) }, { directBackend: true });
}
export async function recordVendorClaim(symbol: string, p: { vendor: string; kind: string; title: string; body?: string; source_url: string; dated?: string }, region = "us"): Promise<{ ok: boolean }> {
  return fetchJson(`/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/vendor-claims?region=${region}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(p) }, { directBackend: true });
}
export async function getConvictionCoverage(region = "us"): Promise<ConvictionCoverage> {
  return fetchJson<ConvictionCoverage>(`/engines/drivers-coverage?region=${region}`, undefined, { directBackend: true, timeoutMs: 30_000 });
}

/** What the Price Needs, release 3: the bar over time for one driver, from the read ledger. No user data. */
export async function getDriverHistory(symbol: string, driverId: string, region = "us"): Promise<BarHistory> {
  return fetchJson<BarHistory>(
    `/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/history?driver_id=${encodeURIComponent(driverId)}&region=${region}`,
    undefined,
    { directBackend: true, timeoutMs: 20_000, soft404: true },
  );
}

/** The public read for a covered name (cached an hour server-side; active structures only). */
export async function getPublicRead(symbol: string, region = "us"): Promise<DriverConsultation & { note?: string }> {
  return fetchJson<DriverConsultation & { note?: string }>(
    `/engines/public/read/${encodeURIComponent(symbol.toUpperCase())}?region=${region}`,
    undefined,
    { directBackend: true, timeoutMs: 45_000, soft404: true },
  );
}

/** What the Price Needs, release 2: the frontier grid and the bar in dollars. No user data; cached an hour per name. */
export async function getDriverFrontier(symbol: string, region = "us"): Promise<FrontierResponse> {
  return fetchJson<FrontierResponse>(
    `/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/frontier?region=${region}`,
    undefined,
    { directBackend: true, timeoutMs: 45_000, soft404: true },
  );
}

export async function getDriverConsultation(symbol: string, region = "us"): Promise<DriverConsultation> {
  return fetchJson<DriverConsultation>(
    `/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}?region=${region}`,
    undefined,
    { directBackend: true, timeoutMs: 45_000 },
  );
}

export async function repriceDrivers(symbol: string, values: Record<string, number>, region = "us"): Promise<DriverReprice> {
  return fetchJson<DriverReprice>(
    `/engines/drivers/${encodeURIComponent(symbol.toUpperCase())}/reprice?region=${region}`,
    { method: "POST", body: JSON.stringify({ values }) },
    { directBackend: true, timeoutMs: 30_000 },
  );
}
