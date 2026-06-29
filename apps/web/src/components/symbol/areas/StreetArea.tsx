"use client";

/**
 * StreetArea — the per-symbol "Street" area (redesign / area-nav IA, M3).
 *
 * The consolidated Wall-Street consensus. Everything the sell-side says about
 * the name, brought together (it used to be scattered across the hero card, the
 * 3-way compare, and ConsensusTrendPanel/DispersionCard buried in the Brief's
 * Valuation section). Composition, top → bottom:
 *
 *   1. Headline consensus  — `hero/StreetConsensusCard` (rating + analyst count
 *      + avg target + 90d trend). Fed the SAME authoritative `ck.sell_side_pt`
 *      (+ low/high/dispersion) the hero feeds it, so every Street number agrees
 *      with the rest of the page. Its own `consensusMean` authoritative cascade
 *      + `targetIsDegenerate`/`hasValidTarget` guards (the $139 fix) handle the
 *      degenerate-FMP case — preserved untouched.
 *   2. Street signals      — verdict-first compact rows for the first batch of
 *      the unsurfaced street signals already on `ck.consensus.*` / `ck.*`
 *      (revision momentum, estimate drift, rating momentum, beat streak,
 *      revision breadth, guidance-vs-consensus gap, management track record).
 *      Each row self-hides when its value is null.
 *   3. Full history        — `valuation/ConsensusTrendPanel` (ratings grid,
 *      estimate trends, beat/miss earnings chart, price-target table). It
 *      self-fetches `/engines/consensus-trend/{symbol}` and shares the hero's
 *      5-min backend cache; carries its own degenerate-target guard.
 *   4. Dispersion          — `valuation/ConsensusDispersionCard`.
 *   5. Deep divergence     — `compare/ThreeWayCompare` in its TARGET-LADDER
 *      (deep) view: Dawo's bear→bull span vs the Street's analyst-target band,
 *      the numeric Dawo-vs-Street divergence callout + `variant_perception`.
 *      The COMPACT Dawo-vs-Street stays in the Brief; the DEEP detail lives here.
 *
 * Every street number reconciles to `ck.sell_side_*` (the authoritative
 * analyst capture). Flag-gated by the caller — SymbolPage only mounts this under
 * useRedesign() inside the area nav. Tokens only.
 */

import React, { useEffect, useMemo, useState } from "react";
import {
  getConsensusTrend,
  type ConsensusTrendResponse,
} from "@/lib/client";
import { streetRatingLabel } from "@/lib/signals";
import { sanePrice } from "@/lib/format";
import { StreetConsensusCard } from "../hero/StreetConsensusCard";
import { ConsensusTrendPanel } from "../valuation/ConsensusTrendPanel";
import { ConsensusDispersionCard } from "../valuation/ConsensusDispersionCard";
import { ThreeWayCompare } from "../compare/ThreeWayCompare";
import { TabSectionDivider } from "../tabs/TabSectionDivider";

export type StreetAreaProps = {
  symbol: string;
  /** /analyst/research response (loose) — same object SymbolPage feeds the
   *  hero/brief. We read `ck` (the checklist) for the authoritative
   *  `sell_side_*` consensus + the unsurfaced street signals on `ck.consensus`. */
  data: any;
};

// ── Verdict-first street-signal row ──────────────────────────────────────────
// A compact "claim + supporting figure" row, matching the redesign's
// verdict-first / token-only visual language (neutral by default, tone only for
// genuine direction). Self-hides via the caller (the row is only mounted when
// its value resolves), so the section is honest about thin coverage.
function SignalRow({
  label,
  verdict,
  figure,
  tone = "neutral",
  tooltip,
}: {
  label: string;
  verdict: string;
  figure?: React.ReactNode;
  tone?: "good" | "bad" | "neutral";
  tooltip?: string;
}) {
  const toneColor =
    tone === "good" ? "var(--tone-good)" : tone === "bad" ? "var(--tone-bad)" : "var(--text)";
  return (
    <div
      title={tooltip}
      style={{
        display: "flex",
        alignItems: "baseline",
        justifyContent: "space-between",
        gap: 12,
        padding: "9px 0",
        borderTop: "1px solid var(--border-soft, var(--border))",
      }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
        <span
          style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: "var(--muted)",
          }}
        >
          {label}
        </span>
        <span style={{ fontSize: "0.86rem", color: toneColor, lineHeight: 1.4 }}>{verdict}</span>
      </div>
      {figure != null && (
        <span
          className="rd-num"
          style={{
            flexShrink: 0,
            fontSize: "0.9rem",
            fontWeight: 700,
            color: "var(--text)",
            fontVariantNumeric: "tabular-nums",
            textAlign: "right",
          }}
        >
          {figure}
        </span>
      )}
    </div>
  );
}

