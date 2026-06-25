"use client";

/**
 * IdeaLab — the L3 marquee: a separate PLAY mode of the symbol artifact.
 *
 * The Brief (SymbolPage) is read; the Idea Lab is play. A VERTICAL layout built
 * to the founder-approved mockup:
 *
 *   A) PINNED OUTPUT (sticky on top, full-width, COMPACT):
 *        • a thin header line — pin icon + "Live output — stays pinned while you
 *          edit below" + a Distribution/Ladder toggle (lifted into the pin);
 *        • two side-by-side cards — Dawo's view | Your view — reusing the Brief's
 *          DawoCallCard template (the Your card only appears once edited);
 *        • a small price-probability chart (Dawo's Monte-Carlo, ~120px) —
 *          single-focus, the You-overlay is a later phase;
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
 * WIRING — the ONE unified reprice lives inside ValuationTab: every edit layer
 * (method weights · scenario odds · per-scenario assumptions · catalyst odds) is
 * captured onto editsRef and reprices via a single blendValuation(reassume) that
 * composes all four; the cmpDiff → YourView flow and the anchoring to
 * `stress_summary.expected_price` are unchanged. The Lab owns one shared
 * `yourView` state: ValuationTab bubbles it up via onYourViewChange; the pin's
 * twin cards + readout + YourViewCard consume it. Reset (the pin's button)
 * dispatches the `reset_view` bus action and Save dispatches `save_view` — both
 * consumed by ValuationTab's existing handlers, so the persist/reset logic stays
 * in ONE place. The "You" view is always a labelled DELTA on Dawo's published
 * headline, never a re-derived headline.
 *
 * Flag-gated by the caller (SymbolPage only mounts this under useRedesign()).
 * Tokens only; the pin chart is a compact ScenarioDistribution.
 */

