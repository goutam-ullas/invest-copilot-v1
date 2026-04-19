"use client";

/**
 * SymbolHero — Phase 7 above-the-fold for the per-symbol page.
 *
 * Three-column grid:
 *   Left   — identity row + price + target-band price chart
 *   Center — Conviction Compass (signature visual)
 *   Right  — Verdict strip (conviction / R-R / expected price / catalyst / trajectory)
 *
 * Reads the /analyst/research response (through useSymbolData) and
 * extracts only the fields each column needs — keeps the data plumbing
 * in one place so the hero components stay pure presentational.
 *
 * Graceful degradation: any missing field renders as "—" in its tile.
 * The hero ALWAYS renders (never returns null) so the page always has
 * an above-the-fold anchor.
 */

import React from "react";
import { ConvictionCompass } from "./ConvictionCompass";
import { HeroPriceChart, type PriceRow } from "./HeroPriceChart";
import { VerdictStrip } from "./VerdictStrip";
import type { GuidanceTrajectory } from "@/lib/symbolTypes";

export type SymbolHeroProps = {
  symbol: string;
  /** /analyst/research response (loose — extracted below). */
  data: any;
  /** Price history for the left-column chart. */
  priceSeries: PriceRow[];
  /** Pass-through to the VerdictStrip catalyst pill click. */
  onCatalystClick?: () => void;
  /** Pass-through to the Compass "Variant perception →" button. */
  onVariantPerceptionClick?: () => void;
};

export function SymbolHero({
  symbol,
  data,
  priceSeries,
  onCatalystClick,
  onVariantPerceptionClick,
}: SymbolHeroProps) {
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};

  // Identity
  const name: string | null = research?.name || null;
  const sector: string | null = research?.sector || null;
  const view: string = research?.analyst_view || research?.view || "NEUTRAL";

  // Prices
  const price: number | null =
    research?.price_snapshot?.price ?? data?.price_snapshot?.price ?? null;
  const high52: number | null =
    research?.price_snapshot?.["52w_high"] ?? null;
  const low52: number | null = research?.price_snapshot?.["52w_low"] ?? null;

  // Targets (Dawo)
  const targetLow: number | null = research?.target_range?.target_low ?? null;
  const targetBase: number | null = research?.target_range?.target_base ?? null;
  const targetHigh: number | null = research?.target_range?.target_high ?? null;

  // Scenarios (from narrative/scenarios sometimes; fall back to stress_summary)
  const scenarios = data?.scenarios || {};
  const bearPrice: number | null =
    scenarios?.bear?.price ?? ck?.stress_summary?.min_price ?? null;

  // Scorecard (ring thickness + debug)
  const scorecard =
    data?.scorecard || research?.scorecard || ck?.scorecard || null;

  // Phase 5.5 / 6 fields
  const upsidePct: number | null =
    typeof research?.upside_pct === "number" && research.upside_pct !== null
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof targetBase === "number"
      ? ((targetBase - price) / price) * 100
      : null;

  const variantPerception: string | null = ck?.variant_perception ?? null;
  const riskReward: number | null = ck?.risk_reward_ratio ?? null;
  const timeToCatalystDays: number | null = ck?.time_to_catalyst_days ?? null;
  const stressSummary = ck?.stress_summary || null;
  const expectedPrice: number | null = stressSummary?.expected_price ?? null;
  const nextCatalystTitle: string | null =
    Array.isArray(ck?.catalysts) && ck.catalysts.length > 0
      ? ck.catalysts[0]?.title ?? ck.catalysts[0]?.description ?? null
      : null;
  const guidanceTrajectory: GuidanceTrajectory | null = ck?.guidance_trajectory ?? null;

  // Sell-side (for Compass — currently unused in v2, kept for future dot overlay)
  const sellSidePt: number | null = ck?.sell_side_pt ?? null;
  const sellSidePtHigh: number | null = ck?.sell_side_pt_high ?? null;
  const conviction: number | null = research?.conviction ?? null;

  return (
    <div
      style={{
        display: "grid",
        // Min widths sum to 760px (+ gaps) so the hero fits in narrower center
        // panes without horizontal scroll. Fr weights still distribute spare
        // space so the price chart dominates at wide widths.
        gridTemplateColumns: "minmax(260px, 1.4fr) minmax(240px, 0.85fr) minmax(200px, 0.7fr)",
        gap: 20,
        padding: "16px 0 24px",
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
      }}
    >
      {/* ───────────────── Left column: identity + price chart ───────────────── */}
      <div style={{ display: "flex", flexDirection: "column", gap: 12, minWidth: 0 }}>
        <IdentityStrip
          symbol={symbol}
          name={name}
          sector={sector}
          price={price}
          high52={high52}
          low52={low52}
        />
        <HeroPriceChart
          priceSeries={priceSeries}
          targetLow={targetLow}
          targetBase={targetBase}
          targetHigh={targetHigh}
          view={view}
        />
      </div>

      {/* ───────────────── Center column: Conviction Compass ───────────────── */}
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "center",
          minWidth: 0,
        }}
      >
        <ConvictionCompass
          view={view}
          scorecard={scorecard}
          upsidePct={upsidePct}
          variantPerception={variantPerception}
          onReadFull={onVariantPerceptionClick}
          currentPrice={price}
          bearPrice={bearPrice}
          basePrice={targetBase}
          consensusPrice={sellSidePt}
          streetHighPrice={sellSidePtHigh}
        />
      </div>

      {/* ───────────────── Right column: verdict strip ───────────────── */}
      <div style={{ minWidth: 0 }}>
        <VerdictStrip
          conviction={conviction}
          riskReward={riskReward}
          expectedPrice={expectedPrice}
          currentPrice={price}
          timeToCatalystDays={timeToCatalystDays}
          nextCatalystTitle={nextCatalystTitle}
          guidanceTrajectory={guidanceTrajectory}
          stressSummary={stressSummary}
          onCatalystClick={onCatalystClick}
        />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Identity strip — ticker, name, sector, live price with 52w context
