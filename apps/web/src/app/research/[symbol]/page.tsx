import { Metadata } from "next";
import Link from "next/link";

/* ------------------------------------------------------------------ */
/*  Top 50 symbols for static generation                               */
/* ------------------------------------------------------------------ */
const TOP_50 = [
  "AAPL","MSFT","GOOGL","AMZN","NVDA","META","TSLA","BRK-B","JPM","V",
  "UNH","MA","HD","PG","JNJ","ABBV","MRK","AVGO","COST","PEP",
  "KO","WMT","ADBE","CRM","NFLX","AMD","CSCO","TMO","ACN","LIN",
  "TXN","QCOM","DHR","AMGN","PM","LOW","NEE","UNP","HON","RTX",
  "INTC","BA","CAT","GE","ISRG","SPGI","BLK","ADP","MDLZ","GILD",
];

export function generateStaticParams() {
  return TOP_50.map((s) => ({ symbol: s.toLowerCase() }));
}

/* ------------------------------------------------------------------ */
/*  Data fetching                                                      */
/* ------------------------------------------------------------------ */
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
    title: `${sym} Stock Research — ${verdict}${sector} | Dawo`,
    // Phase 7.36 — research-not-predictions framing in metadata too.
    description: `Scenario-anchored research for ${sym} with explicit assumptions. Valuation analysis, forensic checks, and the conditions that hold or change the view. Current research view: ${verdict}.`,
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

        {/* Blurred preview teaser */}
        <div
          style={{
            position: "relative",
            background: "#18181b",
            border: "1px solid #27272a",
            borderRadius: 12,
            padding: 24,
            marginBottom: 32,
            overflow: "hidden",
          }}
        >
          <div style={{ filter: "blur(6px)", pointerEvents: "none" }}>
            <div
              style={{
                fontSize: 14,
                color: "#71717a",
                marginBottom: 12,
                textTransform: "uppercase",
                letterSpacing: 1,
              }}
            >
              Deep Research
            </div>
            <p style={{ color: "#a1a1aa", lineHeight: 1.6 }}>
              Forensic quality score: 7.2 / 9 (Strong). Beneish M-Score
              indicates low manipulation risk. Piotroski F-Score suggests solid
              financial health. Cash conversion ratio is healthy at 1.15x.
              Accruals quality is in the top quartile for the sector.
            </p>
            <p style={{ color: "#a1a1aa", lineHeight: 1.6, marginTop: 12 }}>
              Valuation: Trading at 18.3x forward earnings vs sector median
              22.1x. Reverse DCF implies 8.2% growth — below consensus 12.4%.
              FCF yield of 5.1% is attractive relative to peers.
            </p>
          </div>
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: 18, fontWeight: 600, marginBottom: 8 }}>
                Full research available on Dawo
              </div>
              <div style={{ fontSize: 14, color: "#a1a1aa", marginBottom: 16 }}>
                Forensic checks, valuation models, peer comparisons, and more
              </div>
            </div>
          </div>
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

      {/* JSON-LD for stock research page */}
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify({
            "@context": "https://schema.org",
            "@type": "Article",
            headline: `${sym} Stock Research and Analysis`,
            description: `AI-powered stock research for ${sym}. Institutional-grade signals and actionable insights.`,
            publisher: {
              "@type": "Organization",
              name: "Dawo",
            },
          }),
        }}
      />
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
