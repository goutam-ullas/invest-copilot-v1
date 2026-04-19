"use client";

/**
 * SymbolHero — Phase 7.1 above-the-fold for the per-symbol page.
 *
 * Stacked-row layout (replaces the earlier 3-column compass grid):
 *
 *   Row 1   IdentityRow      — ticker · name · sector · actions (held)
 *   Row 2   MarketStateRow   — price · day change · 52w rail · mkt cap
 *   Row 2b  PositionStrip    — held only: shares · value · P&L · weight
 *   Row 3   Price chart │ ViewPanel   — 2-col split
 *   Row 4   TargetStrip     — full-width spine: Bear→Now→Base→Cons→Str
 *
 * Pulls all numeric inputs from the loose `/analyst/research` shape,
 * degrading to "—" when a field is null. The compass is gone; target
 * strip + ViewGauge carry the signature-visual load per Phase 7.1.
 */

import React from "react";
import { HeroPriceChart, type PriceRow } from "./HeroPriceChart";
import { IdentityRow } from "./IdentityRow";
import { MarketStateRow } from "./MarketStateRow";
import { PositionStrip } from "./PositionStrip";
import { ViewPanel } from "./ViewPanel";
import { TargetStrip } from "./TargetStrip";
import type { HoldingSnapshot } from "@/lib/signals";

export type SymbolHeroProps = {
  symbol: string;
  /** /analyst/research response (loose — extracted below). */
  data: any;
  /** Price history for the left-column chart. */
  priceSeries: PriceRow[];
  /** User's position, when held. Drives PositionStrip + action buttons. */
  holding?: HoldingSnapshot | null;
  /** Pass-through to the catalyst pill click. */
  onCatalystClick?: () => void;
  /** Refresh portfolio after edit/delete (PositionActions). */
  onRefresh?: () => void;
  /** Dismiss the slide-over after delete (PositionActions). */
  onClose?: () => void;
};

function toneForView(view?: string | null): string {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "var(--tone-good, #4ade80)";
  if (v === "NEGATIVE" || v === "SELL") return "var(--tone-bad, #f87171)";
  return "var(--tone-warn, #fbbf24)";
}

export function SymbolHero({
  symbol,
  data,
  priceSeries,
  holding,
  onCatalystClick,
  onRefresh,
  onClose,
}: SymbolHeroProps) {
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};

  // Identity
  const name: string | null = research?.name || holding?.company_name || null;
  const sector: string | null = research?.sector || holding?.sector || null;
  const industry: string | null = research?.industry || null;
  const isEtf: boolean = Boolean(research?.is_etf || data?.is_etf);

  // Market state
  const price: number | null =
    research?.price_snapshot?.price ??
    data?.price_snapshot?.price ??
    research?.price_snapshot?.close ??
    data?.price_snapshot?.close ??
    null;
  const dayChangePct: number | null =
    data?.price_snapshot?.change_pct_1d ??
    research?.price_snapshot?.change_pct_1d ??
    holding?.day_change_pct ??
    null;
  const high52: number | null = research?.price_snapshot?.["52w_high"] ?? null;
  const low52: number | null = research?.price_snapshot?.["52w_low"] ?? null;
  const marketCap: number | null = research?.price_snapshot?.market_cap ?? null;

  // Dawo call
  const view: string = research?.analyst_view || research?.view || "NEUTRAL";
  const conviction: number | null = research?.conviction ?? null;

  // Targets
  const targetLow: number | null = research?.target_range?.target_low ?? null;
  const targetBase: number | null = research?.target_range?.target_base ?? null;
  const targetHigh: number | null = research?.target_range?.target_high ?? null;

  // Upside to base target
  const upsidePct: number | null =
    typeof research?.upside_pct === "number" && research.upside_pct !== null
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof targetBase === "number"
      ? ((targetBase - price) / price) * 100
      : null;

  // Scenarios / bear price for target strip
  const scenarios = data?.scenarios || {};
  const bearPrice: number | null =
    scenarios?.bear?.price ?? ck?.stress_summary?.min_price ?? null;

  // Consensus
  const sellSidePt: number | null = ck?.sell_side_pt ?? null;
  const sellSidePtHigh: number | null = ck?.sell_side_pt_high ?? null;

  // Next catalyst
  const timeToCatalystDays: number | null = ck?.time_to_catalyst_days ?? null;
  const nextCatalystTitle: string | null =
    Array.isArray(ck?.catalysts) && ck.catalysts.length > 0
      ? ck.catalysts[0]?.title ?? ck.catalysts[0]?.description ?? null
      : null;

  const viewColor = toneForView(view);

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 14,
        padding: "16px 0 20px",
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
      }}
    >
      {/* Row 1 — identity */}
      <IdentityRow
        symbol={symbol}
        name={name}
        sector={sector}
        industry={industry}
        isEtf={isEtf}
        holding={holding}
        onRefresh={onRefresh}
        onClose={onClose}
      />

      {/* Row 2 — market state */}
      <MarketStateRow
        price={price}
        dayChangePct={dayChangePct}
        high52={high52}
        low52={low52}
        marketCap={marketCap}
      />

      {/* Row 2b — held position (conditional) */}
      {holding && holding.qty != null && <PositionStrip holding={holding} />}

      {/* Row 3 — price chart │ view panel */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1.6fr) minmax(260px, 1fr)",
          gap: 16,
          alignItems: "stretch",
        }}
      >
        <div style={{ minWidth: 0, display: "flex", flexDirection: "column" }}>
          <HeroPriceChart
            priceSeries={priceSeries}
            targetLow={targetLow}
            targetBase={targetBase}
            targetHigh={targetHigh}
            view={view}
          />
        </div>
        <ViewPanel
          view={view}
          conviction={conviction}
          baseTargetPrice={targetBase}
          upsidePct={upsidePct}
          timeToCatalystDays={timeToCatalystDays}
          nextCatalystTitle={nextCatalystTitle}
          onCatalystClick={onCatalystClick}
        />
      </div>

      {/* Row 4 — target strip spine */}
      <TargetStrip
        currentPrice={price}
        bearPrice={bearPrice}
        basePrice={targetBase}
        consensusPrice={sellSidePt}
        streetHighPrice={sellSidePtHigh}
        viewColor={viewColor}
      />
    </div>
  );
}
