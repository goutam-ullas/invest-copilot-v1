/**
 * Phase 7.13 — /ops is retired. The legacy operator dashboard consolidated
 * into the founder dashboard at /dashboard. Operator-only surfaces (per-
 * source refresh-held buttons, subscription quotas, full data-gap table)
 * were removed — they had no founder consumers.
 *
 * This stub preserves the URL for bookmarks (Next.js App Router
 * `redirect()` returns a 307).
 */
import { redirect } from "next/navigation";

export default function OpsRedirect() {
  redirect("/dashboard");
}
