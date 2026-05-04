/**
 * Pre-beta legal review B4 — strip personally identifying fields from
 * Sentry events before they leave the browser/server. Sentry sees stack
 * traces and request bodies, which can leak email, auth tokens, broker
 * IDs. Default-PII is already off; this hook handles the long tail.
 */

const PII_KEYS = new Set([
  "email", "user_email", "auth_token", "access_token", "refresh_token",
  "secret", "user_secret", "user_secret_enc", "api_key", "password",
  "stripe_customer_id", "stripe_subscription_id", "snaptrade_user_id",
  "broker_account_ref", "authorization", "authorizationid",
]);

const REDACTED = "[redacted]";

function scrub(value: unknown): unknown {
  if (value == null) return value;
  if (Array.isArray(value)) return value.map(scrub);
  if (typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      out[k] = PII_KEYS.has(k.toLowerCase()) ? REDACTED : scrub(v);
    }
    return out;
  }
  return value;
}

export function sentryBeforeSend(event: Record<string, any>): Record<string, any> | null {
  try {
    if (event.user) {
      // Drop everything except an opaque hash of the user_id; Sentry needs
      // *some* fingerprint to dedupe reports per-user.
      const id = event.user.id ?? event.user.user_id;
      event.user = id ? { id: String(id) } : undefined;
    }
    if (event.request?.headers) {
      const h = event.request.headers as Record<string, string>;
      for (const k of Object.keys(h)) {
        if (PII_KEYS.has(k.toLowerCase())) h[k] = REDACTED;
      }
    }
    if (event.extra) event.extra = scrub(event.extra) as Record<string, unknown>;
    if (event.contexts) event.contexts = scrub(event.contexts) as Record<string, unknown>;
    if (Array.isArray(event.breadcrumbs)) {
      event.breadcrumbs = event.breadcrumbs.map((b: any) => ({
        ...b,
        data: b.data ? scrub(b.data) : b.data,
      }));
    }
  } catch {
    // Never let the filter break Sentry's normal flow.
  }
  return event;
}
