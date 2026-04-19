"use client";

/**
 * /preview/compass — Phase 7 visual-validation route.
 *
 * Renders the ConvictionCompass for 5 diversity symbols (UBER, NVDA,
 * JPM, TSLA, AAPL) with live data from the production /analyst/research
 * endpoint. Used to sanity-check the signature visual design before
 * building the surrounding hero + tab components.
 *
 * NOT for production surfacing — this is an engineering preview.
 * Access: /preview/compass (no auth required since it hits public
 * read endpoints). The route is client-side because the compass needs
 * live data and interactive hover behavior.
 */

import { useEffect, useState } from "react";
import { ConvictionCompass } from "@/components/symbol/hero/ConvictionCompass";

const PREVIEW_SYMBOLS = ["UBER", "NVDA", "JPM", "TSLA", "AAPL"] as const;

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ||
  "https://api-morning-silence-6501.fly.dev";

type PreviewRow = {
  symbol: string;
  loading: boolean;
  error?: string;
  data?: any; // raw /analyst/research payload
  // Derived signals displayed alongside the compass for debugging:
  derived?: {
    view?: string;
    conviction?: number;
    currentPrice?: number;
    dawoUpsidePct?: number | null;
    consensusUpsidePct?: number | null;
    streetUpsidePct?: number | null;
    downsidePct?: number | null;
    voteMargin?: number;
    variantPerception?: string | null;
    targetBase?: number | null;
    sellSidePt?: number | null;
    sellSidePtHigh?: number | null;
    riskReward?: number | null;
  };
};

function computeDerived(data: any): PreviewRow["derived"] {
  if (!data) return undefined;
  // `data` is the /analyst/research response with shape:
  //   { research: {...}, narrative: {...}, scorecard: {...},
  //     scenarios: {...}, price_snapshot: {...}, ... }
  const research = data?.research || {};
  const checklist = research?.checklist_json || data?.checklist_json || {};
  const price =
    research?.price_snapshot?.price ??
    data?.price_snapshot?.price ??
    null;
  const targetBase =
    research?.target_range?.target_base ??
    data?.target_range?.target_base ??
    null;
  const sellSidePt = checklist?.sell_side_pt ?? null;
  const sellSidePtHigh = checklist?.sell_side_pt_high ?? null;
  const upsidePct =
    typeof research?.upside_pct === "number"
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof targetBase === "number"
      ? ((targetBase - price) / price) * 100
      : null;
  const dawoUpsidePct = upsidePct;
  const consensusUpsidePct =
    typeof price === "number" && price > 0 && typeof sellSidePt === "number"
      ? ((sellSidePt - price) / price) * 100
      : null;
  const streetUpsidePct =
    typeof price === "number" && price > 0 && typeof sellSidePtHigh === "number"
      ? ((sellSidePtHigh - price) / price) * 100
      : null;
  // Downside %: derived from bear scenario price or negative of upside
  // as a loose fallback. Frontend uses the stress_summary or a real bear.
  const bearPrice =
    data?.scenarios?.bear?.price ??
    checklist?.stress_summary?.min_price ??
    null;
  const downsidePct =
    typeof price === "number" && price > 0 && typeof bearPrice === "number"
      ? ((price - bearPrice) / price) * 100
      : typeof upsidePct === "number" && upsidePct < 0
      ? Math.abs(upsidePct) * 0.8
      : typeof upsidePct === "number"
      ? upsidePct * 0.6 // rough symmetric fallback
      : null;

  return {
    view: research?.analyst_view || research?.view || undefined,
    conviction: research?.conviction ?? undefined,
    currentPrice: price ?? undefined,
    dawoUpsidePct,
    consensusUpsidePct,
    streetUpsidePct,
    downsidePct,
    voteMargin: undefined, // computed inside the Compass
    variantPerception: checklist?.variant_perception ?? null,
    targetBase,
    sellSidePt,
    sellSidePtHigh,
    riskReward: checklist?.risk_reward_ratio ?? null,
  };
}