// ---------------------------------------------------------------------------

function IdentityStrip({
  symbol,
  name,
  sector,
  price,
  high52,
  low52,
}: {
  symbol: string;
  name: string | null;
  sector: string | null;
  price: number | null;
  high52: number | null;
  low52: number | null;
}) {
  const in52wRange =
    typeof price === "number" && typeof high52 === "number" && typeof low52 === "number" && high52 > low52
      ? ((price - low52) / (high52 - low52)) * 100
      : null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <span
          style={{
            fontSize: "1.6rem",
            fontWeight: 700,
            letterSpacing: "-0.02em",
            color: "var(--text, #e8eaed)",
          }}
        >
          {symbol}
        </span>
        {name && (
          <span
            style={{
              fontSize: "0.92rem",
              color: "var(--muted, #9ca3af)",
              maxWidth: 280,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={name}
          >
            {name}
          </span>
        )}
      </div>
      {sector && (
        <div style={{ fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
          {sector}
        </div>
      )}

      <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginTop: 4 }}>
        <span
          style={{
            fontSize: "1.5rem",
            fontWeight: 700,
            color: "var(--text)",
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {typeof price === "number" ? `$${price.toFixed(2)}` : "—"}
        </span>
        {typeof low52 === "number" && typeof high52 === "number" && (
          <div style={{ display: "flex", alignItems: "center", gap: 8, flex: 1, maxWidth: 280 }}>
            <span style={{ fontSize: "0.66rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              ${low52.toFixed(0)}
            </span>
            <div
              style={{
                position: "relative",
                height: 3,
                flex: 1,
                background: "var(--border, rgba(255,255,255,0.1))",
                borderRadius: 2,
              }}
            >
              {typeof in52wRange === "number" && (
                <div
                  style={{
                    position: "absolute",
                    top: -3,
                    left: `${Math.max(0, Math.min(100, in52wRange))}%`,
                    width: 3,
                    height: 9,
                    background: "var(--text)",
                    borderRadius: 1,
                    transform: "translateX(-50%)",
                  }}
                  title={`52w range position: ${in52wRange.toFixed(0)}%`}
                />
              )}
            </div>
            <span style={{ fontSize: "0.66rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
              ${high52.toFixed(0)}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
