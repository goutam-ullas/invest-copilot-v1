"use client";

/**
 * /preview/compass — Phase 7 visual-validation route.
 *
 * Renders the ConvictionCompass for 5 diversity symbols with BAKED-IN
 * mock data from the day-0 diagnostic (pulled from production 2026-04-19).
 * Using mock data (not live fetch) because:
 *   - The main /analyst/research endpoint requires Supabase auth
 *   - The public /stock/demo endpoint is restricted to AAPL only
 *   - This route's purpose is visual design validation, not plumbing
 * When the Compass is integrated into the real SymbolPage (PR1 cont.),
 * it pulls live data through the authenticated SWR path.
 *
 * Access: /preview/compass (no auth, no production surfacing).
 */

import { ConvictionCompass } from "@/components/symbol/hero/ConvictionCompass";

// ---------------------------------------------------------------------------
// Day-0 diagnostic data, pulled 2026-04-19 from production analyst_research
// ---------------------------------------------------------------------------

type MockRow = {
  symbol: string;
  view: "POSITIVE" | "NEUTRAL" | "NEGATIVE";
  conviction: number;
  price: number;
  targetBase: number | null;
  bearPrice: number | null;
  sellSidePt: number;
  sellSidePtHigh: number;
  riskReward: number | null;
  variantPerception: string;
  scorecard: {
    valuation: number;
    quality: number;
    momentum: number;
    consensus: number;
    risk: number;
    optionality: number;
  };
};

const MOCK: MockRow[] = [
  {
    symbol: "UBER",
    view: "NEUTRAL",
    conviction: 40,
    price: 69.99,
    targetBase: 79.80,
    bearPrice: 36.66,
    sellSidePt: 105.04,
    sellSidePtHigh: 125,
    riskReward: 1.4,
    variantPerception:
      "Street consensus appears focused on aggregate growth metrics (9.5% revenue CAGR) while underweighting segment-specific value drivers. Our segment analysis shows Mobility contributing 75% of enterprise value with superior unit economics.",
    scorecard: { valuation: 60, quality: 65, momentum: 55, consensus: 50, risk: 40, optionality: 70 },
  },
  {
    symbol: "NVDA",
    view: "POSITIVE",
    conviction: 50,
    price: 182.81,
    targetBase: 232.08,
    bearPrice: 162.46,
    sellSidePt: 277.82,
    sellSidePtHigh: 400,
    riskReward: 2.1,
    variantPerception:
      "Street models 22% forward revenue growth based on current AI training demand; we model 28% incorporating agentic AI inference inflection where inference capex exceeds training by 5-10x in 2026-2027.",
    scorecard: { valuation: 55, quality: 80, momentum: 75, consensus: 60, risk: 45, optionality: 85 },
  },
  {
    symbol: "JPM",
    view: "NEGATIVE",
    conviction: 50,
    price: 302.55,
    targetBase: 257.96,
    bearPrice: 212.06,
    sellSidePt: 335.9,
    sellSidePtHigh: 391,
    riskReward: 0.73,
    variantPerception:
      "Consensus focuses on JPM's exceptional management execution (88% beat rate) and market share gains post-SVB, pricing in 41.5% implied growth. We see the Piotroski 2/9 score as a leading indicator of unsustainable accruals.",
    scorecard: { valuation: 40, quality: 35, momentum: 50, consensus: 65, risk: 25, optionality: 40 },
  },
  {
    symbol: "TSLA",
    view: "NEGATIVE",
    conviction: 72,
    price: 417.44,
    targetBase: null, // safety-gated
    bearPrice: null,
    sellSidePt: 459.14,
    sellSidePtHigh: 548,
    riskReward: 0.45,
    variantPerception:
      "Street consensus implicitly models successful Robotaxi monetization and 20%+ EBITDA margins by 2027-2028 to justify current multiples. We model higher execution risk: Robotaxi timeline slippage + margin compression from price cuts.",
    scorecard: { valuation: 20, quality: 50, momentum: 55, consensus: 35, risk: 25, optionality: 60 },
  },
  {
    symbol: "AAPL",
    view: "NEUTRAL",
    conviction: 36,
    price: 255.78,
    targetBase: 258.40,
    bearPrice: 215.00,
    sellSidePt: 315.91,
    sellSidePtHigh: 350,
    riskReward: 1.48,
    variantPerception:
      "The Street models mid-single digit revenue growth extrapolated from the mature portfolio; we see potential for 6-8% organic growth driven by services monetization acceleration + Vision Pro ecosystem maturity in 2026-2027.",
    scorecard: { valuation: 45, quality: 80, momentum: 55, consensus: 60, risk: 55, optionality: 65 },
  },
];