export default function CompassPreviewPage() {
  const [rows, setRows] = useState<PreviewRow[]>(
    PREVIEW_SYMBOLS.map((s) => ({ symbol: s, loading: true })),
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const fetches = PREVIEW_SYMBOLS.map(async (sym) => {
        try {
          const url = `${API_BASE}/engines/analyst/research?symbol=${sym}`;
          // Public demo endpoint fallback if auth is required
          const res = await fetch(url, { cache: "no-store" }).catch(() =>
            fetch(`${API_BASE}/stock/demo/${sym}`, { cache: "no-store" }),
          );
          if (!res.ok) {
            return {
              symbol: sym,
              loading: false,
              error: `${res.status} ${res.statusText}`,
            };
          }
          const data = await res.json();
          return {
            symbol: sym,
            loading: false,
            data,
            derived: computeDerived(data),
          };
        } catch (e: any) {
          return { symbol: sym, loading: false, error: String(e?.message || e) };
        }
      });
      const results = await Promise.all(fetches);
      if (!cancelled) setRows(results);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div
      style={{
        padding: "32px 24px",
        minHeight: "100vh",
        background: "var(--bg)",
        color: "var(--text)",
      }}
    >
      <div style={{ maxWidth: 1400, margin: "0 auto" }}>
        <header style={{ marginBottom: 24 }}>
          <h1 style={{ fontSize: "1.6rem", fontWeight: 700, marginBottom: 6 }}>
            ConvictionCompass — visual preview
          </h1>
          <p style={{ color: "var(--muted)", fontSize: "0.9rem", maxWidth: 720 }}>
            Phase 7 signature visual for the per-symbol hero. Pulling live
            data from <code>/analyst/research</code> for 5 diversity symbols.
            Ring color = view, ring thickness = scorecard vote margin,
            arrow length + angle = upside% / risk-reward direction,
            3 dots on ring = Dawo / Consensus / Street positions.
          </p>
        </header>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(420px, 1fr))",
            gap: 20,
          }}
        >
          {rows.map((row) => (
            <CompassCard key={row.symbol} row={row} />
          ))}
        </div>

        <footer
          style={{
            marginTop: 40,
            padding: 16,
            borderRadius: 8,
            background: "var(--card)",
            border: "1px solid var(--border)",
            fontSize: "0.85rem",
            color: "var(--muted)",
            lineHeight: 1.6,
          }}
        >
          <strong style={{ color: "var(--text)" }}>Reading guide</strong>
          <ul style={{ marginTop: 8, paddingLeft: 18 }}>
            <li>
              <strong>Thick ring</strong> = scorecard is unanimous (all 6
              dims point same direction). Thin ring = ambivalent evidence.
            </li>
            <li>
              <strong>Arrow straight up</strong> = symmetric risk/reward.
              Arrow tilts right = upside-dominated; tilts down-left = downside-dominated.
            </li>
            <li>
              <strong>Dots spread</strong> &gt; 15pp = dashed divergence arc
              drawn — visible variant perception magnitude.
            </li>
            <li>
              When Dawo <code>target_base</code> is null (safety-gated DCF),
              the Dawo dot + arrow are hidden gracefully.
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

function CompassCard({ row }: { row: PreviewRow }) {
  const d = row.derived;
  return (
    <div
      style={{
        background: "var(--card)",
        border: "1px solid var(--border)",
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
            {d?.currentPrice != null ? `$${d.currentPrice.toFixed(2)}` : "—"}
            {d?.view ? (
              <span style={{ marginLeft: 8 }}>
                · <strong style={{ color: "var(--text)" }}>{d.view}</strong>{" "}
                ({d?.conviction ?? "—"})
              </span>
            ) : null}
          </div>
        </div>
      </header>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "260px 1fr",
          gap: 16,
          alignItems: "center",
        }}
      >
        {/* Compass */}
        {row.loading ? (
          <div
            style={{
              height: 240,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--muted)",
              fontSize: "0.8rem",
            }}
          >
            loading…
          </div>
        ) : row.error ? (
          <div
            style={{
              height: 240,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--tone-bad)",
              fontSize: "0.8rem",
            }}
          >
            error: {row.error}
          </div>
        ) : (
          <ConvictionCompass
            view={d?.view}
            upsidePct={d?.dawoUpsidePct ?? null}
            downsidePct={d?.downsidePct ?? null}
            consensusUpsidePct={d?.consensusUpsidePct ?? null}
            streetUpsidePct={d?.streetUpsidePct ?? null}
            variantPerception={d?.variantPerception ?? null}
            scorecard={extractScorecard(row.data)}
          />
        )}

        {/* Debug signal table */}
        <div
          style={{
            fontSize: "0.72rem",
            lineHeight: 1.5,
            color: "var(--muted)",
          }}
        >
          <SignalRow label="Dawo upside" value={fmtPct(d?.dawoUpsidePct)} />
          <SignalRow label="Consensus upside" value={fmtPct(d?.consensusUpsidePct)} />
          <SignalRow label="Street hi upside" value={fmtPct(d?.streetUpsidePct)} />
          <SignalRow label="Downside (bear)" value={fmtPct(d?.downsidePct)} />
          <SignalRow
            label="Target base"
            value={d?.targetBase != null ? `$${d.targetBase.toFixed(2)}` : "—"}
          />
          <SignalRow
            label="R/R ratio"
            value={d?.riskReward != null ? d.riskReward.toFixed(2) : "—"}
          />
          {d?.variantPerception ? (
            <div
              style={{
                marginTop: 8,
                padding: 8,
                background: "var(--card2)",
                borderRadius: 6,
                fontSize: "0.68rem",
                color: "var(--text)",
                lineHeight: 1.45,
                maxHeight: 120,
                overflow: "auto",
              }}
            >
              <strong>Variant perception:</strong>
              <br />
              {d.variantPerception}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function SignalRow({ label, value }: { label: string; value: string }) {
  return (
    <div
      style={{ display: "flex", justifyContent: "space-between", gap: 8 }}
    >
      <span>{label}</span>
      <span style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
        {value}
      </span>
    </div>
  );
}

function fmtPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
}

function extractScorecard(data: any) {
  const checklist =
    data?.research?.checklist_json || data?.checklist_json || {};
  const sc = checklist?.scorecard || data?.scorecard || {};
  return {
    valuation: sc?.valuation ?? null,
    quality: sc?.quality ?? null,
    momentum: sc?.momentum ?? null,
    consensus: sc?.consensus ?? null,
    risk: sc?.risk ?? null,
    optionality: sc?.optionality ?? null,
  };
}
