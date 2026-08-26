import { Metadata } from "next";
import Link from "next/link";
import { TOP_SYMBOLS } from "@/lib/topSymbols";

/* ------------------------------------------------------------------ */
/*  Static generation — shared top-50 list (see lib/topSymbols)        */
/* ------------------------------------------------------------------ */
// Only the prebuilt top-50 tickers are valid routes; any other symbol 404s
// (stops an unlimited supply of thin "no data" pages diluting crawl budget).
export const dynamicParams = false;

export function generateStaticParams() {
  return TOP_SYMBOLS.map((s) => ({ symbol: s.toLowerCase() }));
}

/* ------------------------------------------------------------------ */
/*  Data fetching                                                      */
/* ------------------------------------------------------------------ */
// Same env-aware form as robots.ts and sitemap.ts, so the absolute URLs in
// this page's JSON-LD match the ones the sitemap advertises. There are now
// five copies of this constant across the app — worth collapsing into one
// module, but not in this change.
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai").trim();

const API_BASE =
  process.env.API_BASE_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "https://api-morning-silence-6501.fly.dev";

interface PublicResearch {
  symbol: string;
  analyst_view: string | null;
  conviction: string | null;
  sector: string | null;
  latest_price: number | null;
  upside_pct: number | null;
}

async function fetchPublicResearch(
  symbol: string,
): Promise<PublicResearch | null> {
  try {
    const res = await fetch(
      `${API_BASE}/engines/research/public/${symbol.toUpperCase()}`,
      { next: { revalidate: 3600 } },
    );
    if (!res.ok) return null;
    return res.json();
  } catch {
    return null;
  }
}

/* ------------------------------------------------------------------ */
/*  Page summary                                                       */
/* ------------------------------------------------------------------ */
/** The single source for this page's human-readable summary.
 *
 *  generateMetadata() and the JSON-LD block used to build their own
 *  strings independently, and drifted: the structured-data description was
 *  boilerplate varying only by ticker, so all 50 pre-generated pages
 *  shipped what reads to a crawler as one duplicated description, while
 *  contradicting the richer <meta> description on the same page. Both now
 *  call this.
 *
 *  Every optional field is guarded — a symbol with a verdict but no price
 *  still produces a sentence, and a symbol with nothing produces the
 *  generic fallback (those pages are noindex'd anyway, see robots below). */
function describeSymbol(sym: string, data: PublicResearch | null): string {
  const base =
    `Scenario-anchored research on ${sym} with explicit assumptions — valuation ` +
    `analysis, forensic checks, and the conditions that would hold or change the view.`;
  if (!data) return base;

  const facts: string[] = [];
  if (data.analyst_view) facts.push(`Research view: ${data.analyst_view}`);
  if (data.conviction) facts.push(`conviction ${data.conviction}%`);
  if (data.upside_pct != null) {
    // upside_pct is stored as a FRACTION (0.14 = +14%), matching the body.
    const pct = (data.upside_pct * 100).toFixed(1);
    facts.push(`upside ${data.upside_pct >= 0 ? "+" : ""}${pct}%`);
  }
  if (data.latest_price != null) facts.push(`last $${data.latest_price.toFixed(2)}`);

  const sector = data.sector ? ` ${data.sector} sector.` : "";
  return facts.length ? `${base}${sector} ${facts.join(", ")}.` : `${base}${sector}`;
}

/* ------------------------------------------------------------------ */
/*  Dynamic metadata                                                   */
/* ------------------------------------------------------------------ */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ symbol: string }>;
}): Promise<Metadata> {
  const { symbol } = await params;
  const sym = symbol.toUpperCase();
  const data = await fetchPublicResearch(sym);
  const verdict = data?.analyst_view ?? "Analysis";
  const sector = data?.sector ? ` | ${data.sector}` : "";

  return {
    // Self-referential canonical (was inheriting the homepage's "/" default →
    // every research page was telling Google it was a duplicate of the home page).
    alternates: { canonical: `/research/${symbol.toLowerCase()}` },
    // No real data yet → noindex the thin shell; it flips to indexable
    // automatically once the public endpoint serves data for this symbol.
    robots: data ? undefined : { index: false, follow: true },
    // absolute → bypass the root "%s - Dawo" template (avoids "… | Dawo - Dawo")
    title: { absolute: `${sym} Stock Research — ${verdict}${sector} | Dawo` },
    // Phase 7.36 — research-not-predictions framing in metadata too.
    description: describeSymbol(sym, data),
    openGraph: {
      title: `${sym} Stock Research | Dawo`,
      description: `Scenario-anchored analysis for ${sym}. Research view: ${verdict}.`,
      type: "article",
    },
    twitter: {
      card: "summary",
      title: `${sym} Stock Research | Dawo`,
      description: `Scenario-anchored analysis for ${sym}. Research view: ${verdict}.`,
    },
  };
}

