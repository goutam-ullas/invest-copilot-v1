"use client";

/**
 * ConvictionCapture — the "confident hold, because →" affordance (ACC Phase 0).
 *
 * The *capture* step of the Answer→Capture→Revisit→Compound loop, and the
 * heart of Dawo's narrowed strategy (Authored-Conviction Coverage). Dawo gave
 * the evidence; the user authors the decision. This records a first-class
 * user-authored conviction artifact — NOT advice. The copy is deliberately
 * "you decide, Dawo keeps the record and tells you if the facts change",
 * never "Dawo tells you to buy or sell X".
 *
 * A lightweight INLINE form (not a modal) that lives on the symbol Brief hero,
 * right after the verdict + the variant-perception lede ("what the Street is
 * missing") — framed as the user's decision moment.
 *
 *   Prompt        "So — what's your call?"
 *   Action chips  Hold · Add · Trim · Exit
 *   because →     required textarea (maps to `reason`; submit gated on non-empty)
 *   revisit       optional one-liner (`revisit_condition` + `revisit_by`)
 *
 * Price-triggered nudge: when the Brief was opened from a price-move surface
 * (`triggerProvenance === 'price'`) and the user picks Trim/Exit, a quiet,
 * NON-blocking note nudges reasoned inaction ("a price-triggered trim won't
 * strengthen your record — what would have to be true for you to be wrong?").
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReasonChips, buildChips, chipsToReason, type ReasonSource } from "./ReasonChips";
import { CallConsequence } from "./CallConsequence";
import { recordExaminedConviction, getSuggestedRevisit, getImpliedExpectations, type SuggestedRevisit } from "@/lib/client";
import { isXeBriefOn } from "@/lib/useXeBrief";
import { trackEvent } from "@/providers/PostHogProvider";
import type { ExaminedConviction } from "@/lib/types";

type HeldStanceAction = "hold" | "add" | "trim" | "exit";
type CandidateStanceAction = "conviction_buy" | "watching" | "pass";
type StanceAction = HeldStanceAction | CandidateStanceAction;

// Held-position vocabulary (the ACC path — a name you own).
const HELD_ACTIONS: { id: HeldStanceAction; label: string }[] = [
  { id: "hold", label: "Hold" },
  { id: "add", label: "Add" },
  { id: "trim", label: "Trim" },
  { id: "exit", label: "Exit" },
];

// Candidate vocabulary (C1 "front door -> capture" — a name from the research
// feed you do NOT own). A candidate conviction still compounds the calibration
// record but does not enter ACC (measured over held positions). The verbs are
// deliberately not buy/sell recommendations — they record YOUR read.
const CANDIDATE_ACTIONS: { id: CandidateStanceAction; label: string }[] = [
  { id: "conviction_buy", label: "Would buy" },
  { id: "watching", label: "Watching" },
  { id: "pass", label: "Pass" },
];

const REVISIT_TEMPLATE = "hold unless FCF margin <22% at the next print";

/** Turn the engine's bear trigger into a human-readable revisit line for the
 *  free-text field (the structured fields still ride along for machine resolve). */