function pctUpside(price: number, target: number | null | undefined): number | null {
  if (target == null || price <= 0) return null;
  return ((target - price) / price) * 100;
}

function pctDownside(price: number, bearPrice: number | null | undefined): number | null {
  if (bearPrice == null || price <= 0) return null;
  return ((price - bearPrice) / price) * 100;
}

export default function CompassPreviewPage() {
  return (
    <div
      style={{
        padding: "32px 24px",
        minHeight: "100vh",
        background: "var(--bg, #0a0b0d)",
        color: "var(--text, #e8eaed)",
      }}
    >
      <div style={{ maxWidth: 1400, margin: "0 auto" }}>
        <header style={{ marginBottom: 24 }}>
          <h1
            style={{
              fontSize: "1.6rem",
              fontWeight: 700,
              marginBottom: 6,
            }}
          >
            ConvictionCompass — visual preview
          </h1>
          <p
            style={{
              color: "var(--muted, #9ca3af)",
              fontSize: "0.9rem",
              maxWidth: 820,
              lineHeight: 1.55,
            }}
          >
            Phase 7 signature visual for the per-symbol hero. Rendered with
            baked-in mock data from production (2026-04-19 diagnostic snapshot)
            because the live <code>/analyst/research</code> endpoint requires
            auth. Live-data wiring ships with the full SymbolPage integration.
          </p>
          <div
            style={{
              marginTop: 10,
              fontSize: "0.8rem",
              color: "var(--muted)",
              lineHeight: 1.6,
            }}
          >
            <strong style={{ color: "var(--text)" }}>Encoding (v2):</strong>{" "}
            Ring color = view · Ring thickness = scorecard vote margin ·{" "}
            Center number = Dawo upside% to base target ·{" "}
            Strip below = Bear / Now / Base (Dawo, view-colored) / Consensus / Street hi
            on a red→green gradient.
          </div>
        </header>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(420px, 1fr))",
            gap: 20,
          }}
        >
          {MOCK.map((row) => (
            <CompassCard key={row.symbol} row={row} />
          ))}
        </div>

        <footer
          style={{
            marginTop: 40,
            padding: 16,
            borderRadius: 8,
            background: "var(--card, #16181c)",
            border: "1px solid var(--border, rgba(255,255,255,0.06))",
            fontSize: "0.85rem",
            color: "var(--muted)",
            lineHeight: 1.6,
          }}
        >
          <strong style={{ color: "var(--text)" }}>Reading guide (v2)</strong>
          <ul style={{ marginTop: 8, paddingLeft: 18 }}>
            <li>
              <strong>Ring color</strong> = Dawo's view. POS = green, NEU = amber,
              NEG = red.
            </li>
            <li>
              <strong>Thick ring</strong> = scorecard is unanimous (all 6 dims point
              the same direction). Thin ring = ambivalent evidence.
            </li>
            <li>
              <strong>Center number</strong> = Dawo upside% to base target; "—"
              when target is safety-gated (TSLA case).
            </li>
            <li>
              <strong>Strip below</strong>: horizontal price axis with Bear /
              Now / Base (Dawo, view-colored triangle) / Consensus (gray
              triangle) / Street hi (gray tick). Gradient rails go red → amber →
              green. Gaps between Now, Base, Consensus, Street make the variant
              perception magnitude visible at a glance.
            </li>
            <li>
              <strong>v1 → v2 changes</strong>: removed the inner arrow, 3 ring
              dots, and divergence arc — those were trying to encode
              too much on one shape. Moved target positions to the explicit
              strip where they read cleanly.
            </li>
          </ul>
        </footer>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Per-symbol card