export function StreetArea({ symbol, data }: StreetAreaProps) {
  const research = data?.research || {};
  // `ck` resolution mirrors SymbolHero/SymbolPage — the authoritative checklist.
  const ck = research?.checklist_json || data?.checklist_json || {};
  const consensus = ck?.consensus || {};

  // Authoritative sell-side consensus — the SAME fields the hero reads, so the
  // headline Street target here equals the hero's (no $139 / no degenerate
  // mean==high==low render; StreetConsensusCard's own guards finish the job).
  const sellSidePt: number | null = ck?.sell_side_pt ?? null;
  const sellSidePtHigh: number | null = ck?.sell_side_pt_high ?? null;
  const sellSidePtLow: number | null = ck?.sell_side_pt_low ?? null;
  const sellSideDispersion: number | null = ck?.sell_side_dispersion ?? null;

  // Live price cascade (mirrors SymbolHero) — drives the consensus card's
  // upside + the ThreeWayCompare reference line.
  const price: number | null =
    data?.price_snapshot?.price ??
    research?.price_snapshot?.price ??
    data?.price_snapshot?.close ??
    research?.price_snapshot?.close ??
    null;

  // Dawo target cascade for the deep ThreeWayCompare ladder (mirrors the hero's
  // resolution; anchored to the published targets, never re-derived).
  const scenariosRaw = data?.scenarios || ck?.scenarios || {};
  const tr: any = data?.target_range || research?.target_range || null;
  const expectedPrice: number | null = tr?.expected ?? ck?.expected_price ?? null;
  const targetBase: number | null =
    scenariosRaw?.base?.price ?? tr?.target_base ?? ck?.target_base ?? null;
  const targetHigh: number | null =
    scenariosRaw?.bull?.price ?? tr?.target_high ?? ck?.target_high ?? null;
  // Floor/ceiling guard — drop a scale-broken stress_summary.min_price vs spot
  // (shared `sanePrice`, mirrors the hero).
  const bearPrice: number | null = sanePrice(
    scenariosRaw?.bear?.price ?? ck?.stress_summary?.min_price ?? tr?.target_low ?? ck?.target_low ?? null,
    price,
  );
  const priceDistribution =
    data?.price_distribution ?? research?.price_distribution ?? null;
  const variantPerception: string | null = ck?.variant_perception ?? null;
  const staleVerdict: boolean = Boolean(research?._stale_verdict);

  // Self-fetch the consensus trend for the headline card's history +
  // sparklines + 90d rating trend. Shares the hero's 5-min backend cache (same
  // `/engines/consensus-trend/{symbol}` endpoint), so this is a warm hit. The
  // ConsensusTrendPanel below self-fetches the same endpoint (also cached).
  const [consensusTrend, setConsensusTrend] = useState<ConsensusTrendResponse | null>(null);
  const [trendStatus, setTrendStatus] = useState<"loading" | "ready" | "error">("loading");
  useEffect(() => {
    let cancelled = false;
    setTrendStatus("loading");
    setConsensusTrend(null);
    const run = async () => {
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const res = await getConsensusTrend(symbol);
          if (cancelled) return;
          if (res?.ok) {
            setConsensusTrend(res);
            setTrendStatus("ready");
            return;
          }
        } catch {
          /* fall through to retry */
        }
        if (attempt === 0) await new Promise((r) => setTimeout(r, 800));
      }
      if (!cancelled) setTrendStatus("error");
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  // 90-day rating-trend chip (mirrors SymbolHero's derivation) for the card.
  const ratingTrend90d = useMemo(() => {
    const hist = consensusTrend?.rating_history || [];
    if (hist.length < 3) return null;
    const past = hist[0];
    const current = hist[2];
    if (past.partial) return null;
    const totalOf = (s: typeof past) =>
      (s.strong_buy || 0) + (s.buy || 0) + (s.hold || 0) + (s.sell || 0) + (s.strong_sell || 0);
    const pastTotal = totalOf(past);
    const curTotal = totalOf(current);
    if (pastTotal < 5 || curTotal < 5) return null;
    const buyShare = (s: typeof past) => ((s.strong_buy || 0) + (s.buy || 0)) / totalOf(s);
    const deltaPp = (buyShare(current) - buyShare(past)) * 100;
    if (Math.abs(deltaPp) < 0.5) return null;
    const labelBefore = streetRatingLabel(past.consensus_rating).toUpperCase();
    const labelAfter = streetRatingLabel(current.consensus_rating).toUpperCase();
    const changed = labelBefore !== labelAfter && labelBefore !== "—" && labelAfter !== "—";
    return {
      delta_pp: deltaPp,
      label_before: changed ? labelBefore : null,
      label_after: changed ? labelAfter : null,
    };
  }, [consensusTrend]);

  // ── The first batch of the unsurfaced street signals (all on ck.consensus.* /
  //    ck.*). Each `build` returns null when the signal is absent (the depth
  //    signals are env-gated server-side, so they're frequently null) — the row
  //    is only rendered for non-null values, keeping the section honest. ──────
  const signalRows: React.ReactNode[] = [];

  // 1. Revision momentum (90d) — sum of estimate revision %s. + = raising.
  const revMom = consensus?.revision_momentum_90d;
  if (typeof revMom === "number" && Number.isFinite(revMom) && Math.abs(revMom) > 0.001) {
    const raising = revMom > 0;
    signalRows.push(
      <SignalRow
        key="rev_mom"
        label="Estimate revisions · 90d"
        verdict={raising ? "Analysts are raising estimates" : "Analysts are cutting estimates"}
        tone={raising ? "good" : "bad"}
        figure={`${raising ? "+" : ""}${revMom.toFixed(1)}%`}
        tooltip="Net sum of analyst EPS-estimate revision percentages over the trailing 90 days. Positive = estimates being raised."
      />,
    );
  }

  // 2. Estimate drift (90d) — annualized OLS slope of EPS estimates.
  const drift = consensus?.estimate_drift_90d;
  if (typeof drift === "number" && Number.isFinite(drift) && Math.abs(drift) > 0.0001) {
    const up = drift > 0;
    signalRows.push(
      <SignalRow
        key="drift"
        label="Estimate drift · 90d"
        verdict={up ? "EPS estimates trending up" : "EPS estimates trending down"}
        tone={up ? "good" : "bad"}
        figure={`${up ? "+" : ""}$${drift.toFixed(2)}/yr`}
        tooltip="Annualized slope of consensus EPS estimates over the last 90 days (linear fit). Positive = a sustained upward trend in the estimate line."
      />,
    );
  }

  // 3. Rating momentum (90d) — net buy-minus-sell rating changes.
  const ratingMom = consensus?.rating_momentum_90d;
  if (typeof ratingMom === "number" && Number.isFinite(ratingMom) && ratingMom !== 0) {
    const up = ratingMom > 0;
    signalRows.push(
      <SignalRow
        key="rating_mom"
        label="Rating momentum · 90d"
        verdict={up ? "Net upgrades over the quarter" : "Net downgrades over the quarter"}
        tone={up ? "good" : "bad"}
        figure={`${up ? "+" : ""}${ratingMom}`}
        tooltip="Net change in (buy − sell) analyst ratings over the trailing 90 days. Positive = more upgrades than downgrades."
      />,
    );
  }

  // 4. Beat streak — consecutive beats (+) or misses (−), plus the 8q beat rate.
  const beatStreak = consensus?.beat_streak;
  if (typeof beatStreak === "number" && Number.isFinite(beatStreak) && beatStreak !== 0) {
    const beating = beatStreak > 0;
    const n = Math.abs(beatStreak);
    const beatRate = consensus?.beat_rate_8q;
    const ratePart =
      typeof beatRate === "number" && Number.isFinite(beatRate)
        ? ` · ${Math.round(beatRate * 100)}% beat rate (8q)`
        : "";
    signalRows.push(
      <SignalRow
        key="beat_streak"
        label="Earnings track record"
        verdict={
          (beating
            ? `${n} straight quarter${n === 1 ? "" : "s"} meeting or beating`
            : `${n} straight quarter${n === 1 ? "" : "s"} missing`) + ratePart
        }
        tone={beating ? "good" : "bad"}
        figure={`${beating ? "+" : "−"}${n}`}
        tooltip="Consecutive quarters of beating/meeting (positive) or missing (negative) consensus EPS, plus the beat rate over the last 8 reported quarters."
      />,
    );
  }

  // 5. Revision breadth (90d) — fraction of revisions in the dominant direction.
  const breadth = consensus?.revision_breadth_90d;
  if (typeof breadth === "number" && Number.isFinite(breadth)) {
    const pct = Math.round(breadth * 100);
    const agree = breadth >= 0.7;
    signalRows.push(
      <SignalRow
        key="breadth"
        label="Revision agreement · 90d"
        verdict={
          agree
            ? "Revisions point the same way — broad agreement"
            : "Revisions are split across analysts"
        }
        tone="neutral"
        figure={`${pct}%`}
        tooltip="Share of recent estimate revisions in the dominant direction (50% = evenly split, 100% = unanimous). Higher = more agreement among analysts."
      />,
    );
  }

  // 6. Guidance vs consensus gap — directional divergence score (−1..1).
  const gap = consensus?.guidance_vs_consensus_gap;
  if (typeof gap === "number" && Number.isFinite(gap) && Math.abs(gap) > 0.001) {
    const bullish = gap > 0;
    signalRows.push(
      <SignalRow
        key="guidance_gap"
        label="Guidance vs the Street"
        verdict={
          bullish
            ? "Guidance is ahead of where consensus sits"
            : "Guidance is behind where consensus sits"
        }
        tone={bullish ? "good" : "bad"}
        figure={`${bullish ? "+" : ""}${gap.toFixed(2)}`}
        tooltip="Divergence between management's guidance direction and analyst revision momentum (−1 to +1). Positive = consensus may be lagging an upward guide (bullish divergence)."
      />,
    );
  }

  // 7. Management track record — guidance credibility band + reliability score.
  const trackRecord = ck?.guidance_track_record || null;
  const band: string | null = trackRecord?.guidance_credibility_band ?? null;
  if (band && band !== "INSUFFICIENT") {
    const reliability = trackRecord?.reliability_score;
    const tone =
      band === "HIGH" ? "good" : band === "LOW" ? "bad" : "neutral";
    signalRows.push(
      <SignalRow
        key="track_record"
        label="Management credibility"
        verdict={
          band === "HIGH"
            ? "Management reliably hits its guidance"
            : band === "LOW"
              ? "Management has a spotty guidance record"
              : "Management's guidance record is mixed"
        }
        tone={tone as "good" | "bad" | "neutral"}
        figure={
          typeof reliability === "number" && Number.isFinite(reliability)
            ? `${Math.round(reliability)}`
            : band
        }
        tooltip="How reliably management has hit its own guidance over recent quarters (HIGH / MEDIUM / LOW), with a 0–100 reliability score when available."
      />,
    );
  }

  return (
    <div style={{ paddingTop: 8, display: "flex", flexDirection: "column", gap: 22 }}>
      {/* 1. Headline consensus — fed the authoritative ck.sell_side_* props. */}
      <StreetConsensusCard
        symbol={symbol}
        history={consensusTrend?.rating_history_full || []}
        currentPrice={price}
        consensusMean={sellSidePt}
        consensusLow={sellSidePtLow}
        consensusHigh={sellSidePtHigh}
        ratingTrend90d={ratingTrend90d}
        status={trendStatus}
      />

      {/* 2. Street signals — verdict-first compact rows (each self-hides). */}
      {signalRows.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
          <TabSectionDivider label="What the Street is doing" />
          <div style={{ display: "flex", flexDirection: "column" }}>{signalRows}</div>
        </div>
      )}

      {/* 3. Full history — ratings grid, estimate trends, beat/miss, PT table.
          Self-fetches the same cached endpoint; carries its own degenerate
          price-target guard. */}
      {symbol && <ConsensusTrendPanel symbol={symbol} />}

      {/* 4. Dispersion — analyst agreement on the earnings outlook. */}
      <ConsensusDispersionCard
        dispersion={data?.consensus_dispersion}
        symbol={symbol}
        gated={data?.gated}
      />

      {/* 5. Deep Dawo-vs-Street divergence — the target-ladder (deep) view of
          ThreeWayCompare: Dawo's bear→bull span vs the analyst-target band, the
          numeric divergence callout + variant perception. The compact
          Dawo-vs-Street comparison stays in the Brief; this is the deep detail.
          Only when something comparable exists and the verdict isn't stale. */}
      {(priceDistribution || sellSidePt != null) && !staleVerdict && (
        <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
          <TabSectionDivider label="Dawo vs the Street" />
          <ThreeWayCompare
            symbol={symbol}
            currentPrice={price}
            distribution={priceDistribution}
            targetLow={bearPrice}
            targetBase={targetBase}
            targetHigh={targetHigh}
            expectedPrice={expectedPrice}
            streetMean={sellSidePt}
            streetLow={sellSidePtLow}
            streetHigh={sellSidePtHigh}
            streetDispersion={sellSideDispersion}
            variantPerception={variantPerception}
            defaultView="ladder"
          />
        </div>
      )}
    </div>
  );
}
