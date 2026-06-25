"use client";

/**
 * IdeaLab — the L3 marquee: a separate PLAY mode of the symbol artifact.
 *
 * The Brief (SymbolPage) is read; the Idea Lab is play. A VERTICAL layout built
 * to the founder-approved mockup:
 *
 *   A) PINNED OUTPUT (sticky on top, full-width, COMPACT):
 *        • a thin header line — pin icon + "Live output — stays pinned while you
 *          edit below" + the Distribution/Ladder toggle (in ThreeWayCompare);
 *        • the price-probability chart (Dawo's Monte-Carlo + the You curve once
 *          edited) — You-vs-Dawo ONLY, no Street;
 *        • a one-line readout — Your view · Dawo · Δ vs Dawo · Your verdict —
 *          with two buttons: "Reset to Dawo" and "Save my model".
 *
 *   B) CONTROL STACK (full-width, below the pin) — FLAT, breathable sections:
 *        1. Frame      (read-only — MethodologyFrame, rendered HERE);
 *        2. Method weights — drag the blend
 *        3. Scenarios & catalysts (editable named-catalyst toggles)
 *        4. Assumptions · <scenario>
 *        5. Scenario odds
 *      Sections 2–5 are ValuationTab in `labMode` (the flat control stack); the
 *      Frame is rendered here above it.
 *
 *   C) BOTTOM — the driver-by-driver "why you differ" detail (YourViewCard),
 *      below the entire control stack, only once the user has edits.
 *
 * WIRING — nothing new on the reprice side. The live reprice (compareAssumptions
 * → compute_blend), the cmpDiff → YourView flow, and the anchoring to
 * `stress_summary.expected_price` ALL live inside ValuationTab. The Lab owns one
 * shared `yourView` state: ValuationTab bubbles it up via onYourViewChange;
 * ThreeWayCompare + YourViewCard consume it. Reset (the pin's button) dispatches
 * the `reset_view` bus action and Save dispatches `save_view` — both consumed by
 * ValuationTab's existing handlers, so the persist/reset logic stays in ONE
 * place. The "You" view is always a labelled DELTA on Dawo's published headline,
 * never a re-derived headline.
 *
 * Flag-gated by the caller (SymbolPage only mounts this under useRedesign()).
 * Tokens only; charts via getChartColors() inside ThreeWayCompare.
 */

import React, { useState } from "react";
import { ValuationTab } from "../tabs/ValuationTab";
import { ThreeWayCompare } from "../compare/ThreeWayCompare";
import { YourViewCard, type YourViewSummary } from "../hero/YourViewCard";
import { MethodologyFrame } from "../scenarios/MethodologyFrame";
import { verdictFromUpside } from "../hero/verdictFromUpside";
import { approachDescription } from "../scenarios/approachHelpers";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { useIsMobile } from "@/lib/useIsMobile";
import type { LazySection } from "../useSymbolData";

export type IdeaLabProps = {
  symbol: string;
  /** /analyst/research response (loose) — same object SymbolPage passes the brief. */
  data: any;
  lazyLoad?: (section: LazySection) => void;
  onAskDawo?: (prompt: string) => void;
  /** M5 — forward the Lab's "Your View" up to the Brief so a model edited/saved
   *  here lights the Brief hero's ThreeWayCompare "You" curve on Lab close. */
  onYourViewChange?: (v: YourViewSummary | null) => void;
};

/** Map the price-vs-fair-value verdict to the mockup's Positive/Neutral/Negative
 *  wording. UNDERVALUED → Positive, OVERVALUED → Negative, else Neutral. */
function verdictWord(label: "UNDERVALUED" | "FAIR VALUE" | "OVERVALUED"): {
  word: string;
  color: string;
} {
  if (label === "UNDERVALUED") return { word: "Positive", color: "var(--tone-good)" };
  if (label === "OVERVALUED") return { word: "Negative", color: "var(--tone-bad)" };
  return { word: "Neutral", color: "var(--text-2)" };
}

