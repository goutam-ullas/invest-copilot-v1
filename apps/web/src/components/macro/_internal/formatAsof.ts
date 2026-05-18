/**
 * Format an ISO timestamp into a short "as of X" label for card headers.
 *
 *   2026-05-15T10:00:00Z  →  "May 15"
 *   2026-05-18            →  "May 18"
 *   ""/null/undefined      →  ""
 */
export function formatAsof(iso: string | null | undefined): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return `as of ${d.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
  } catch {
    return "";
  }
}
