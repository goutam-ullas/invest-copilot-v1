"use client";

import { useMemo, useState } from "react";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from "recharts";
import { Jargon } from "@/components/shared/Jargon";
import { LoadingState } from "@/components/shared/LoadingState";
import { RichText } from "@/components/shared/RichText";
import { useFormat } from "@/lib/useFormat";
import { sanePrice } from "@/lib/format";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";
import {
  signalLabel, getSignalDisplayLabel, fmtMktCap, scoreColor,
  normalizeHolding, type HoldingSnapshot,
} from "@/lib/signals";
import { ResearchSection } from "@/components/research/ResearchSection";
import { ScorecardDisplay } from "@/components/research/ScorecardDisplay";
import { getTooltipStyle } from "@/components/charts/theme";
import type { ResearchContext } from "@/lib/researchContext";
import { extractCases } from "./thesis/extractCases";
import { SymbolHeader } from "./SymbolHeader";
import { TaxLotsList, EquityGrantsSection } from "./PositionBlock";
import { useSymbolData } from "./useSymbolData";

type Props = {
  symbol: string;
  /** Raw holding data; coerced via normalizeHolding. Present ⇒ user holds it. */
  holdingData?: any | null;
  /** Opportunity context (present ⇒ user clicked from an idea list). */
  context?: ResearchContext | null;
  /** Ask Dawo pass-through — renders the floating button when provided. */
  onAskDawo?: (prompt: string) => void;
  /** Called after edit/delete so callers can refetch portfolio state. */
  onRefresh?: () => void;
  /** Called after delete so the slide-over can dismiss. */
  onClose?: () => void;
  /** Current SymbolPage uses this; accepted here so legacy mode stays type-compatible. */
  onDecisionAction?: unknown;
};

const RANGES = [
  { key: "1m", label: "1M", days: 30 },
  { key: "3m", label: "3M", days: 90 },
  { key: "6m", label: "6M", days: 180 },
  { key: "1y", label: "1Y", days: 365 },
] as const;

/**
 * Unified per-symbol view. One continuous scroll, no tabs.
 * - `holdingData` present → position sections render inline (snapshot row,
 *   PositionBlock, Tax Lots).
 * - `context` present → opportunity context bar renders near the top.
 */