export function IdeaLab({ symbol, data, lazyLoad, onAskDawo, onYourViewChange }: IdeaLabProps) {
  const isMobile = useIsMobile();
  const { dispatch } = usePanelCommand();

  // The single shared "Your View" state — ValuationTab's editors bubble it up,
  // the pin (ThreeWayCompare + readout) + the bottom twin consume it. This is
  // the whole live-reprice bridge: no extra round-trips beyond ValuationTab's.
  const [yourView, setYourView] = useState<YourViewSummary | null>(null);

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const scenarioDetail = data?.scenario_detail || null;
  const modelingFrame = scenarioDetail?.modeling_frame ?? null;

  // ─── Pin live-output inputs (mirror SymbolHero's derivation; the hero is the
  //     canonical source. Anchor: stress_summary.expected_price, never
  //     re-derived). ──────────────────────────────────────────────────────────
  const price: number | null =
    data?.price_snapshot?.price ??
    research?.price_snapshot?.price ??
    data?.price_snapshot?.close ??
    research?.price_snapshot?.close ??
    null;

  const priceDistribution =
    data?.price_distribution ?? research?.price_distribution ?? null;

  const scenariosRaw = data?.scenarios || ck?.scenarios || {};
  const tr: any = data?.target_range || research?.target_range || null;
  const expectedPrice: number | null = tr?.expected ?? ck?.expected_price ?? null;

  const targetBase: number | null =
    scenariosRaw?.base?.price ?? tr?.target_base ?? ck?.target_base ?? null;
  const targetHigh: number | null =
    scenariosRaw?.bull?.price ?? tr?.target_high ?? ck?.target_high ?? null;
  // Bear floor mirrors the hero (discard degenerate ~$0 stress mins).
  const rawBear: number | null =
    scenariosRaw?.bear?.price ?? ck?.stress_summary?.min_price ?? tr?.target_low ?? ck?.target_low ?? null;
  const bearPrice: number | null =
    rawBear != null && typeof price === "number" && price > 0 && rawBear < price * 0.1
      ? null
      : rawBear;

  const approachText = approachDescription(
    ck?.canonical_targets?.source || ck?.triad_source || null,
    !!expectedPrice,
  );

  // The Lab only has something to play with when the symbol carries a modeling
  // frame (the editors seed off `valuation_method_weights`). Legacy/ETF/IPO
  // rows lack it → render a graceful empty state.
  if (!modelingFrame) {
    return (
      <div
        className="rd-motion"
        style={{
          margin: "16px 0",
          padding: "20px 22px",
          background: "var(--card)",
          border: "1px solid var(--border)",
          borderRadius: 12,
          color: "var(--text-2)",
          fontSize: "0.85rem",
          lineHeight: 1.55,
        }}
      >
        <div className="rd-display" style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", marginBottom: 6 }}>
          No model to play with yet
        </div>
        Dawo hasn&rsquo;t built a full valuation model for {symbol} (this happens on legacy, ETF or
        newly-listed names). Switch back to the Brief to read what we do have.
      </div>
    );
  }

  const hasEdits = Boolean(yourView?.hasEdits && yourView?.expected != null);

  // Your-view vs Dawo delta + verdict for the compact pinned readout.
  const youDelta =
    hasEdits &&
    yourView!.expected != null &&
    yourView!.dawoExpected != null &&
    yourView!.dawoExpected !== 0
      ? ((yourView!.expected! - yourView!.dawoExpected!) / Math.abs(yourView!.dawoExpected!)) * 100
      : null;
  const yourVerdict = hasEdits
    ? verdictWord(verdictFromUpside(yourView!.expected, price).label)
    : null;
  const saveState = yourView?.saveState ?? "idle";

  // ─── A) PINNED OUTPUT ─────────────────────────────────────────────────────
  // A thin header line (pin + "Live output…" — the Distribution/Ladder toggle
  // lives inside ThreeWayCompare's own header on the right), the You-vs-Dawo
  // price-probability chart (no Street), and a one-line readout + Reset/Save.
  const pinnedOutput = (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {/* Thin header line */}
      <div style={{ display: "flex", alignItems: "center", gap: 7, color: "var(--muted)", fontSize: "0.72rem" }}>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <line x1="12" y1="17" x2="12" y2="22" />
          <path d="M5 17h14v-1.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V6h1a2 2 0 0 0 0-4H8a2 2 0 0 0 0 4h1v4.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24Z" />
        </svg>
        <span>Live output — stays pinned while you edit below</span>
      </div>

      {/* The Idea Lab is a PURE playground — your view vs Dawo only. No Street
          (that lives in the Brief & Street areas). So Street props are null:
          the chart, legend, ladder + caption all drop the Street band. The
          Distribution/Ladder toggle renders in ThreeWayCompare's own header. */}
      <ThreeWayCompare
        compact
        symbol={symbol}
        currentPrice={price}
        distribution={priceDistribution}
        targetLow={bearPrice}
        targetBase={targetBase}
        targetHigh={targetHigh}
        expectedPrice={expectedPrice}
        streetMean={null}
        streetLow={null}
        streetHigh={null}
        streetDispersion={null}
        variantPerception={null}
        yourView={yourView}
      />

      {/* One-line readout + Reset / Save. Before any edit, the readout is muted
          ("edit below…") but the buttons still anchor the pin. */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
          fontSize: "0.78rem",
          color: "var(--text-2)",
          paddingTop: 2,
        }}
      >
        {hasEdits && yourView!.expected != null ? (
          <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap", minWidth: 0 }}>
            <span>
              Your view{" "}
              <b className="rd-num" style={{ color: "var(--accent)", fontSize: "0.95rem" }}>
                ${Math.round(yourView!.expected!)}
              </b>
            </span>
            {yourView!.dawoExpected != null && (
              <span>
                · Dawo <b className="rd-num">${Math.round(yourView!.dawoExpected!)}</b>
              </span>
            )}
            {youDelta != null && (
              <span>
                ·{" "}
                <span
                  className="rd-num"
                  style={{
                    fontWeight: 600,
                    color:
                      youDelta > 0.5 ? "var(--tone-good)" : youDelta < -0.5 ? "var(--tone-bad)" : "var(--muted)",
                  }}
                >
                  {youDelta >= 0 ? "+" : ""}
                  {youDelta.toFixed(1)}%
                </span>{" "}
                vs Dawo
              </span>
            )}
            {yourVerdict && (
              <span>
                · Your verdict{" "}
                <b style={{ color: yourVerdict.color }}>{yourVerdict.word}</b>
              </span>
            )}
          </div>
        ) : (
          <span style={{ color: "var(--muted)" }}>
            Edit any layer below — your repriced view appears here against Dawo&rsquo;s.
          </span>
        )}

        {/* Reset / Save — anchored to the pin (the mockup). Reset clears the
            session edits (reset_view bus); Save persists (save_view bus). Both
            consumed by ValuationTab's existing handlers. */}
        <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 8 }}>
          <button
            type="button"
            onClick={() => dispatch({ action: "reset_view", symbol })}
            disabled={!hasEdits}
            title="Discard your edits and return to Dawo's call"
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: hasEdits ? "var(--muted)" : "var(--border-strong, var(--muted))",
              background: "transparent",
              border: "1px solid var(--border)",
              borderRadius: 7,
              padding: "5px 11px",
              cursor: hasEdits ? "pointer" : "default",
              opacity: hasEdits ? 1 : 0.5,
              fontFamily: "inherit",
            }}
          >
            Reset to Dawo
          </button>
          <button
            type="button"
            onClick={() => dispatch({ action: "save_view", symbol })}
            disabled={!hasEdits || saveState === "saving"}
            title="Save your reworked model to your account"
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: saveState === "saved" ? "var(--tone-good)" : "#fff",
              background: saveState === "saved" ? "var(--tone-good-bg, var(--accent))" : "var(--accent)",
              border: `1px solid ${saveState === "saved" ? "var(--tone-good-border, var(--accent))" : "var(--accent)"}`,
              borderRadius: 7,
              padding: "5px 12px",
              cursor: !hasEdits || saveState === "saving" ? "default" : "pointer",
              opacity: !hasEdits ? 0.5 : saveState === "saving" ? 0.7 : 1,
              fontFamily: "inherit",
            }}
          >
            {saveState === "saving" ? "Saving…" : saveState === "saved" ? "✓ Saved" : "Save my model"}
          </button>
        </div>
      </div>
      {saveState === "error" && (
        <div style={{ fontSize: "0.7rem", color: "var(--tone-bad)" }}>Couldn&rsquo;t save — try again.</div>
      )}
    </div>
  );

  // A thin "edit below → reprices live" hint between the pin and the controls.
  const editHint = (
    <div
      style={{
        fontSize: "0.74rem",
        color: "var(--muted)",
        display: "flex",
        alignItems: "center",
        gap: 6,
      }}
    >
      <span aria-hidden>↓</span>
      <span>Edit any layer — the panel above reprices live.</span>
    </div>
  );

  // ─── B) CONTROL STACK ─────────────────────────────────────────────────────
  // Frame (read) rendered here, then the flat editable sections (Method weights
  // → Scenarios & catalysts → Assumptions → Scenario odds) from ValuationTab's
  // labMode. The methodology narratives still live in the Brief's Why section —
  // the editable "Scenarios & catalysts" replaces the read-only walkthrough here.
  const controlStack = (
    <div style={{ display: "flex", flexDirection: "column", gap: 28, minWidth: 0 }}>
      {/* 1 · Frame — read-only context (light overrides + Ask-Dawo re-frame = future). */}
      <section style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <span
            className="rd-display rd-sechead"
            style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
          >
            Frame
          </span>
          <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
            🔒 Dawo&rsquo;s framing · re-frame via chat
          </span>
        </div>
        <MethodologyFrame frame={modelingFrame} approachDescription={approachText} />
      </section>

      {/* 2–5 · the editable funnel — method weights · catalysts · assumptions ·
          odds. ValuationTab in labMode renders these as flat labelled sections
          and reuses its OWN reprice/Compare/save handlers (Reset/Save dispatch
          up to it via the bus from the pin). */}
      <ValuationTab
        data={data}
        lazyLoad={lazyLoad}
        symbol={symbol}
        onAskDawo={onAskDawo}
        autoExpand
        labMode
        onYourViewChange={(v) => {
          setYourView(v);
          onYourViewChange?.(v);
        }}
      />
    </div>
  );

  // ─── C) BOTTOM — the deep "why you differ" detail ─────────────────────────
  const belowDetail = hasEdits ? (
    <YourViewCard symbol={symbol} yourView={yourView!} currentPrice={price} />
  ) : null;

  return (
    <div className="rd-motion" style={{ padding: "4px 0 32px" }}>
      {/* Vertical layout: the live output is PINNED on top (full-width — the
          price-probability chart gets room), the control stack runs full-width
          below it, and the detailed "what changed" sits at the bottom. On
          desktop the output sticks as you scroll/edit; on mobile it just leads
          (same shape, no stickiness). */}
      {isMobile ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
          {pinnedOutput}
          {editHint}
          {controlStack}
          {belowDetail}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
          <div
            style={{
              position: "sticky",
              top: 56,
              zIndex: 2,
              background: "var(--bg)",
              paddingBottom: 12,
              borderBottom: "1px solid var(--border-soft, var(--border))",
            }}
          >
            {pinnedOutput}
          </div>
          {editHint}
          {controlStack}
          {belowDetail}
        </div>
      )}
    </div>
  );
}