// ---------------------------------------------------------------------------

function CompassCard({ row }: { row: MockRow }) {
  const dawoUpsidePct = pctUpside(row.price, row.targetBase);
  const consensusUpsidePct = pctUpside(row.price, row.sellSidePt);
  const streetUpsidePct = pctUpside(row.price, row.sellSidePtHigh);
  const downsidePct = pctDownside(row.price, row.bearPrice);

  const viewColor =
    row.view === "POSITIVE"
      ? "var(--tone-good, #4ade80)"
      : row.view === "NEGATIVE"
      ? "var(--tone-bad, #f87171)"
      : "var(--tone-warn, #fbbf24)";

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.06))",
        borderRadius: 12,
        padding: 20,
        display: "flex",
        flexDirection: "column",
        gap: 16,
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          gap: 12,
        }}
      >
        <div>
          <div style={{ fontSize: "1.3rem", fontWeight: 700 }}>{row.symbol}</div>
          <div
            style={{
              fontSize: "0.75rem",
              color: "var(--muted)",
              marginTop: 2,
            }}
          >
            ${row.price.toFixed(2)}
            {" · "}
            <span style={{ color: viewColor, fontWeight: 600 }}>{row.view}</span>
            {" · "}
            conv {row.conviction}
          </div>
        </div>
      </header>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "320px 1fr",
          gap: 16,
          alignItems: "center",
        }}
      >
        <ConvictionCompass
          view={row.view}
          scorecard={row.scorecard}
          upsidePct={dawoUpsidePct}
          variantPerception={row.variantPerception}
          currentPrice={row.price}
          bearPrice={row.bearPrice}
          basePrice={row.targetBase}
          consensusPrice={row.sellSidePt}
          streetHighPrice={row.sellSidePtHigh}
        />

        <div
          style={{
            fontSize: "0.72rem",
            lineHeight: 1.55,
            color: "var(--muted)",
          }}
        >
          <SignalRow label="Dawo upside" value={fmtPct(dawoUpsidePct)} highlight={row.view === "POSITIVE" || row.view === "NEGATIVE"} />
          <SignalRow label="Consensus upside" value={fmtPct(consensusUpsidePct)} />
          <SignalRow label="Street hi upside" value={fmtPct(streetUpsidePct)} />
          <SignalRow label="Downside (bear)" value={fmtPct(downsidePct)} />
          <SignalRow
            label="Target base"
            value={row.targetBase != null ? `$${row.targetBase.toFixed(2)}` : "— (gated)"}
          />
          <SignalRow
            label="R/R ratio"
            value={row.riskReward != null ? row.riskReward.toFixed(2) : "—"}
          />
          <div
            style={{
              marginTop: 10,
              padding: 8,
              background: "var(--card2, #1a1c20)",
              borderRadius: 6,
              fontSize: "0.68rem",
              color: "var(--text)",
              lineHeight: 1.5,
            }}
          >
            <strong>Variant perception:</strong>
            <br />
            {row.variantPerception}
          </div>
        </div>
      </div>
    </div>
  );
}

function SignalRow({
  label,
  value,
  highlight,
}: {
  label: string;
  value: string;
  highlight?: boolean;
}) {
  return (
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        gap: 8,
        fontWeight: highlight ? 600 : 400,
      }}
    >
      <span>{label}</span>
      <span
        style={{
          color: "var(--text)",
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {value}
      </span>
    </div>
  );
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
}
