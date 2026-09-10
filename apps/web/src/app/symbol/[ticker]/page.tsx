/**
 * /symbol/<TICKER> — the shareable deep link to a name (2026-09-10).
 *
 * The app routes by hash (#symbol/NVDA), so a pasted or indexed path link
 * used to 404: the one URL a person would share for a read was dead. This
 * route preserves the path and lands on the hash (Next.js `redirect()`
 * returns a 307). The ticker is upper-cased and limited to the characters a
 * symbol can carry, so an arbitrary path cannot be smuggled into the hash.
 */
import { redirect } from "next/navigation";

export function symbolHash(raw: string): string {
  const t = decodeURIComponent(raw || "").toUpperCase().replace(/[^A-Z0-9.\-]/g, "").replace(/^[.\-]+|[.\-]+$/g, "").slice(0, 12);
  return t ? `/#symbol/${t}` : "/";
}

export default async function SymbolDeepLink({ params }: { params: Promise<{ ticker: string }> }) {
  const { ticker } = await params;
  redirect(symbolHash(ticker));
}
