/**
 * Platform-agnostic HTTP foundation for the Dawo API client.
 *
 * Replaces the web client's direct use of localStorage (token), `/api` base,
 * window.location, and window.dispatchEvent with PlatformAdapter calls. The
 * ~283 endpoint functions migrated in P1 build on `request()` / `streamSse()`.
 */
import { getAdapter } from "../adapter";

export class ApiError extends Error {
  status: number;
  body?: unknown;
  constructor(message: string, status: number, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

export interface RequestOpts {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** JSON body (object) — serialized automatically. */
  body?: unknown;
  /** Extra headers (merged over defaults). */
  headers?: Record<string, string>;
  /** Abort signal for cancellation. */
  signal?: AbortSignal;
  /** Per-call timeout in ms (default 30s). */
  timeoutMs?: number;
  /** Skip auth header (public endpoints). */
  noAuth?: boolean;
}

async function authHeaders(noAuth?: boolean): Promise<Record<string, string>> {
  if (noAuth) return {};
  const token = await getAdapter().getAuthToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Core request helper. Resolves base URL + auth via the adapter; throws ApiError. */
export async function request<T = unknown>(path: string, opts: RequestOpts = {}): Promise<T> {
  const adapter = getAdapter();
  const { method = "GET", body, headers = {}, signal, timeoutMs = 30_000, noAuth } = opts;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  // Chain an externally-provided signal onto our timeout controller.
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", () => controller.abort(), { once: true });
  }

  try {
    const res = await fetch(`${adapter.getBaseUrl()}${path}`, {
      method,
      headers: {
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(await authHeaders(noAuth)),
        ...headers,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    if (res.status === 401) {
      adapter.onAuthExpired();
      throw new ApiError("Unauthorized", 401);
    }
    if (!res.ok) {
      let errBody: unknown;
      try {
        errBody = await res.json();
      } catch {
        errBody = await res.text().catch(() => undefined);
      }
      adapter.telemetry?.("api_error", { path, status: res.status });
      throw new ApiError(`Request failed: ${res.status}`, res.status, errBody);
    }

    if (res.status === 204) return undefined as T;
    const ct = res.headers.get("content-type") ?? "";
    return (ct.includes("application/json") ? await res.json() : await res.text()) as T;
  } finally {
    clearTimeout(timer);
  }
}

/** Convenience wrappers mirroring the web client ergonomics. */
export const api = {
  get: <T = unknown>(path: string, opts?: Omit<RequestOpts, "method" | "body">) =>
    request<T>(path, { ...opts, method: "GET" }),
  post: <T = unknown>(path: string, body?: unknown, opts?: Omit<RequestOpts, "method">) =>
    request<T>(path, { ...opts, method: "POST", body }),
};