/* ------------------------------------------------------------------ */
/*  Page component                                                     */
/* ------------------------------------------------------------------ */
export default async function PublicResearchPage({
  params,
}: {
  params: Promise<{ symbol: string }>;
}) {
  const { symbol } = await params;
  const sym = symbol.toUpperCase();
  const data = await fetchPublicResearch(sym);

  return (
    <main
      style={{
        minHeight: "100vh",
        background: "#0f1117",
        color: "#e4e4e7",
        fontFamily:
          '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
      }}
    >
      {/* Nav */}
      <nav
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "16px 24px",
          borderBottom: "1px solid #27272a",
        }}
      >
        <Link
          href="/"
          style={{
            color: "#1A8FD4",
            fontWeight: 700,
            fontSize: 20,
            textDecoration: "none",
          }}
        >
          Dawo
        </Link>
        <Link
          href="/login"
          style={{
            color: "#1A8FD4",
            fontSize: 14,
            textDecoration: "none",
            border: "1px solid #1A8FD4",
            borderRadius: 6,
            padding: "6px 16px",
          }}
        >
          Sign in
        </Link>
      </nav>

      {/* Content */}
      <div style={{ maxWidth: 720, margin: "0 auto", padding: "48px 24px" }}>
        <h1 style={{ fontSize: 32, fontWeight: 700, marginBottom: 8 }}>
          {sym} Stock Research
        </h1>

        {data ? (
          <>
            {/* Summary row */}
            <div
              style={{
                display: "flex",
                gap: 24,
                flexWrap: "wrap",
                marginBottom: 32,
                fontSize: 15,
                color: "#a1a1aa",
              }}
            >
              {data.sector && <span>Sector: {data.sector}</span>}
              {data.latest_price != null && (
                <span>Price: ${data.latest_price.toFixed(2)}</span>
              )}
              {data.upside_pct != null && (
                <span>
                  Upside:{" "}
                  <span
                    style={{
                      color: data.upside_pct >= 0 ? "#4ade80" : "#f87171",
                    }}
                  >
                    {/* Phase 7.22/F2: DB stores upside_pct as a fraction
                        (0.14 = +14%). Multiply by 100 for display. */}
                    {data.upside_pct >= 0 ? "+" : ""}
                    {(data.upside_pct * 100).toFixed(1)}%
                  </span>
                </span>
              )}
            </div>

            {/* Verdict card */}
            <div
              style={{
                background: "#18181b",
                border: "1px solid #27272a",
                borderRadius: 12,
                padding: 24,
                marginBottom: 32,
              }}
            >
              <div
                style={{
                  fontSize: 13,
                  textTransform: "uppercase",
                  letterSpacing: 1,
                  color: "#71717a",
                  marginBottom: 8,
                }}
              >
                Research view
              </div>
              <div
                style={{
                  fontSize: 24,
                  fontWeight: 700,
                  color: verdictColor(data.analyst_view),
                }}
              >
                {data.analyst_view ?? "Pending"}
              </div>
              {data.conviction && (
                <div style={{ fontSize: 14, color: "#a1a1aa", marginTop: 4 }}>
                  Conviction: {data.conviction}%
                </div>
              )}
            </div>
          </>
        ) : (
          <div
            style={{
              background: "#18181b",
              border: "1px solid #27272a",
              borderRadius: 12,
              padding: 24,
              marginBottom: 32,
              color: "#a1a1aa",
            }}
          >
            <p>
              No research data available for {sym} yet. Sign up to trigger
              on-demand analysis.
            </p>
          </div>
        )}

        {/* What's inside — generic, no fabricated numbers (the old block shipped
            hardcoded fake forensic/valuation figures into crawlable HTML). */}
        <div
          style={{
            background: "#18181b",
            border: "1px solid #27272a",
            borderRadius: 12,
            padding: 24,
            marginBottom: 32,
          }}
        >
          <div
            style={{
              fontSize: 14,
              color: "#71717a",
              marginBottom: 12,
              textTransform: "uppercase",
              letterSpacing: 1,
            }}
          >
            Full research on Dawo
          </div>
          <p style={{ color: "#a1a1aa", lineHeight: 1.6 }}>
            Inside Dawo, {sym} gets a complete research file: a valuation verdict with a conviction
            score, a DCF and peer-comparison fair-value range, forensic accounting checks (Beneish
            M-score, Piotroski F-score, Altman Z), scenario stress tests, and the Wall Street
            consensus — every figure traceable to its source filing or market feed.
          </p>
        </div>

        {/* CTA */}
        <div style={{ textAlign: "center" }}>
          <Link
            href="/login"
            style={{
              display: "inline-block",
              background: "#1578B5",
              color: "#fff",
              fontWeight: 600,
              fontSize: 16,
              padding: "12px 32px",
              borderRadius: 8,
              textDecoration: "none",
            }}
          >
            Sign up for full research depth
          </Link>
          <p
            style={{
              fontSize: 13,
              color: "#71717a",
              marginTop: 12,
            }}
          >
            Starter plan includes 1 research card per day.
            Pro unlocks unlimited depth.
          </p>
        </div>
      </div>

      {/* JSON-LD — only when there is real research behind the page. The
          no-data shell is noindex'd (see generateMetadata), so emitting
          Article markup for it would describe research that does not exist.
          headline mirrors the <title> rather than restating it differently,
          and the description comes from describeSymbol() so it can no longer
          drift from the <meta> one. */}
      {data && (
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "Article",
              headline: `${sym} Stock Research${data.analyst_view ? ` — ${data.analyst_view}` : ""}`,
              description: describeSymbol(sym, data),
              url: `${SITE_URL}/research/${sym.toLowerCase()}`,
              mainEntityOfPage: {
                "@type": "WebPage",
                "@id": `${SITE_URL}/research/${sym.toLowerCase()}`,
              },
              about: {
                "@type": "Corporation",
                name: sym,
                tickerSymbol: sym,
              },
              author: { "@type": "Organization", name: "Dawo", url: SITE_URL },
              publisher: {
                "@type": "Organization",
                name: "Dawo",
                url: SITE_URL,
              },
              isAccessibleForFree: true,
            }),
          }}
        />
      )}
    </main>
  );
}

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */
function verdictColor(view: string | null | undefined): string {
  if (!view) return "#a1a1aa";
  const v = view.toLowerCase();
  if (v.includes("buy") || v.includes("bullish")) return "#4ade80";
  if (v.includes("sell") || v.includes("bearish")) return "#f87171";
  if (v.includes("hold") || v.includes("neutral")) return "#fbbf24";
  return "#e4e4e7";
}