function suggestionProse(s: SuggestedRevisit): string {
  if (s.prose) return s.prose;
  const metric = (s.metric || "the trigger").replace(/_/g, " ");
  const comp = s.comparator === "above" ? "rises above" : "falls below";
  const thr =
    typeof s.threshold === "number"
      ? (s.unit || "").toLowerCase() === "usd"
        ? `$${s.threshold.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
        : `${s.threshold}${(s.unit || "").toLowerCase() === "pct" ? "%" : ""}`
      : "";
  return `revisit if ${metric} ${comp} ${thr}`.trim();
}

export function ConvictionCapture({
  symbol,
  triggerProvenance = "pull",
  groundedSignals = 0,
  region = "us",
  sourceArtifact = "stance",
  mode = "held",
  reasonSource,
  onSaved,
}: {
  /** Drivers and the street assumption the page already showed. Absent on
   *  mounts that have no analysis behind them — the free-text path still
   *  works there, so no existing caller changes. */
  reasonSource?: ReasonSource;
  symbol: string;
  /**
   * "held" (default) = the Hold/Add/Trim/Exit ACC vocabulary for a name the
   * user owns — byte-identical to the original form. "candidate" = the
   * Would-buy/Watching/Pass vocabulary for a non-held research-feed idea (C1).
   * Default preserves every existing mount unchanged.
   */
  mode?: "held" | "candidate";
  /**
   * How the user arrived at this decision moment. `'price'` if the Brief was
   * opened from a "what moved it" / price-move surface, `'filing'|'guidance'|
   * 'rating'` from a bell material-event, else `'pull'` (a normal symbol open).
   * Best-effort — defaults to `'pull'`.
   */
  triggerProvenance?: ExaminedConviction["trigger_provenance"];
  /** Best-effort count of Dawo evidence tiles / tool-results seen this session. */
  groundedSignals?: number;
  region?: string;
  /** What produced this capture — "stance" (default) or "valuation_edit" when it
   *  follows a driver edit (XE UX Phase C3). Rides through to record_examined_
   *  conviction. */
  sourceArtifact?: string;
  /**
   * Fired after a conviction is persisted (ACC M1). The parent
   * (YourConvictions) uses it to re-fetch so the new call leads the visible
   * record. Called shortly after the "Logged" confirmation appears so the
   * user still sees the affirmation before the record refreshes. Optional —
   * the bare Phase-0 form (no record around it) leaves it unset.
   */
  onSaved?: () => void;
}) {
  const isCandidate = mode === "candidate";
  const actions = isCandidate ? CANDIDATE_ACTIONS : HELD_ACTIONS;
  const [action, setAction] = useState<StanceAction | null>(null);
  const [reason, setReason] = useState("");
  // Selection, not composition. The blank box asked for the rarest behaviour
  // in consumer software; two taps on reasons we already showed them produce a
  // more specific record AND a machine-readable one, which is what lets a
  // revisit condition fire on it later.
  const [picked, setPicked] = useState<string[]>([]);
  // A trim has to trim TO something. Until the surface offers a slider this is
  // a stated default rather than a hidden one: two-thirds of what is held.
  // `null` lets the engine answer for a full exit.
  const [trimToWeight] = useState<number | null>(null);
  const [showFreeText, setShowFreeText] = useState(false);
  const chips = useMemo(
    () => (action ? buildChips(reasonSource || {}, action) : []),
    [action, reasonSource],
  );
  const togglePick = useCallback((id: string) => {
    setPicked((prev) => prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]);
  }, []);
  const composedReason = useMemo(
    () => chipsToReason(chips, picked, reason),
    [chips, picked, reason],
  );
  const [showRevisit, setShowRevisit] = useState(false);
  const [revisitCondition, setRevisitCondition] = useState("");
  const [revisitBy, setRevisitBy] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // XE UX Phase C3 — the engine's bear trigger, offered as a ready-to-adopt
  // (machine-resolvable) revisit condition. When the user adopts it, the
  // structured fields ride along so a matching scenario trigger firing resolves
  // this conviction (condition_fired). Null when the engine hasn't published one
  // (legacy row / burn-in) — the capture form is byte-identical in that case.
  const [suggestedRevisit, setSuggestedRevisit] = useState<SuggestedRevisit | null>(null);
  const [adoptedTrigger, setAdoptedTrigger] = useState<SuggestedRevisit | null>(null);
  useEffect(() => {
    let alive = true;
    setSuggestedRevisit(null);
    setAdoptedTrigger(null);
    // Ship-dark: the engine's bear-trigger pre-fill only appears on the XE Brief.
    // Without this gate, backfilling scenario_triggers (XE_SCENARIO_TRIGGERS_ENABLED)
    // ahead of the frontend flip would leak the new capture UI onto the legacy Brief.
    if (!isXeBriefOn()) return () => { alive = false; };
    getSuggestedRevisit(symbol, region)
      .then((r) => { if (alive) setSuggestedRevisit(r?.suggestion?.metric ? r.suggestion : null); })
      .catch(() => { if (alive) setSuggestedRevisit(null); });
    return () => { alive = false; };
  }, [symbol, region]);

  const adoptSuggested = () => {
    if (!suggestedRevisit) return;
    setShowRevisit(true);
    setRevisitCondition(suggestionProse(suggestedRevisit));
    if (suggestedRevisit.deadline) setRevisitBy(String(suggestedRevisit.deadline).slice(0, 10));
    setAdoptedTrigger(suggestedRevisit);
  };

  // Fire `examination_opened` once per symbol when the form first renders —
  // the numerator of the examination-completion-rate (leading input #2).
  const openedRef = useRef<string | null>(null);
  useEffect(() => {
    if (openedRef.current === symbol) return;
    openedRef.current = symbol;
    trackEvent("examination_opened", {
      symbol,
      trigger_provenance: triggerProvenance,
      grounded_signals: groundedSignals,
    });
  }, [symbol, triggerProvenance, groundedSignals]);

  // After a successful capture, let the parent (YourConvictions) re-fetch so
  // the new call leads the visible record — but only after the "Logged"
  // confirmation has been on screen long enough to register. Without `onSaved`
  // (the bare Phase-0 form) this is a no-op.
  useEffect(() => {
    if (!saved || !onSaved) return;
    const t = setTimeout(() => onSaved(), 1400);
    return () => clearTimeout(t);
  }, [saved, onSaved]);

  // The price-triggered-trim nudge: only when the user arrived via a price
  // move AND is about to record a noise-trim. Non-blocking — submit stays live.
  // Held-mode only (candidate stances have no price-trim semantics).
  const showPriceTrimNudge =
    !isCandidate && triggerProvenance === "price" && (action === "trim" || action === "exit");

  // A tap is a complete conviction. Requiring prose here is what made the
  // previous metric measure willingness to write rather than reliance.
  const canSubmit = !!action && composedReason.trim().length > 0 && !submitting;

  const handleSubmit = async () => {
    if (!action || composedReason.trim().length === 0) return;
    setSubmitting(true);
    setError(null);
    try {
      const body: ExaminedConviction = {
        symbol,
        stance_action: action,
        reason: composedReason.trim(),
        trigger_provenance: triggerProvenance,
        grounded_signals: groundedSignals,
        region,
        source_artifact: sourceArtifact,
      };
      // Snapshot what was on screen. Without this the payback block can only
      // restate their own sentence back at them, which is the journaling trap
      // with better typography.
      try {
        const xe = await getImpliedExpectations(symbol);
        if (xe && xe.invertible) {
          body.context = {
            reason_ids: picked,
            required_5y_cagr: xe.implied_5y_cagr ?? null,
            spot: xe.spot ?? null,
            card_id: xe.kernel_id ?? null,
          };
        } else {
          body.context = { reason_ids: picked };
        }
      } catch {
        // A missing snapshot must never block the call itself.
        body.context = { reason_ids: picked };
      }

      const rc = revisitCondition.trim();
      const rb = revisitBy.trim();
      if (rc) body.revisit_condition = rc;
      if (rb) body.revisit_by = rb;
      // XE UX Phase C3 — when the user ADOPTED the engine's bear trigger, ride the
      // structured (machine-resolvable) fields along so the falsifier watcher can
      // resolve this conviction when the trigger fires. Only when the current
      // revisit text still matches the adopted trigger (the user didn't rewrite it).
      if (adoptedTrigger && rc && rc === suggestionProse(adoptedTrigger)) {
        body.revisit_metric = adoptedTrigger.metric;
        body.revisit_comparator = adoptedTrigger.comparator;
        body.revisit_threshold = adoptedTrigger.threshold;
        body.revisit_unit = adoptedTrigger.unit;
        body.revisit_source_run_ts = adoptedTrigger.source_run_ts ?? null;
      }
      const res = await recordExaminedConviction(body);
      if (res?.ok) {
        setSaved(true);
        trackEvent("examination_committed", {
          symbol,
          stance_action: action,
          trigger_provenance: triggerProvenance,
          grounded_signals: groundedSignals,
          has_revisit: !!rc,
        });
        // Additive (MVP M2) — broadcast the commit so the onboarding flow can
        // advance to its confirmation + connect step. No-op for everyone not
        // listening; existing behavior is unchanged.
        try {
          window.dispatchEvent(
            new CustomEvent("dawo-conviction-committed", {
              detail: { symbol, stance_action: action },
            }),
          );
        } catch {
          /* ignore */
        }
      } else {
        setError(res?.error || "Could not save — try again.");
      }
    } catch (err: any) {
      // Some refusals are not failures to retry. "Make an account" and
      // "your record is full" are both states a retry cannot fix, so showing
      // "try again" would send someone round a loop that cannot succeed.
      // (The capacity case is inert during beta; kept so it reads correctly
      // whenever a limit is introduced.)
      const detail = err?.detail?.detail ?? err?.detail;
      if (detail?.detail === "account_required") {
        setError(detail.why || "Create a free account to keep this.");
      } else if (detail?.reason === "conviction_capacity_reached") {
        setError(detail.detail || "Your record is full.");
      } else {
        setError("Could not save — try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  // ── Captured state — a calm confirmation; the user sees they authored a
  //    conviction on this name. No advice framing: Dawo keeps the record. ──
  if (saved) {
    return (
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          padding: "12px 14px",
          background: "var(--tone-good-bg, var(--card2))",
          border: "1px solid var(--tone-good-border, var(--border))",
          borderRadius: 10,
        }}
      >
        <span
          aria-hidden
          style={{
            flexShrink: 0,
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            width: 20,
            height: 20,
          }}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--tone-good)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        </span>
        <div>
          <div style={{ fontSize: "0.86rem", fontWeight: 600, color: "var(--text)" }}>
            Logged — Dawo will tell you if the facts change.
          </div>
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>
            Your {isCandidate ? "read" : "call"} on {symbol} is on the record. Reasoned, not reactive — that&apos;s the point.
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      data-rd-capture
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 12,
        padding: "14px 16px",
        background: "var(--card)",
        border: "1px solid var(--border-strong, var(--border))",
        borderRadius: 12,
      }}
    >
      {/* Prompt — the decision belongs to the user. Dawo documented the evidence. */}
      <div>
        <div className="rd-display" style={{ fontSize: "1rem", color: "var(--text)" }}>
          {isCandidate ? "So — what's your read?" : "So — what's your call?"}
        </div>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 3, lineHeight: 1.5 }}>
          {isCandidate
            ? "You've seen Dawo's evidence on a name you don't own. Author your read — Dawo keeps the record and tells you if the facts change."
            : "You've seen Dawo's evidence. Author the call — Dawo keeps the record and tells you if the facts change."}
        </div>
      </div>

      {/* Action chips — held: Hold·Add·Trim·Exit / candidate: Would buy·Watching·Pass */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 7 }}>
        {actions.map((a) => {
          const active = action === a.id;
          return (
            <button
              key={a.id}
              type="button"
              className="dawoChip"
              aria-pressed={active}
              onClick={() => setAction(a.id)}
              style={
                active
                  ? {
                      color: "var(--accent-text, var(--accent))",
                      borderColor: "var(--accent-border, var(--accent))",
                      background: "var(--accent-subtle, var(--accent-bg))",
                      fontWeight: 600,
                    }
                  : undefined
              }
            >
              {a.label}
            </button>
          );
        })}
      </div>

      {/* Price-triggered-trim nudge — quiet, non-blocking. Reasoned inaction. */}
      {showPriceTrimNudge && (
        <div
          style={{
            fontSize: "0.76rem",
            lineHeight: 1.5,
            color: "var(--text-2)",
            padding: "9px 11px",
            background: "var(--tone-warn-bg, var(--card2))",
            border: "1px solid var(--tone-warn-border, var(--border))",
            borderRadius: 8,
          }}
        >
          A price-triggered trim won&apos;t strengthen your record — what would have to be true
          for you to be wrong? You can still log it.
        </div>
      )}

      {/* THE SEAM. What this call does to the portfolio, before it is recorded
          — the tax bill lot by lot for a trim, the resulting weight for an add.
          Both come from engines the Plan surface has had all along; the symbol
          page simply never asked them. A hold prices nothing. */}
      {action ? (
        <CallConsequence
          symbol={symbol}
          action={action}
          toWeight={action === "trim" ? trimToWeight : null}
        />
      ) : null}

      {/* "because →", as selection rather than composition.
          The chips are the drivers this page just named. Tapping two produces
          a more specific record than most people would type, and a
          machine-readable one — which is what lets a revisit condition fire on
          it and lets calibration group like reasons together. Free text is
          still here, behind a link, for the people who want it. */}
      {action && chips.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <span
            className="rd-sechead"
            style={{ fontSize: "0.72rem", color: "var(--text-2)", fontWeight: 600 }}
          >
            because → tap what&apos;s doing the work
          </span>
          <ReasonChips chips={chips} selected={picked} onToggle={togglePick} />
          {!showFreeText ? (
            <button
              type="button"
              onClick={() => setShowFreeText(true)}
              style={{
                alignSelf: "flex-start", background: "none", border: "none",
                padding: 0, fontSize: "0.78rem", color: "var(--muted)",
                cursor: "pointer", textDecoration: "underline",
              }}
            >
              + add my own reason
            </button>
          ) : null}
        </div>
      )}

      {/* Free text: optional when chips exist, and the only path when they do
          not (a symbol with no analysis behind it still has to be recordable). */}
      {action && (chips.length === 0 || showFreeText) && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <label
            htmlFor={`conviction-reason-${symbol}`}
            className="rd-sechead"
            style={{ fontSize: "0.72rem", color: "var(--text-2)", fontWeight: 600 }}
          >
            {chips.length === 0 ? "because →" : "in your own words (optional)"}
          </label>
          <textarea
            id={`conviction-reason-${symbol}`}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="What makes this the right call? Cite the evidence that convinced you."
            rows={3}
            style={{
              width: "100%",
              resize: "vertical",
              fontFamily: "inherit",
              fontSize: "0.84rem",
              lineHeight: 1.5,
              color: "var(--text)",
              background: "var(--input-bg, var(--card2))",
              border: "1px solid var(--border)",
              borderRadius: 8,
              padding: "9px 11px",
              boxSizing: "border-box",
            }}
          />

          {/* Optional "revisit when / unless" — strongly encouraged. */}
          {showRevisit ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 2 }}>
              <label
                htmlFor={`conviction-revisit-${symbol}`}
                className="rd-sechead"
                style={{ fontSize: "0.72rem", color: "var(--text-2)", fontWeight: 600 }}
              >
                revisit when / unless
              </label>
              <input
                id={`conviction-revisit-${symbol}`}
                type="text"
                value={revisitCondition}
                onChange={(e) => setRevisitCondition(e.target.value)}
                placeholder={REVISIT_TEMPLATE}
                style={{
                  width: "100%",
                  fontFamily: "inherit",
                  fontSize: "0.82rem",
                  color: "var(--text)",
                  background: "var(--input-bg, var(--card2))",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "8px 11px",
                  boxSizing: "border-box",
                }}
              />
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <input
                  type="text"
                  value={revisitBy}
                  onChange={(e) => setRevisitBy(e.target.value)}
                  placeholder="by when? e.g. Q3 earnings"
                  style={{
                    flex: "1 1 160px",
                    fontFamily: "inherit",
                    fontSize: "0.8rem",
                    color: "var(--text)",
                    background: "var(--input-bg, var(--card2))",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    padding: "7px 11px",
                    boxSizing: "border-box",
                  }}
                />
                {suggestedRevisit && (
                  <button
                    type="button"
                    className="dawoChip"
                    onClick={adoptSuggested}
                    title={suggestedRevisit.prose || undefined}
                  >
                    Use Dawo&apos;s bear trigger
                  </button>
                )}
                {!revisitCondition.trim() && (
                  <button
                    type="button"
                    className="dawoChip"
                    onClick={() => setRevisitCondition(REVISIT_TEMPLATE)}
                  >
                    Use a template
                  </button>
                )}
              </div>
              {adoptedTrigger && revisitCondition.trim() === suggestionProse(adoptedTrigger) && (
                <span style={{ fontSize: "0.66rem", color: "var(--muted)" }}>
                  Dawo will watch this automatically — it resolves your call when the trigger fires.
                </span>
              )}
            </div>
          ) : suggestedRevisit ? (
            // XE UX Phase C3 — lead with Dawo's falsifier as the one-click adopt.
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
              <button
                type="button"
                onClick={adoptSuggested}
                title={suggestedRevisit.prose || undefined}
                style={{
                  alignSelf: "flex-start", background: "none", border: "none", padding: "2px 0",
                  fontSize: "0.76rem", fontWeight: 500, color: "var(--accent-text, var(--accent))",
                  cursor: "pointer", fontFamily: "inherit",
                }}
              >
                + Watch Dawo&apos;s bear trigger →
              </button>
              <button
                type="button"
                onClick={() => setShowRevisit(true)}
                style={{
                  background: "none", border: "none", padding: "2px 0",
                  fontSize: "0.74rem", fontWeight: 500, color: "var(--text-2, var(--muted))",
                  cursor: "pointer", fontFamily: "inherit",
                }}
              >
                or write your own
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setShowRevisit(true)}
              style={{
                alignSelf: "flex-start",
                background: "none",
                border: "none",
                padding: "2px 0",
                fontSize: "0.76rem",
                fontWeight: 500,
                color: "var(--accent-text, var(--accent))",
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              + Add a revisit condition (recommended)
            </button>
          )}

          {error && (
            <div style={{ fontSize: "0.76rem", color: "var(--tone-bad)" }}>{error}</div>
          )}

          {/* flexWrap + a non-shrinking, nowrap button: on narrow phones the
              disclaimer drops to its own line instead of squeezing the CTA into
              a 3-line "Log / my / call" square. */}
          <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 10, marginTop: 4 }}>
            <button
              type="button"
              onClick={handleSubmit}
              disabled={!canSubmit}
              style={{
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 6,
                flexShrink: 0,
                whiteSpace: "nowrap",
                background: canSubmit ? "var(--accent)" : "var(--card2)",
                color: canSubmit ? "#fff" : "var(--muted)",
                border: `1px solid ${canSubmit ? "var(--accent)" : "var(--border)"}`,
                borderRadius: 8,
                padding: "10px 18px",
                fontSize: "0.83rem",
                fontWeight: 600,
                cursor: canSubmit ? "pointer" : "default",
                fontFamily: "inherit",
              }}
            >
              {submitting ? "Logging…" : isCandidate ? "Log my read" : "Log my call"}
            </button>
            <span style={{ fontSize: "0.72rem", color: "var(--muted)", flex: "1 1 180px", minWidth: 0 }}>
              This is your record, not advice — Dawo just keeps it and watches the facts.
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