export function SymbolCard({
  symbol, holdingData, context, onAskDawo, onRefresh, onClose,
}: Props) {
  const { fmtC } = useFormat();
  const { planTier } = useAuth();

  // Sanitize holding data once at the boundary — downstream code sees only
  // `number | null` fields, never strings/NaN/undefined.
  const holding: HoldingSnapshot | null = useMemo(
    () => normalizeHolding(holdingData),
    [holdingData]
  );
  const held = holding != null && holding.qty != null;

  const {
    data, isEtf, etfData, priceSeries,
    forensic, catalysts, sentiment, taxLots,
    loading, lazyLoad,
  } = useSymbolData(symbol, held);

  const [range, setRange] = useState<string>("3m");
  const [taxLotsLoaded, setTaxLotsLoaded] = useState(false);

  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }

  // Cache miss — backend enqueued a fresh Lead Analyst run and returned
  // {status: "pending", research: null}. Show the same loading surface as
  // the in-flight case so the UI doesn't briefly flash an empty card.
  if ((data as any)?.status === "pending") {
    const msg = (data as any)?.message
      || `Running deep analysis for ${symbol} — typically ~2 minutes. Refresh shortly.`;
    return <LoadingState message={msg} variant="card" showProgress />;
  }

  // Even with no research, we render a graceful header + a friendly note so
  // click-throughs never show the generic ErrorBoundary fallback.
  const research = data?.research || {};
  const narrative = data?.narrative || {};
  const ck = research?.checklist_json || {};
  const scorecard = data?.scorecard || research?.scorecard || {};

  // Identity + market info — prefer research payload, fall back to the holding snapshot
  const name = research?.name || holding?.company_name || null;
  const sector = research?.sector || holding?.sector || null;
  const industry = research?.industry || null;

  const rawPrice =
    data?.price_snapshot?.price ??
    data?.price_snapshot?.close ??
    research?.price_snapshot?.price ??
    holding?.price ??
    holding?.mkt_price;
  const price = rawPrice != null && Number.isFinite(Number(rawPrice)) ? Number(rawPrice) : null;

  const rawDay = data?.price_snapshot?.change_pct_1d ?? holding?.day_change_pct;
  const dayChange = rawDay != null && Number.isFinite(Number(rawDay)) ? Number(rawDay) : null;

  // Defensive: coerce any value that will be rendered as a React child.
  // Backend sometimes returns objects where the UI expects strings; rendering
  // an object as {value} throws "Objects are not valid as a React child".
  const asStr = (v: any): string => {
    if (v == null) return "";
    if (typeof v === "string") return v;
    if (typeof v === "number" || typeof v === "boolean") return String(v);
    // Object/array — don't try to stringify; UI will skip falsy strings
    return "";
  };
  const asStrArr = (v: any): string[] => {
    if (!Array.isArray(v)) return [];
    return v.map((x) => asStr(x)).filter(Boolean);
  };

  const view: string | null = typeof research?.view === "string" ? research.view : null;
  const conviction: number | null =
    typeof research?.conviction === "number" ? research.conviction : null;
  const target = data?.target_range || research?.target_range;
  const upside = data?.upside_pct ?? research?.upside_pct ?? null;
  const thesisText: string = asStr(narrative.thesis) || asStr(research?.thesis) || "";
  const whyNow: string =
    asStr(data?.why_now) || asStr(research?.why_now) || asStr(context?.why_now) || "";
  const debate = data?.debate;
  const scenariosRaw = data?.scenarios || ck.scenarios;
  // Unified price-target cascade. `scenarios` is the richest source (structured
  // bear/base/bull with weights + triggers). When it's absent we fall through to
  // `target_range` (analyst engine target), then `sell_side_pt*` (consensus).
  // Ensures the Bull/Base/Bear tiles render whenever we have ANY price target.
  const tr: any = data?.target_range || research?.target_range;
  const priceTargets = {
    low:  scenariosRaw?.bear?.price ?? tr?.target_low  ?? ck?.sell_side_pt_low  ?? null,
    base: scenariosRaw?.base?.price ?? tr?.target_base ?? ck?.sell_side_pt      ?? null,
    high: scenariosRaw?.bull?.price ?? tr?.target_high ?? ck?.sell_side_pt_high ?? null,
  };
  const hasAnyTarget =
    priceTargets.low != null || priceTargets.base != null || priceTargets.high != null;
  // Prefer the raw scenarios only when it actually carries prices — a truthy-
  // but-empty `{}` would otherwise short-circuit the fallback below.
  const rawHasPrices = !!(
    scenariosRaw && (scenariosRaw.bear?.price != null || scenariosRaw.base?.price != null || scenariosRaw.bull?.price != null)
  );
  const scenarios = rawHasPrices
    ? scenariosRaw
    : hasAnyTarget
      ? {
          bear: priceTargets.low  != null ? { price: priceTargets.low  } : null,
          base: priceTargets.base != null ? { price: priceTargets.base } : null,
          bull: priceTargets.high != null ? { price: priceTargets.high } : null,
        }
      : null;
  // Bull/bear cases: prefer the Phase 7.5+ enriched precompute structures
  // (ck.bull_champion.items[] / ck.adversarial_challenge.items[]) — these
  // carry the substantive content. finalize_report's narrative.bull_cases /
  // bear_cases are frequently EMPTY on Phase 7.5+ rows, so reading them
  // alone (the old behaviour) showed blank cards. Fall back to narrative
  // cases, then to the legacy debate adjudication shape.
  const bullCases: any[] = extractCases(
    ck?.bull_champion,
    Array.isArray(narrative.bull_cases)
      ? narrative.bull_cases
      : debate?.adjudication?.bull_cases,
  );
  const bearCases: any[] = extractCases(
    ck?.adversarial_challenge,
    Array.isArray(narrative.bear_cases)
      ? narrative.bear_cases
      : debate?.adjudication?.bear_cases,
  );
  const probabilityBull: number | null =
    typeof debate?.adjudication?.probability_bull === "number"
      ? debate.adjudication.probability_bull
      : null;
  const primaryRisk: string =
    asStr(debate?.adjudication?.primary_risk) ||
    asStr(narrative.risks) ||
    asStr(ck?.primary_risk) ||
    "";
  const keyDisagreements: string[] = asStrArr(debate?.adjudication?.key_disagreements);
  const quotes: any[] = Array.isArray(narrative.quotes) ? narrative.quotes : [];
  const signals = data?.signals || ck?.signals_merged || {};
  const monitoring = data?.monitoring || ck?.monitoring;
  const forensicData = data?.forensic || (forensic ? {
    beneish_m: forensic.beneish_m,
    beneish_flag: forensic.beneish_flag,
    piotroski_f: forensic.piotroski_f,
  } : null);

  // Valuation metrics collected from multiple sources
  const vm: Record<string, any> = {};
  const sources = [data?.valuation || {}, data?.price_snapshot || {}, ck];
  for (const src of sources) {
    for (const [k, v] of Object.entries(src)) {
      if (v != null && vm[k] == null) vm[k] = v;
    }
  }

  const hasScenarios = scenarios && (scenarios.bear || scenarios.base || scenarios.bull);
  const hasResearch =
    !!research?.view ||
    !!research?.thesis ||
    !!narrative?.thesis ||
    (scorecard && Object.keys(scorecard).length > 0);

  // Filter price series by range
  const rangeDays = RANGES.find((r) => r.key === range)?.days || 90;
  const cutoff = new Date(); cutoff.setDate(cutoff.getDate() - rangeDays);
  const cutoffStr = cutoff.toISOString().slice(0, 10);
  let filteredPrices = priceSeries.filter((d) => d.date >= cutoffStr);
  if (filteredPrices.length < 2 && priceSeries.length > 0) filteredPrices = priceSeries;

  // Compute upside locally when the payload doesn't provide it — if we have a
  // base price target and a current price, the user should always see % upside.
  const derivedUpside: number | null =
    upside != null
      ? upside
      : priceTargets.base != null && price != null && price > 0
        ? priceTargets.base / price - 1
        : null;

  // Format upside (supports fractional and percent forms from the API)
  const upsideStr = derivedUpside != null
    ? (Math.abs(derivedUpside) < 5 ? (derivedUpside * 100).toFixed(1) : derivedUpside.toFixed(1))
    : null;

  // Opportunity context bar is rendered once, up top, when applicable
  const showOppContext = context?.source === "opportunity" && (
    context.channel || context.opportunity_score != null || (context.portfolio_tags?.length ?? 0) > 0
  );

  return (
    <div>
      {/* Section 1: Sticky header (only sticky element). Edit/Delete actions
          live top-right of this header when held — removes the need for a
          separate "Your Position" section whose tiles duplicate this row. */}
      <SymbolHeader
        symbol={symbol}
        name={name}
        sector={sector}
        industry={industry}
        price={price}
        dayChangePct={dayChange}
        view={null}
        conviction={null}
        upsidePct={upsideStr != null ? Number(upsideStr) : null}
        targetPrice={priceTargets.base ?? null}
        isEtf={isEtf}
        holding={holding}
        fmtC={fmtC}
        onRefresh={onRefresh}
        onClose={onClose}
      />

      {/* Path C (2026-05-18) — research-publication disclaimer.
          Sticky directly below the verdict header. Final copy pending
          counsel review.
          DRAFT, counsel review */}
      {!isEtf && (view || hasAnyTarget) && (
        <div
          role="note"
          style={{
            marginTop: 10,
            padding: "8px 12px",
            background: "rgba(234,179,8,0.06)",
            border: "1px solid rgba(234,179,8,0.22)",
            borderRadius: 8,
            display: "flex",
            alignItems: "flex-start",
            gap: 8,
            fontSize: "0.72rem",
            lineHeight: 1.45,
            color: "var(--muted)",
          }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden style={{ flexShrink: 0, marginTop: 1 }}>
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="16" x2="12" y2="12" />
            <line x1="12" y1="8" x2="12.01" y2="8" />
          </svg>
          <span>
            <strong style={{ color: "var(--text)" }}>Research output · not personalized investment advice.</strong>{" "}
            Verdict and scenario prices are model outputs derived from
            assumptions you can review and change. Outcomes depend on
            those assumptions.
          </span>
        </div>
      )}

      {/* Opportunity context bar — only when arrived from an idea */}
      {showOppContext && (
        <div style={{
          marginTop: 12, padding: "8px 12px",
          background: "rgba(26,143,212,0.05)",
          border: "1px solid rgba(26,143,212,0.12)",
          borderRadius: 8,
          display: "flex", flexWrap: "wrap", alignItems: "center",
          gap: 8, fontSize: "0.75rem", color: "var(--text)",
        }}>
          {asStr(context?.channel) && (
            <span style={{
              fontSize: "0.62rem", fontWeight: 700,
              color: "var(--accent, #1A8FD4)",
              background: "rgba(26,143,212,0.12)",
              borderRadius: 6, padding: "2px 8px",
              textTransform: "uppercase" as const, letterSpacing: "0.04em",
            }}>
              {asStr(context?.channel).replace(/_/g, " ")}
            </span>
          )}
          {asStr(context?.channel_reason) && (
            <span style={{ color: "var(--muted)" }}>{asStr(context?.channel_reason)}</span>
          )}
          {typeof context?.opportunity_score === "number" && (
            <span>Score: <strong>{context.opportunity_score}</strong></span>
          )}
          {asStrArr(context?.portfolio_tags).map((tag) => (
            <span key={tag} style={{
              fontSize: "0.65rem", color: "var(--accent, #1A8FD4)",
              background: "rgba(26,143,212,0.08)", borderRadius: 4, padding: "1px 6px",
            }}>
              {tag}
            </span>
          ))}
        </div>
      )}

      {/* Section 2: Scorecard (VerdictHero body).
          "Upside to target" previously rendered as a standalone right-
          aligned block below the scorecard, but that wasted vertical
          space. It now lives inline in SymbolHeader Row 2 next to the
          View badge and Confidence — same information, no extra row.

          Gate on scorecard dimensions actually having values (not just
          `hasResearch`): hasResearch is broader — it's true when view,
          thesis, targets, debate, or scorecard exist. If the scorecard
          object is empty or has only null dimensions, ScorecardDisplay
          returns null, and we'd otherwise render an empty strip of
          padding + divider with nothing inside. */}
      {hasResearch && ["valuation", "quality", "momentum", "consensus", "risk"].some(
        (k) => typeof scorecard?.[k] === "number"
      ) && (
        <div style={{ padding: "16px 0", borderBottom: "1px solid var(--border)" }}>
          <ScorecardDisplay scorecard={scorecard} />
        </div>
      )}

      {/* Section 3: Price chart (always, everyone) */}
      {filteredPrices.length > 1 && (
        <div style={{ padding: "16px 0", borderBottom: "1px solid var(--border)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <span style={{
              fontSize: "0.78rem", fontWeight: 700, letterSpacing: "0.06em",
              textTransform: "uppercase" as const, color: "var(--muted)",
            }}>
              Price history
            </span>
            <div style={{ display: "flex", gap: 4 }}>
              {RANGES.map((r) => (
                <button
                  key={r.key}
                  onClick={() => setRange(r.key)}
                  style={{
                    fontSize: "0.68rem",
                    fontWeight: range === r.key ? 700 : 500,
                    color: range === r.key ? "var(--accent, #1A8FD4)" : "var(--muted)",
                    background: range === r.key ? "rgba(26,143,212,0.1)" : "transparent",
                    border: "none", borderRadius: 6, padding: "3px 8px", cursor: "pointer",
                  }}
                >
                  {r.label}
                </button>
              ))}
            </div>
          </div>
          <div style={{ width: "100%", height: 200 }}>
            <ResponsiveContainer>
              <LineChart data={filteredPrices} margin={{ top: 8, right: 8, bottom: 0, left: 8 }}>
                {/* Dashed grid — portfolio chart uses rgba white 0.04 which
                    is all but invisible on the darker symbol-card surface.
                    Bumped to 0.12 so the grid is actually readable here,
                    and added both horizontal and vertical strokes. */}
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="rgba(148,163,184,0.22)"
                  horizontal={true}
                  vertical={true}
                />
                {/* X axis: ISO date strings → compact "MMM 'YY" (or "MMM D" for
                    the 1M range). minTickGap prevents label collisions; Recharts
                    picks evenly-spaced ticks on its own. axisLine/tickLine off
                    so the grid is the only visible scaffolding, matching the
                    portfolio chart. */}
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 11, fill: "#9ca3af" }}
                  tickLine={{ stroke: "rgba(148,163,184,0.32)" }}
                  axisLine={{ stroke: "rgba(148,163,184,0.32)" }}
                  minTickGap={30}
                  tickFormatter={(d: string) => {
                    // d is "YYYY-MM-DD"
                    const parts = d.split("-");
                    if (parts.length !== 3) return d;
                    const [y, m, day] = parts;
                    const months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
                    const monthIdx = Number(m) - 1;
                    const mShort = months[monthIdx] || m;
                    // Short range (1M) → "MMM D"; longer → "MMM 'YY"
                    return range === "1m" ? `${mShort} ${Number(day)}` : `${mShort} '${y.slice(2)}`;
                  }}
                />
                {/* Y axis: price in dollars. Auto-scaled domain keeps the line
                    filling the panel vertically; width 55 matches the portfolio
                    chart's Y-axis reservation. */}
                <YAxis
                  domain={["auto", "auto"]}
                  tick={{ fontSize: 11, fill: "#9ca3af" }}
                  tickLine={{ stroke: "rgba(148,163,184,0.32)" }}
                  axisLine={{ stroke: "rgba(148,163,184,0.32)" }}
                  width={55}
                  tickFormatter={(v: number) => `$${Math.round(v)}`}
                />
                <Tooltip
                  {...getTooltipStyle()}
                  formatter={(v: any) => [`$${Number(v).toFixed(2)}`, "Price"]}
                  labelFormatter={(l) => l}
                />
                <Line type="monotone" dataKey="close" stroke="var(--accent, #1A8FD4)" strokeWidth={1.5} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Section 4 (PositionBlock) removed: qty/cost/mkt_value/P&L/weight are
          already shown in SymbolHeader row 3, and Edit/Delete moved to the
          header's top-right. Tax Lots remain below (still their own section). */}

      {/* Empty-research fallback (friendly, below header) */}
      {!hasResearch && (
        <div style={{ padding: "40px 16px", textAlign: "center", color: "var(--muted)" }}>
          <div style={{ fontSize: "1.05rem", fontWeight: 600, marginBottom: 8, color: "var(--text)" }}>
            No research available yet
          </div>
          <div style={{ fontSize: "0.85rem" }}>
            Analysis for {symbol} hasn&apos;t been generated.
            {onAskDawo ? " Ask Dawo to analyze it." : ""}
          </div>
        </div>
      )}

      {/* Section 5: Thesis */}
      {thesisText && (
        <ResearchSection id="thesis" title="Investment Thesis">
          {thesisText.split("\n").map((line: string, i: number) => (
            <p key={i} style={{ fontSize: "0.88rem", lineHeight: 1.7, color: "var(--text)", margin: "0 0 10px" }}>
              <RichText text={line} />
            </p>
          ))}
          {whyNow && (
            <div style={{
              padding: "12px 16px",
              background: "rgba(26,143,212,0.06)",
              borderRadius: 8,
              border: "1px solid rgba(26,143,212,0.15)",
              marginTop: 12,
            }}>
              <div style={{
                fontSize: "0.68rem", color: "var(--accent, #1A8FD4)",
                fontWeight: 700, letterSpacing: "0.08em",
                textTransform: "uppercase" as const, marginBottom: 5,
              }}>Why Now</div>
              <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.6 }}><RichText text={whyNow} /></div>
            </div>
          )}
        </ResearchSection>
      )}

      {/* Section 6: Analyst Assessment */}
      {(hasScenarios || bullCases.length > 0 || bearCases.length > 0 || probabilityBull != null || primaryRisk) && (
        <ResearchSection id="assessment" title="Analyst Assessment">
          {probabilityBull != null && (() => {
            const pct = Math.round(probabilityBull * 100);
            return (
              <div style={{ marginBottom: 20 }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                  <span style={{ fontSize: "0.72rem", color: "var(--tone-good)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Bull {pct}%</span>
                  <span style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Bear {100 - pct}%</span>
                </div>
                <div style={{ display: "flex", height: 8, borderRadius: 4, overflow: "hidden", background: "rgba(248,113,113,0.25)" }}>
                  <div style={{ width: `${pct}%`, background: "linear-gradient(90deg, rgba(74,222,128,0.7), rgba(74,222,128,0.3))", borderRadius: "4px 0 0 4px" }} />
                </div>
              </div>
            );
          })()}

          {hasScenarios && (
            <div style={{ marginBottom: 20 }}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
                {[
                  { key: "bull", label: "Bull", color: "var(--tone-good)", scenario: scenarios.bull },
                  { key: "base", label: "Base", color: "var(--accent)", scenario: scenarios.base },
                  { key: "bear", label: "Bear", color: "var(--tone-bad)", scenario: scenarios.bear },
                ].map(({ key, label, color, scenario }) => scenario && (
                  <div key={key} style={{ background: `${color}0a`, border: `1px solid ${color}22`, borderRadius: 10, padding: "14px 12px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.66rem", color, fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 8 }}>{label}</div>
                    {/* Scale guard: drop a scenario price that's degenerate vs spot (AMD bug). */}
                    {(() => {
                      const sp = sanePrice(scenario.price != null ? Number(scenario.price) : null, price);
                      return sp != null ? (
                        <div style={{ fontSize: "1.2rem", fontWeight: 700, color, marginBottom: 4, letterSpacing: "-0.02em" }}>
                          {fmtC(sp, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
                        </div>
                      ) : null;
                    })()}
                    {scenario.weight != null && (
                      <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 8 }}>
                        Prob: <span style={{ color, fontWeight: 600 }}>{Math.round(scenario.weight * 100)}%</span>
                      </div>
                    )}
                    {asStr(scenario.trigger) && (
                      <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5, borderTop: "1px solid var(--border)", paddingTop: 8 }}>{asStr(scenario.trigger)}</div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {(bullCases.length > 0 || bearCases.length > 0) && (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 20, marginBottom: keyDisagreements.length > 0 || primaryRisk ? 20 : 0 }}>
              {bullCases.length > 0 && (
                <div>
                  <div style={{ fontSize: "0.72rem", color: "var(--tone-good)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 12 }}>Bull cases</div>
                  {bullCases.map((c: any, i: number) => {
                    const title = typeof c === "string" ? "" : asStr(c?.title);
                    const body = typeof c === "string" ? c : asStr(c?.body);
                    if (!title && !body) return null;
                    return (
                      <div key={i} style={{ marginBottom: 14, display: "flex", gap: 6, alignItems: "flex-start" }}>
                        <span style={{ color: "var(--tone-good)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25B2"}</span>
                        <div>
                          {title && <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}><RichText text={title} /></div>}
                          {body && <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}><RichText text={body} /></div>}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
              {bearCases.length > 0 && (
                <div>
                  <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 12 }}>Bear cases</div>
                  {bearCases.map((c: any, i: number) => {
                    const title = typeof c === "string" ? "" : asStr(c?.title);
                    const body = typeof c === "string" ? c : asStr(c?.body);
                    if (!title && !body) return null;
                    return (
                      <div key={i} style={{ marginBottom: 14, display: "flex", gap: 6, alignItems: "flex-start" }}>
                        <span style={{ color: "var(--tone-bad)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25BC"}</span>
                        <div>
                          {title && <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}><RichText text={title} /></div>}
                          {body && <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}><RichText text={body} /></div>}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {keyDisagreements.length > 0 && (
            <div style={{ marginBottom: primaryRisk ? 16 : 0 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, marginBottom: 8 }}>Key disagreements</div>
              {keyDisagreements.map((d, i) => (
                <div key={i} style={{ display: "flex", gap: 6, marginBottom: 6 }}>
                  <span style={{ color: "var(--tone-warn)", fontSize: "0.72rem", marginTop: 1 }}>{"\u25C6"}</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}><RichText text={d} /></span>
                </div>
              ))}
            </div>
          )}

          {primaryRisk && (
            <div style={{ padding: "10px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8 }}>
              <span style={{ fontSize: "0.68rem", color: "var(--tone-bad)", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Primary Risk </span>
              <span style={{ fontSize: "0.82rem", color: "rgba(248,113,113,0.85)", lineHeight: 1.5 }}><RichText text={primaryRisk} /></span>
            </div>
          )}
        </ResearchSection>
      )}

      {/* Section 7: Financial Signals (equity) OR ETF Overview (ETF) */}
      {isEtf ? (
        <ResearchSection id="etf_overview" title="ETF Overview">
          {etfData ? (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))", gap: 10, marginBottom: 16 }}>
                {[
                  { label: "Expense Ratio", value: etfData.expense_ratio != null ? `${(etfData.expense_ratio * 100).toFixed(2)}%` : "\u2014", sub: etfData.expense_ratio_category_avg != null ? `Cat avg: ${(etfData.expense_ratio_category_avg * 100).toFixed(2)}%` : undefined },
                  { label: "AUM", value: etfData.aum != null ? fmtMktCap(etfData.aum) : "\u2014" },
                  { label: "Holdings", value: etfData.holdings_count != null ? String(etfData.holdings_count) : "\u2014" },
                  { label: "Div Yield", value: etfData.dividend_yield != null ? `${(etfData.dividend_yield * 100).toFixed(2)}%` : "\u2014" },
                  { label: "Top 10 Weight", value: etfData.top10_weight != null ? `${etfData.top10_weight.toFixed(1)}%` : "\u2014" },
                  { label: "Sharpe", value: etfData.sharpe_ratio != null ? etfData.sharpe_ratio.toFixed(2) : "\u2014" },
                ].map(({ label, value, sub }) => (
                  <div key={label} style={{ background: "var(--bg-inset)", borderRadius: 8, padding: "12px 14px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>{label}</div>
                    <div style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>{value}</div>
                    {sub && <div style={{ fontSize: "0.62rem", color: "var(--muted)", marginTop: 2 }}>{sub}</div>}
                  </div>
                ))}
              </div>
              {etfData.etf_score != null && (
                <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 16px", background: "var(--bg-inset)", border: "1px solid var(--border)", borderRadius: 8, marginBottom: 16 }}>
                  <div style={{ fontSize: "1.8rem", fontWeight: 700, color: scoreColor(etfData.etf_score), letterSpacing: "-0.02em" }}>{Math.round(etfData.etf_score)}</div>
                  <div>
                    <div style={{ fontSize: "0.82rem", fontWeight: 600, color: etfData.etf_rating === "Strong" ? "var(--tone-good)" : etfData.etf_rating === "Good" ? "var(--accent)" : etfData.etf_rating === "Weak" ? "var(--tone-bad)" : "var(--tone-warn)" }}>{etfData.etf_rating}</div>
                    <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>ETF Score</div>
                  </div>
                </div>
              )}
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(90px, 1fr))", gap: 8 }}>
                {[
                  { label: "1M", v: etfData.return_1m },
                  { label: "3M", v: etfData.return_3m },
                  { label: "1Y", v: etfData.return_1y },
                  { label: "Volatility", v: etfData.volatility_1y },
                  { label: "Max DD", v: etfData.max_drawdown_1y },
                ].map(({ label, v }) => (
                  <div key={label} style={{ background: "var(--bg-inset)", borderRadius: 8, padding: "10px 8px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.62rem", color: "var(--muted)", marginBottom: 3 }}>{label}</div>
                    <div style={{ fontSize: "0.85rem", fontWeight: 600, color: v != null ? (v >= 0 ? "var(--tone-good)" : "var(--tone-bad)") : "var(--muted)" }}>
                      {v != null ? `${(v * 100).toFixed(1)}%` : "\u2014"}
                    </div>
                  </div>
                ))}
              </div>
              {(etfData.sector_weights_json?.length ?? 0) > 0 && (() => {
                const weights = etfData.sector_weights_json || [];
                const maxW = weights.reduce((m, x) => ((x.weight_pct ?? 0) > m ? (x.weight_pct ?? 0) : m), 0) || 1;
                return (
                  <div style={{ marginTop: 16 }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, marginBottom: 8 }}>Sector Allocation</div>
                    {weights.slice(0, 8).map((s) => (
                      <div key={s.sector} style={{ display: "flex", alignItems: "center", gap: 10, padding: "4px 0" }}>
                        <div style={{ width: 100, fontSize: "0.78rem", color: "var(--text)", flexShrink: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.sector}</div>
                        <div style={{ flex: 1, height: 8, background: "var(--border)", borderRadius: 4, overflow: "hidden" }}>
                          <div style={{ width: `${((s.weight_pct ?? 0) / maxW) * 100}%`, height: "100%", background: "var(--accent)", borderRadius: 4 }} />
                        </div>
                        <div style={{ width: 45, fontSize: "0.75rem", color: "var(--muted)", textAlign: "right" }}>{(s.weight_pct ?? 0).toFixed(1)}%</div>
                      </div>
                    ))}
                  </div>
                );
              })()}
              {(etfData.flags_json?.length ?? 0) > 0 && (
                <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 6 }}>
                  {etfData.flags_json!.map((f, i) => {
                    const c = f.level === "red" ? { bg: "rgba(239,68,68,0.08)", border: "rgba(239,68,68,0.2)", text: "#ef4444" }
                      : f.level === "yellow" ? { bg: "rgba(234,179,8,0.08)", border: "rgba(234,179,8,0.2)", text: "#eab308" }
                      : { bg: "rgba(34,197,94,0.08)", border: "rgba(34,197,94,0.2)", text: "#22c55e" };
                    return (
                      <div key={i} style={{ padding: "8px 12px", borderRadius: 8, background: c.bg, border: `1px solid ${c.border}`, fontSize: "0.82rem", color: c.text, lineHeight: 1.5 }}>
                        {f.message}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          ) : (
            <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>Loading ETF data...</div>
          )}
        </ResearchSection>
      ) : Object.keys(signals).length > 0 ? (
        <ResearchSection id="signals" title="Financial Signals">
          {/* Compact 2-column (or 3-column on wide panels) grid of signal
              chips. Previously each signal occupied a full-width row with
              a stretched label-to-value layout and thin bottom border —
              up to 6 signals = ~240px of mostly-empty middle. The grid
              packs the same 6 signals into ~96–100px by wrapping two per
              row on typical panel widths while keeping each chip legible
              (label on the left, colored dot + value on the right). */}
          <div style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
            gap: 6,
          }}>
            {Object.entries(signals).slice(0, 6).map(([key, val]) => {
              const s = signalLabel(val);
              const color = s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--tone-warn)";
              return (
                <div
                  key={key}
                  style={{
                    display: "flex", alignItems: "center", justifyContent: "space-between",
                    padding: "8px 12px",
                    background: "var(--bg-inset)",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    gap: 10,
                  }}
                >
                  <div style={{
                    fontSize: "0.78rem", color: "var(--text)", fontWeight: 500,
                    overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                  }}>
                    {getSignalDisplayLabel(key)}
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                    <span style={{ fontSize: "0.6rem", color }}>{"\u25CF"}</span>
                    <span style={{ fontSize: "0.78rem", fontWeight: 600, color }}>{s.text}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </ResearchSection>
      ) : null}

      {/* Section 8: Key Metrics */}
      {hasResearch && (
        <ResearchSection id="metrics" title="Key Metrics">
          {/* Compact responsive grid: minmax(110px, 1fr) lets the 8
              metrics pack 4–6 per row depending on panel width, and
              each tile is slimmed down (padding 6×10, label 0.58rem,
              value 0.8rem) so the whole block fits tightly without
              wasting vertical height. Matches the chip density we
              just adopted for Financial Signals above. */}
          <div style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(110px, 1fr))",
            gap: 6,
          }}>
            {[
              { label: "Fwd P/E", value: vm.pe_forward ?? vm.pe_fwd ?? vm.pe_ratio },
              { label: "EV/EBITDA", value: vm.ev_to_ebitda ?? vm.evEbitda },
              { label: "FCF Yield", value: vm.fcf_yield, pct: true },
              { label: "Mkt Cap", value: vm.market_cap, fmt: "cap" },
              { label: "Beta", value: vm.beta },
              { label: "52w High", value: vm["52w_high"] ?? vm.high_52w, fmt: "price" },
              { label: "52w Low", value: vm["52w_low"] ?? vm.low_52w, fmt: "price" },
              { label: "Div Yield", value: vm.dividend_yield ?? vm.div_yield, pct: true },
            ].map(({ label, value, pct, fmt }) => {
              let display = "\u2014";
              const num = value != null && Number.isFinite(Number(value)) ? Number(value) : null;
              if (num != null) {
                if (fmt === "cap") display = fmtMktCap(num);
                else if (fmt === "price") display = `$${num.toFixed(0)}`;
                else if (pct) display = `${(num * (num < 1 ? 100 : 1)).toFixed(1)}%`;
                else display = num.toFixed(1);
              }
              return (
                <div key={label} style={{
                  background: "var(--bg-inset)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "6px 10px",
                  textAlign: "center",
                }}>
                  <div style={{
                    fontSize: "0.58rem",
                    color: "var(--muted)",
                    fontWeight: 600,
                    letterSpacing: "0.04em",
                    textTransform: "uppercase" as const,
                    marginBottom: 1,
                  }}>{label}</div>
                  <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>{display}</div>
                </div>
              );
            })}
          </div>
        </ResearchSection>
      )}

      {/* Section 9: Tax Lots — held only, Pro, lazy */}
      {held && (
        <ResearchSection
          id="tax_lots"
          title="Tax Lots"
          proOnly
          defaultCollapsed
          onVisible={() => { lazyLoad("tax_lots"); setTaxLotsLoaded(true); }}
        >
          <TaxLotsList taxLots={taxLots} taxLotsLoaded={taxLotsLoaded} />
        </ResearchSection>
      )}

      {/* Section 9b: Equity grants (RSU/ESPP) — true-concentration capture, free */}
      {held && (
        <ResearchSection
          id="equity_grants"
          title="Equity grants (RSUs)"
          defaultCollapsed
        >
          <EquityGrantsSection symbol={symbol} />
        </ResearchSection>
      )}

      {/* Section 10: Evidence */}
      {quotes.length > 0 && (
        <ResearchSection id="evidence" title="Supporting Evidence" defaultCollapsed>
          {quotes.slice(0, 3).map((q: any, i: number) => {
            const quoteText = typeof q === "string" ? q : asStr(q?.quote);
            const whyItMatters = typeof q === "string" ? "" : asStr(q?.why_it_matters);
            if (!quoteText && !whyItMatters) return null;
            return (
              <div key={i} style={{ marginBottom: 14, padding: "12px 16px", background: "var(--bg-inset)", borderLeft: "3px solid var(--accent)", borderRadius: "0 8px 8px 0" }}>
                {quoteText && <blockquote style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.6, margin: 0, fontStyle: "italic" }}>&ldquo;{quoteText}&rdquo;</blockquote>}
                {whyItMatters && (
                  <div style={{ display: "flex", gap: 8, alignItems: "flex-start", marginTop: 8 }}>
                    <span style={{ color: "var(--accent)", fontSize: "0.68rem", fontWeight: 700 }}>INSIGHT</span>
                    <span style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>{whyItMatters}</span>
                  </div>
                )}
              </div>
            );
          })}
        </ResearchSection>
      )}

      {/* Section 11: Forensic Health (equity, Pro) OR ETF Holdings Composition */}
      {isEtf ? (
        etfData?.top_holdings_json?.length ? (
          <ResearchSection id="etf_holdings" title={`Top Holdings (${etfData.holdings_count} total)`}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 60px", gap: 0 }}>
              {etfData.top_holdings_json.slice(0, 10).map((h, i) => (
                <div key={i} style={{ display: "contents" }}>
                  <div style={{ padding: "8px 0", borderBottom: "1px solid var(--border)", fontSize: "0.84rem", color: "var(--text)" }}>
                    <span style={{ fontWeight: 600 }}>{h.symbol || `#${i + 1}`}</span>
                    {h.name && <span style={{ color: "var(--muted)", marginLeft: 8, fontSize: "0.78rem" }}>{h.name}</span>}
                  </div>
                  <div style={{ padding: "8px 0", borderBottom: "1px solid var(--border)", fontSize: "0.84rem", color: "var(--muted)", textAlign: "right", fontWeight: 500 }}>
                    {(h.weight_pct ?? 0).toFixed(1)}%
                  </div>
                </div>
              ))}
            </div>
            {(etfData.avg_quality_score != null || etfData.avg_growth_score != null) && (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(100px, 1fr))", gap: 8, marginTop: 16 }}>
                {[
                  { label: "Quality", v: etfData.avg_quality_score },
                  { label: "Growth", v: etfData.avg_growth_score },
                  { label: "Value", v: etfData.avg_value_score },
                  { label: "Momentum", v: etfData.avg_momentum_score },
                ].filter(d => d.v != null).map(({ label, v }) => (
                  <div key={label} style={{ background: "var(--bg-inset)", borderRadius: 8, padding: "10px 8px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.62rem", color: "var(--muted)", marginBottom: 3 }}>{label}</div>
                    <div style={{ fontSize: "0.92rem", fontWeight: 700, color: scoreColor((v! * 100)) }}>{(v! * 100).toFixed(0)}</div>
                  </div>
                ))}
                {etfData.pct_holdings_scored != null && (
                  <div style={{ background: "var(--bg-inset)", borderRadius: 8, padding: "10px 8px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.62rem", color: "var(--muted)", marginBottom: 3 }}>Coverage</div>
                    <div style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>{etfData.pct_holdings_scored.toFixed(0)}%</div>
                  </div>
                )}
              </div>
            )}
          </ResearchSection>
        ) : null
      ) : (
        <ResearchSection
          id="forensic"
          title="Forensic Health Check"
          proOnly
          defaultCollapsed
          onVisible={() => lazyLoad("forensic")}
        >
          <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
            {forensicData && (forensicData.beneish_m != null || forensicData.piotroski_f != null) ? (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
                {(() => {
                  const bBand = typeof forensicData.beneish_band === "string" ? forensicData.beneish_band : null;
                  const bCov = forensicData.beneish_coverage as Record<string, unknown> | undefined;
                  const bComplete = bCov && "complete" in bCov ? Boolean(bCov.complete) : true;
                  const bStatus = forensicData.beneish_m == null
                    ? "—"
                    : forensicData.beneish_flag
                    ? "Flag"
                    : bBand === "watch" || (bBand && bBand.startsWith("clipped"))
                    ? "Watch"
                    : !bComplete || (bBand && bBand.startsWith("partial"))
                    ? "Partial"
                    : "Clean";
                  const bTone = forensicData.beneish_flag
                    ? "var(--tone-bad)"
                    : bStatus === "Watch" || bStatus === "Partial"
                    ? "var(--tone-warn)"
                    : "var(--tone-good)";
                  const bBg = forensicData.beneish_flag
                    ? "var(--tone-bad-bg)"
                    : bStatus === "Watch" || bStatus === "Partial"
                    ? "var(--tone-warn-bg)"
                    : "var(--tone-good-bg)";
                  const bBorder = forensicData.beneish_flag
                    ? "var(--tone-bad-border)"
                    : bStatus === "Watch" || bStatus === "Partial"
                    ? "var(--tone-warn-border)"
                    : "var(--tone-good-border)";
                  return (
                <div style={{
                  padding: "14px 16px",
                  background: bBg,
                  border: `1px solid ${bBorder}`,
                  borderRadius: 8,
                }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>
                    Beneish M-Score <Jargon term="beneish_m" iconOnly />
                  </div>
                  <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginTop: 8 }}>
                    <div style={{ fontSize: "1.8rem", fontWeight: 700, color: bTone }}>
                      {forensicData.beneish_m?.toFixed(2) ?? "\u2014"}
                    </div>
                    <div style={{ fontSize: "0.88rem", fontWeight: 600, color: bTone }}>
                      {bStatus}
                    </div>
                  </div>
                </div>
                  );
                })()}
                {(() => {
                  const pf = forensicData.piotroski_f ?? 0;
                  const pColor = pf >= 7 ? "var(--tone-good)" : pf >= 4 ? "var(--tone-warn)" : "var(--tone-bad)";
                  return (
                    <div style={{ padding: "14px 16px", background: `${pColor}08`, border: `1px solid ${pColor}25`, borderRadius: 8 }}>
                      <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>
                        Piotroski F-Score <Jargon term="piotroski_f" iconOnly />
                      </div>
                      <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginTop: 8 }}>
                        <div style={{ fontSize: "1.8rem", fontWeight: 700, color: pColor }}>{pf}/9</div>
                        <div style={{ fontSize: "0.88rem", fontWeight: 600, color: pColor }}>{pf >= 7 ? "Strong" : pf >= 4 ? "Moderate" : "Weak"}</div>
                      </div>
                    </div>
                  );
                })()}
              </div>
            ) : (
              <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>Loading forensic data...</div>
            )}
          </UpgradeGate>
        </ResearchSection>
      )}

      {/* Section 12: Sell-Side Consensus */}
      {!isEtf && ck?.sell_side_pt != null && (
        <ResearchSection id="consensus" title="Sell-Side Consensus" proOnly>
          <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 14 }}>
              {[
                { label: "Low", v: ck.sell_side_pt_low, color: "var(--tone-bad)" },
                { label: "Consensus", v: ck.sell_side_pt, color: "var(--accent)" },
                { label: "High", v: ck.sell_side_pt_high, color: "var(--tone-good)" },
              ].map(({ label, v, color }) => (
                <div key={label} style={{ padding: "14px 16px", background: "var(--bg-inset)", border: "1px solid var(--border)", borderRadius: 8, textAlign: "center" }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>{label}</div>
                  <div style={{ fontSize: "1.1rem", fontWeight: 700, color }}>
                    {v != null ? fmtC(Number(v), undefined, { maximumFractionDigits: 0 }) : "\u2014"}
                  </div>
                </div>
              ))}
            </div>
            {ck.sell_side_count != null && (
              <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 10, textAlign: "center" }}>
                {ck.sell_side_count} analysts &middot; {ck.sell_side_buy_pct != null ? `${Math.round(ck.sell_side_buy_pct)}% Buy` : ""}
              </div>
            )}
          </UpgradeGate>
        </ResearchSection>
      )}

      {/* Section 13: Management Sentiment */}
      {!isEtf && (
        <ResearchSection
          id="sentiment"
          title="Management Sentiment"
          proOnly
          defaultCollapsed
          onVisible={() => lazyLoad("sentiment")}
        >
          <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
            {sentiment && sentiment.management_tone ? (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
                  <div style={{ padding: "14px 16px", background: "var(--bg-inset)", border: "1px solid var(--border)", borderRadius: 8 }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>Tone</div>
                    <div style={{ fontSize: "1.05rem", fontWeight: 700, color: sentiment.management_tone === "confident" ? "var(--tone-good)" : sentiment.management_tone === "defensive" ? "var(--tone-bad)" : "var(--tone-warn)", textTransform: "capitalize" }}>
                      {sentiment.management_tone}
                    </div>
                  </div>
                  <div style={{ padding: "14px 16px", background: "var(--bg-inset)", border: "1px solid var(--border)", borderRadius: 8 }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>Guidance</div>
                    <div style={{ fontSize: "1.05rem", fontWeight: 700, color: sentiment.guidance_direction === "raised" ? "var(--tone-good)" : sentiment.guidance_direction === "lowered" ? "var(--tone-bad)" : "var(--tone-warn)", textTransform: "capitalize" }}>
                      {sentiment.guidance_direction === "raised" ? "Raised \u2191" : sentiment.guidance_direction === "lowered" ? "Lowered \u2193" : "Maintained \u2192"}
                    </div>
                  </div>
                </div>
                {(sentiment.key_themes?.length ?? 0) > 0 && (
                  <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
                    {sentiment.key_themes!.map((t: string, i: number) => (
                      <span key={i} style={{ padding: "4px 12px", borderRadius: 16, background: "rgba(26,143,212,0.1)", border: "1px solid rgba(26,143,212,0.2)", color: "var(--accent, #1A8FD4)", fontSize: "0.75rem" }}>{t}</span>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>No filing sentiment data available.</div>
            )}
          </UpgradeGate>
        </ResearchSection>
      )}

      {/* Section 14: Upcoming Catalysts (lazy) */}
      <ResearchSection
        id="catalysts"
        title="Upcoming Catalysts"
        defaultCollapsed
        onVisible={() => lazyLoad("catalysts")}
      >
        {catalysts.length > 0 ? (
          catalysts.slice(0, 5).map((c: any, i: number) => {
            const label = asStr(c?.description) || asStr(c?.event_type) || "Upcoming event";
            const when = asStr(c?.expected_date);
            return (
              <div key={i} style={{ display: "flex", gap: 10, padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
                <div style={{ width: 6, height: 6, borderRadius: "50%", background: "var(--accent, #1A8FD4)", marginTop: 6, flexShrink: 0 }} />
                <div>
                  <div style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{label}</div>
                  {when && <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>{when}</div>}
                </div>
              </div>
            );
          })
        ) : (
          <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>Loading catalysts...</div>
        )}
      </ResearchSection>

      {/* Section 15: Thesis Monitoring */}
      {monitoring && (() => {
        const falsifier = asStr(monitoring.falsifier);
        const triggers = asStrArr(monitoring.watch_triggers);
        if (!falsifier && triggers.length === 0) return null;
        return (
          <ResearchSection id="monitoring" title="Thesis Monitoring" defaultCollapsed>
            {falsifier && (
              <div style={{ padding: "10px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8, marginBottom: 12 }}>
                <span style={{ fontSize: "0.68rem", color: "var(--tone-bad)", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Thesis falsifier </span>
                <span style={{ fontSize: "0.82rem", color: "rgba(248,113,113,0.85)", lineHeight: 1.5 }}>{falsifier}</span>
              </div>
            )}
            {triggers.length > 0 && (
              <div>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, marginBottom: 8 }}>Watch triggers</div>
                {triggers.map((t, i) => (
                  <div key={i} style={{ display: "flex", gap: 6, marginBottom: 5 }}>
                    <span style={{ color: "var(--tone-warn)", fontSize: "0.72rem" }}>{"\u2299"}</span>
                    <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>{t}</span>
                  </div>
                ))}
              </div>
            )}
          </ResearchSection>
        );
      })()}

      {/* Ask Dawo floating button */}
      {onAskDawo && (
        <div style={{ position: "sticky", bottom: 16, display: "flex", justifyContent: "flex-end", pointerEvents: "none", padding: "0 4px" }}>
          <button
            onClick={() => {
              const prompt = held
                ? `What should I do with my ${symbol} position?`
                : `Tell me more about ${symbol}`;
              onAskDawo(prompt);
            }}
            style={{
              pointerEvents: "auto",
              display: "flex", alignItems: "center", gap: 6,
              padding: "8px 16px", borderRadius: 20,
              background: "var(--accent, #1A8FD4)",
              color: "#fff", border: "none",
              fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
              boxShadow: "0 4px 16px rgba(0,0,0,0.4)",
            }}
          >
            {"\uD83D\uDCAC"} Ask Dawo about {symbol}
          </button>
        </div>
      )}

      {/* Starter upgrade CTA */}
      {planTier === "starter" && hasResearch && (
        <div style={{
          marginTop: 24, padding: "20px 24px",
          background: "rgba(34,197,94,0.06)",
          border: "1px solid rgba(34,197,94,0.15)",
          borderRadius: 12, textAlign: "center",
        }}>
          <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)", marginBottom: 6 }}>
            Unlock full research depth
          </div>
          <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 12 }}>
            Forensic analysis, management sentiment, insider activity, forward models, and more.
          </div>
          <a href="#upgrade" style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--tone-good)" }}>
            Unlock Pro — free in beta &rarr;
          </a>
        </div>
      )}
    </div>
  );
}
