/**
 * Phase 7.13 — /evals is retired. The legacy test-suite/benchmark UI
 * consolidated into the founder dashboard at /dashboard.
 *
 * This stub preserves the URL for bookmarks (Next.js App Router
 * `redirect()` returns a 307).
 */
import { redirect } from "next/navigation";

export default function EvalsRedirect() {
  redirect("/dashboard");
}
