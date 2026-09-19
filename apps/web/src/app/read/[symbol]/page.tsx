/**
 * /read/<SYMBOL> — the public read page for a covered name (2026-09-11).
 * Server-rendered from the public read endpoint, revalidated hourly, with
 * metadata for search. No user data: this is the page a person lands on
 * from a search before they have an account.
 */
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { LandingNav } from "@/components/landing/LandingNav";
import { ReadArticle } from "@/components/public/ReadArticle";
import type { DriverConsultation, FrontierResponse, BarHistory } from "@/lib/types";

const API_ORIGIN = process.env.BACKEND_URL || "https://api-morning-silence-6501.fly.dev";
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai").trim();

function clean(raw: string): string | null {
  const t = decodeURIComponent(raw || "").toUpperCase().replace(/[^A-Z0-9.\-]/g, "").slice(0, 12);
  return t || null;
}

async function load(symbol: string): Promise<(DriverConsultation & { note?: string }) | null> {
  try {
    const r = await fetch(`${API_ORIGIN}/engines/public/read/${encodeURIComponent(symbol)}`, { next: { revalidate: 3600 } });
    if (!r.ok) return null;
    return (await r.json()) as DriverConsultation & { note?: string };
  } catch {
    return null;
  }
}

async function loadFrontier(symbol: string): Promise<FrontierResponse | null> {
  try {
    const r = await fetch(`${API_ORIGIN}/engines/drivers/${encodeURIComponent(symbol)}/frontier`, { next: { revalidate: 3600 } });
    if (!r.ok) return null;
    return (await r.json()) as FrontierResponse;
  } catch {
    return null;
  }
}

async function loadHistory(symbol: string, driverId: string | null | undefined): Promise<BarHistory | null> {
  if (!driverId) return null;
  try {
    const r = await fetch(`${API_ORIGIN}/engines/drivers/${encodeURIComponent(symbol)}/history?driver_id=${encodeURIComponent(driverId)}`, { next: { revalidate: 3600 } });
    if (!r.ok) return null;
    return (await r.json()) as BarHistory;
  } catch {
    return null;
  }
}

export async function generateMetadata({ params }: { params: Promise<{ symbol: string }> }): Promise<Metadata> {
  const sym = clean((await params).symbol);
  if (!sym) return { title: "Read" };
  const c = await load(sym);
  const spot = c?.price?.spot;
  const atTrend = c?.price?.at_trend;
  const driver = c?.expectations?.sentence?.parts?.label;
  const desc = c && spot != null && atTrend != null
    ? `What ${sym}'s price assumes: spot versus the model at each driver trend, plus the reported driver${driver ? ` (${driver})` : ""} that closes the gap alone.`
    : `What ${sym}'s price assumes, driver by driver, from the company's own filings.`;
  return {
    title: `${sym}: what the price assumes`,
    description: desc,
    alternates: { canonical: `/read/${sym}` },
    openGraph: { title: `${sym}: what the price assumes`, description: desc, url: `${SITE_URL}/read/${sym}`, type: "article" },
  };
}

export default async function PublicReadPage({ params }: { params: Promise<{ symbol: string }> }) {
  const sym = clean((await params).symbol);
  if (!sym) notFound();
  const [c, frontier] = await Promise.all([load(sym), loadFrontier(sym)]);
  if (!c || !c.ok) notFound();
  const history = await loadHistory(sym, c.expectations?.sentence?.parts?.driver_id);
  const asOf = (c.price?.stamp as any)?.as_of ?? null;
  return (
    <div className="landing">
      <LandingNav current="home" />
      <main style={{ maxWidth: 980, margin: "0 auto", padding: "40px 24px 64px" }}>
        <ReadArticle c={c} asOf={asOf} frontier={frontier} history={history} />
      </main>
    </div>
  );
}