import React, { useState } from "react";
import { ValuationTab } from "../tabs/ValuationTab";
import { DawoCallCard } from "../hero/DawoCallCard";
import { ScenarioDistribution } from "../valuation/ScenarioDistribution";
import { ScenarioBars } from "../valuation/ScenarioBars";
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
  // the pin (twin cards + readout) + the bottom twin consume it. This is the
  // whole live-reprice bridge: one unified blendValuation inside ValuationTab.
  const [yourView, setYourView] = useState<YourViewSummary | null>(null);
  // Pin chart mode — the price-probability Distribution (default) or the
  // bull/base/bear target Ladder. Lifted here so the toggle lives in the pin
  // header (the old ThreeWayCompare owned it).
  const [pinMode, setPinMode] = useState<"distribution" | "ladder">("distribution");

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const scenarioDetail = data?.scenario_detail || null;
  const modelingFrame = scenarioDetail?.modeling_frame ?? null;

  // ─── Pin live-output inputs (mirror SymbolHero's derivation; the hero is the
  //     canonical source. The published Dawo headline is target_range.expected
  //     (the prob-weighted blend), NOT stress_summary.expected_price). ─────────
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

  // ─── Dawo-card inputs (mirror SymbolHero's derivation EXACTLY; the hero is the
  //     canonical source of truth for what the user sees as "Dawo's fair value").
  //     The published headline is `target_range.expected` (the probability-
  //     weighted blend of the bear/base/bull rail) when present, else the DCF
  //     base case — NEVER `ck.stress_summary.expected_price`, which is the
  //     intermediate run_scenario_stress figure (it diverges from the published
  //     blend — e.g. NVDA $340 vs published $315, AAPL a sub-bear $130). Using
  //     the same resolution here makes the Lab's Dawo card byte-match the Brief's,
  //     and ValuationTab anchors the reprice/readout to the SAME number so
  //     "Your vs Dawo" stays internally consistent. ───────────────────────────
  const view: string = research?.view ?? ck?.view ?? "NEUTRAL";
  const conviction: number | null = research?.conviction ?? ck?.conviction ?? null;
  const headlineTarget: number | null = expectedPrice ?? targetBase;
  const headlineIsProbWeighted: boolean = expectedPrice != null;
  const dawoUpsidePct: number | null =
    typeof price === "number" && price > 0 && typeof headlineTarget === "number"
      ? ((headlineTarget - price) / price) * 100
      : null;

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

  // ─── Dual reset controls (founder decision) ──────────────────────────────
  // A saved model is active (rehydrated/just-saved, not yet "Reset to Dawo"-ed).
  const hasSavedModel = Boolean(yourView?.savedModelActive);
  // The current view DIFFERS from the saved model — i.e. there are unsaved edits
  // on top of it. When a saved model is active but the view matches it, there's
  // nothing to revert. (`viewMatchesSaved` is threaded from ValuationTab.)
  const viewDiffersFromSaved = hasSavedModel && !yourView?.viewMatchesSaved;
  // The view DIFFERS from Dawo whenever the user has any live edits (a saved
  // model loaded counts — it's a delta on Dawo) → "Reset to Dawo" is offered.
  const viewDiffersFromDawo = hasEdits;

  // ─── Your-card inputs (the repriced twin). The expected moves on any edit;
  //     the ladder (bear/base/bull) moves only for scenarios the user edited —
  //     driver-only edits leave it null, so we fall back to Dawo's ladder so the
  //     rail still renders with the moved expected. ──────────────────────────
  const yourExpected = hasEdits ? yourView!.expected : null;
  const yourVerdictLabel = hasEdits ? verdictFromUpside(yourExpected, price).label : "FAIR VALUE";
  const yourView_view =
    yourVerdictLabel === "UNDERVALUED" ? "POSITIVE" : yourVerdictLabel === "OVERVALUED" ? "NEGATIVE" : "NEUTRAL";
  const yourBear = (yourView?.bear ?? null) ?? bearPrice;
  const yourBase = (yourView?.base ?? null) ?? targetBase;
  const yourBull = (yourView?.bull ?? null) ?? targetHigh;
  const yourUpsidePct =
    hasEdits && typeof price === "number" && price > 0 && typeof yourExpected === "number"
      ? ((yourExpected - price) / price) * 100
      : null;

  // ─── A) PINNED OUTPUT ─────────────────────────────────────────────────────
  // A thin header line (pin + "Live output…" + the Distribution/Ladder toggle),
  // two side-by-side cards (Dawo's view | Your view) using the brief's
  // DawoCallCard template, a small price-probability chart (Dawo's distribution
  // only — single-focus; the You-overlay is a later phase), and a one-line
  // readout + Reset/Save.
  const distributionAvailable =
    !!priceDistribution &&
    Array.isArray(priceDistribution?.kde?.x) &&
    priceDistribution.kde.x.length >= 2;

  const pinChart =
    pinMode === "distribution" && distributionAvailable ? (
      <ScenarioDistribution
        variant="compact"
        distribution={priceDistribution}
        currentPrice={price}
        bullPrice={targetHigh}
        basePrice={targetBase}
        bearPrice={bearPrice}
      />
    ) : (
      // Ladder mode (or distribution unavailable) — a compact bull/base/bear
      // bar set so the pin never shows an empty hole.
      <ScenarioBars
        bullPrice={targetHigh}
        basePrice={targetBase}
        bearPrice={bearPrice}
        currentPrice={price}
        expectedPrice={expectedPrice}
      />
    );

  const scrollOutput = (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {/* Thin header line + Distribution/Ladder toggle */}
      <div style={{ display: "flex", alignItems: "center", gap: 7, color: "var(--muted)", fontSize: "0.72rem" }}>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <line x1="12" y1="17" x2="12" y2="22" />
          <path d="M5 17h14v-1.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V6h1a2 2 0 0 0 0-4H8a2 2 0 0 0 0 4h1v4.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24Z" />
        </svg>
        <span>Live output — stays pinned while you edit below</span>
        {distributionAvailable && (
          <div style={{ marginLeft: "auto", display: "inline-flex", gap: 2, border: "1px solid var(--border)", borderRadius: 6, padding: 2 }}>
            {(["distribution", "ladder"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setPinMode(m)}
                style={{
                  fontSize: "0.66rem",
                  fontWeight: 600,
                  textTransform: "capitalize",
                  color: pinMode === m ? "var(--text)" : "var(--muted)",
                  background: pinMode === m ? "var(--card2, var(--card))" : "transparent",
                  border: "none",
                  borderRadius: 4,
                  padding: "2px 8px",
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                {m}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Two side-by-side cards — Dawo's view | Your view — mirroring the Brief
          hero's DawoCallCard ↔ StreetConsensusCard grid (1fr 1fr; stacks on
          mobile). The Your card uses the muted "street" stripe so it reads as a
          counter-thesis; before any edit it shows a muted placeholder. */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr",
          gap: 10,
          alignItems: "stretch",
        }}
      >
        <DawoCallCard
          symbol={symbol}
          view={view}
          conviction={conviction}
          currentPrice={price}
          baseTargetPrice={headlineTarget}
          baseScenarioPrice={targetBase}
          isBlended={headlineIsProbWeighted}
          bearPrice={bearPrice}
          bullPrice={targetHigh}
          upsidePct={dawoUpsidePct}
          viewLabel="Dawo's view"
          accentColor="dawo"
        />
        {hasEdits ? (
          <DawoCallCard
            symbol={symbol}
            view={yourView_view}
            conviction={null}
            currentPrice={price}
            baseTargetPrice={yourExpected}
            baseScenarioPrice={yourBase}
            isBlended={false}
            bearPrice={yourBear}
            bullPrice={yourBull}
            upsidePct={yourUpsidePct}
            viewLabel="Your view"
            viewLinkHref={null}
            accentColor="street"
          />
        ) : (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              textAlign: "center",
              padding: "16px 18px",
              border: "1px dashed var(--border)",
              borderRadius: 12,
              color: "var(--muted)",
              fontSize: "0.78rem",
              lineHeight: 1.5,
              minHeight: 96,
            }}
          >
            Edit any layer below to build your view — it appears here against Dawo&rsquo;s.
          </div>
        )}
      </div>

      {/* The compact price-probability chart (Dawo's distribution only). */}
      {pinChart}
    </div>
  );

  // The PINNED strip — the ONLY sticky part of the output. The cards + chart
  // above scroll away as you edit; this thin live-output row (Your view · Dawo ·
  // Δ · verdict + Reset/Save) stays pinned so the headline + actions are always
  // in view while you work the controls below.
  const pinnedStrip = (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {/* One-line readout + Reset / Save. Before any edit, the readout is muted
          ("edit below…") but the buttons still anchor the strip. */}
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

        {/* Reset controls + Save — anchored to the pin. The founder decision:
            offer TWO distinct resets when a saved model is active. Both are
            quiet secondaries (let them wrap at narrow widths via the strip's
            flexWrap); Save is the primary accent.
              • "Revert to saved" (revert_to_saved bus) — drop only the unsaved
                session edits, return to the user's saved model. Shown only when
                a saved model is active AND the view differs from it.
              • "Reset to Dawo" (reset_view bus) — clear EVERYTHING (unsaved edits
                AND the saved model for this session) → Dawo's published call.
                Shown whenever the view differs from Dawo (any live edit). */}
        <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {hasSavedModel && viewDiffersFromSaved && (
            <button
              type="button"
              onClick={() => dispatch({ action: "revert_to_saved", symbol })}
              title={
                yourView?.savedExpected != null
                  ? `Discard your unsaved edits and return to your saved model ($${Math.round(yourView.savedExpected)})`
                  : "Discard your unsaved edits and return to your saved model"
              }
              style={{
                fontSize: "0.72rem",
                fontWeight: 600,
                color: "var(--muted)",
                background: "transparent",
                border: "1px solid var(--border)",
                borderRadius: 7,
                padding: "5px 11px",
                cursor: "pointer",
                fontFamily: "inherit",
                whiteSpace: "nowrap",
              }}
            >
              Revert to saved
            </button>
          )}
          <button
            type="button"
            onClick={() => dispatch({ action: "reset_view", symbol })}
            disabled={!viewDiffersFromDawo}
            title="Clear everything — unsaved edits and your saved model for this session — back to Dawo's published call"
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: viewDiffersFromDawo ? "var(--muted)" : "var(--border-strong, var(--muted))",
              background: "transparent",
              border: "1px solid var(--border)",
              borderRadius: 7,
              padding: "5px 11px",
              cursor: viewDiffersFromDawo ? "pointer" : "default",
              opacity: viewDiffersFromDawo ? 1 : 0.5,
              fontFamily: "inherit",
              whiteSpace: "nowrap",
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
              whiteSpace: "nowrap",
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
      {/* Vertical layout: the twin cards + chart (`scrollOutput`) lead but
          scroll away as you edit; ONLY the thin live-output strip (`pinnedStrip`
          — Your view · Dawo · Δ · verdict + Reset/Save) stays pinned, so editing
          gets the vertical space while the headline + actions stay in view. The
          control stack runs full-width below; "what changed" sits at the bottom.
          On mobile nothing sticks (same shape, just leads). */}
      {isMobile ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          {scrollOutput}
          {pinnedStrip}
          {editHint}
          {controlStack}
          {belowDetail}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          {scrollOutput}
          <div
            style={{
              position: "sticky",
              top: 56,
              zIndex: 2,
              background: "var(--bg)",
              paddingTop: 8,
              paddingBottom: 10,
              borderBottom: "1px solid var(--border-soft, var(--border))",
            }}
          >
            {pinnedStrip}
          </div>
          {editHint}
          {controlStack}
          {belowDetail}
        </div>
      )}
    </div>
  );
}
