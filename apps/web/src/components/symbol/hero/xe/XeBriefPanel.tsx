"use client";

/**
 * XeBriefPanel — the Expectations-Engine hero surface (Phase 4, PR-4.4).
 *
 * Assembles, on the per-symbol Brief hero:
 *   1. "What's priced in"  — the implied-expectations read (variant perception)
 *                            + the narrated thesis when available
 *   2. Fair-value band      — the p10 · p50 · p90 interval + Now marker
 *   3. Expected-return bar   — carry / fundamental / rerating decomposition
 *   4. Trigger chips         — the bear/base/bull falsifiers (= ACC revisit
 *                              conditions)
 *
 * Gated TWICE: the XE_BRIEF flag (isXeBriefOn) AND engine authorship
 * (checklist.engine === 'expectations_engine:v1'). On a non-engine row it
 * renders null, so flipping the flag on a legacy row is a no-op.
 *
 * NUMBERS come from the LOCKED checklist, never from prose. When the narrator
 * produced no usable sentences the panel shows the numbers + an explicit
 * "narrative unavailable" label — a numbers-only brief is a valid state.
 *
 * Tokens only (light + dark). No external deps.
 */
import React from "react";
import { isXeBriefOn } from "@/lib/useXeBrief";
import { isEngineChecklist, reasonLabel, type XeChecklist } from "./xeTypes";
import { FairValueCurve } from "./FairValueCurve";
import { ExpectedReturnBar } from "./ExpectedReturnBar";
import { TriggerChips } from "./TriggerChips";
import { XeDriverSliders, type XeUserDistribution } from "./XeDriverSliders";

function SectionEyebrow({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        fontSize: "0.62rem",
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: "var(--muted)",
      }}
    >
      {children}
    </div>
  );
}

/** A compact labelled prose block for the richer narrator sections
 *  (What's priced in / Bull case / Bear case / Key risks). Renders nothing
 *  when the body is missing or blank — graceful degradation, never a blank box. */
function NarrativeBlock({ label, body }: { label: string; body?: string | null }) {
  if (typeof body !== "string" || body.trim() === "") return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.05em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        {label}
      </div>
      <p style={{ margin: 0, fontSize: "0.82rem", lineHeight: 1.5, color: "var(--text-2)" }}>
        {body}
      </p>
    </div>
  );
}

/** Small derived POS/NEU/NEG label from p_beat_sector — DEMOTED from the hero
 *  verdict (the distribution band is the headline now, Phase C1 re-center). */
function derivedCall(pBeat?: number | null): { label: string; color: string } | null {
  if (typeof pBeat !== "number") return null;
  if (pBeat >= 60) return { label: "Positive", color: "var(--tone-good)" };
  if (pBeat <= 40) return { label: "Negative", color: "var(--tone-bad)" };
  return { label: "Neutral", color: "var(--text-2)" };
}

export function XeBriefPanel({
  checklist,
  spot,
  symbol,
  onTriggerClick,
  onUserDistribution,
  appliedDriverOverrides,
  appliedLabel,
}: {
  checklist: any;
  /** Live price — preferred over the stored snapshot for the "Now" marker. */
  spot?: number | null;
  /** Symbol — required for the Phase-C2 driver reprice. When absent the sliders
   *  don't mount (read-only distribution panel). */
  symbol?: string;
  onTriggerClick?: () => void;
  /** Phase C2 — bubbles the user's repriced distribution up so the Brief's
   *  ThreeWayCompare can light its "You" curve. Absent → sliders don't mount. */
  onUserDistribution?: (d: XeUserDistribution | null) => void;
  /** Phase B — engine driver overrides pre-applied from a chat what-if. */
  appliedDriverOverrides?: Record<string, number> | null;
  appliedLabel?: string | null;
}) {
  if (!isXeBriefOn() || !isEngineChecklist(checklist)) return null;
  const ck = checklist as XeChecklist;

  const stress = ck.stress_summary || {};
  const p10 = stress.fair_value_p10 ?? null;
  const p25 = stress.fair_value_p25 ?? null;
  const p50 = stress.fair_value_p50 ?? null;
  const p75 = stress.fair_value_p75 ?? null;
  const p90 = stress.fair_value_p90 ?? null;
  const frame = ck.frame || null;
  const nowPrice =
    typeof spot === "number" && Number.isFinite(spot) ? spot : stress.spot ?? null;

  const er = ck.expected_return || {};
  const narrative = ck.narrative || null;
  const narrativeAvailable = !!narrative && narrative.available === true;
  const variant = ck.variant_perception || null;
  const pBeat = ck.p_beat_sector_pct;

  // State the graders reached: a HARD abstain (no call), a CONTESTED publish
  // (low-conviction, wide), or a normal confident read. Both non-normal states
  // still show the band below — never a blank card.
  const abstained = ck.abstained === true;
  const contested = ck.contested === true && !abstained;
  const abstainReasons = (ck.abstain_reasons || []).map(reasonLabel);
  const contestedReasons = (ck.contested_reasons || []).map(reasonLabel);

  const hasBand =
    typeof p10 === "number" && typeof p50 === "number" && typeof p90 === "number";
  const hasER =
    typeof er.carry === "number" ||
    typeof er.fundamental === "number" ||
    typeof er.rerating === "number";
  const hasScenarios = Array.isArray(ck.scenarios) && ck.scenarios.length > 0;
  const call = derivedCall(pBeat);
  // Phase C2 — the "form your own view" sliders mount only when we have a symbol
  // + a distribution to reprice from (an invertible engine row) and a consumer
  // wired to receive the You distribution.
  const showSliders = !!symbol && !!onUserDistribution && hasBand;

  // nothing engine-specific to show → render null (don't leave an empty box)
  if (!hasBand && !hasER && !hasScenarios && !variant) return null;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 16,
        padding: "16px 18px",
        background: "var(--card)",
        border: "1px solid var(--border)",
        borderRadius: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <SectionEyebrow>What&apos;s priced in</SectionEyebrow>
        {!abstained && typeof pBeat === "number" && (
          <span
            style={{
              fontSize: "0.66rem",
              fontWeight: 600,
              color: "var(--accent)",
              background: "var(--accent-bg)",
              border: "1px solid var(--accent-border)",
              borderRadius: 999,
              padding: "1px 8px",
            }}
            title="Calibrated probability this name beats its sector over the horizon."
          >
            {Math.round(pBeat)}% to beat sector
          </span>
        )}
        {/* Phase C1 re-center — the POS/NEU/NEG call is DEMOTED to a small
            derived label; the distribution band below is the headline. Hidden on
            a hard abstain (a NEUTRAL/50 call there is meaningless). */}
        {!abstained && call && (
          <span
            style={{ fontSize: "0.66rem", fontWeight: 600, color: call.color }}
            title="A directional label derived from the probability of beating the sector — the distribution is the real read."
          >
            · {call.label}
          </span>
        )}
      </div>

      {/* The frame — the engine's valuation archetype (cohort + method). */}
      {frame && (frame.method || frame.cohort) && (
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: -8 }}>
          <span style={{ fontWeight: 600, color: "var(--text-2)" }}>Framed as</span>{" "}
          {[frame.method, frame.cohort].filter(Boolean).join(" · ")}
        </div>
      )}

      {/* CONTESTED / ABSTAINED state banner — never a blank card. The band still
          renders below; this contextualizes it as low-conviction (contested) or
          not-a-call (abstain). */}
      {(abstained || contested) && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 4,
            padding: "9px 11px",
            borderRadius: 8,
            background: abstained ? "var(--tone-info-bg)" : "var(--tone-warn-bg)",
            border: `1px solid ${abstained ? "var(--tone-info-border)" : "var(--tone-warn-border)"}`,
          }}
        >
          <div
            style={{
              fontSize: "0.72rem",
              fontWeight: 700,
              color: abstained ? "var(--tone-info)" : "var(--tone-warn)",
            }}
          >
            {abstained ? "Dawo isn’t calling this one" : "Contested — low conviction"}
          </div>
          <div style={{ fontSize: "0.78rem", lineHeight: 1.45, color: "var(--text-2)" }}>
            {abstained
              ? `The graders couldn’t reach a confident read${
                  abstainReasons.length ? ` — ${abstainReasons.slice(0, 2).join("; ")}` : ""
                }. The range below is context, not a call.`
              : `The blind graders genuinely disagree here${
                  contestedReasons.length ? ` (${contestedReasons.slice(0, 1).join("; ")})` : ""
                }, so this is a deliberately wide, low-conviction read — both sides are live.`}
          </div>
        </div>
      )}

      {/* the implied-expectations read + narrated thesis */}
      {(variant || narrativeAvailable) && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {narrativeAvailable && narrative?.thesis ? (
            <p style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.55, color: "var(--text)" }}>
              {narrative.thesis}
            </p>
          ) : variant ? (
            <p style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.55, color: "var(--text)" }}>
              {variant}
            </p>
          ) : null}
          {narrativeAvailable && narrative?.pre_mortem && (
            <p style={{ margin: 0, fontSize: "0.8rem", lineHeight: 1.5, color: "var(--text-2)" }}>
              <span style={{ color: "var(--muted)", fontWeight: 600 }}>Pre-mortem: </span>
              {narrative.pre_mortem}
            </p>
          )}
          {/* Richer narrator sections — each renders only when its field is a
              non-empty string (missing → nothing, never a blank box). */}
          {narrativeAvailable &&
            (narrative?.whats_priced_in ||
              narrative?.bull_case ||
              narrative?.bear_case ||
              narrative?.key_risks) && (
              <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 2 }}>
                <NarrativeBlock label="What's priced in" body={narrative?.whats_priced_in} />
                <NarrativeBlock label="Bull case" body={narrative?.bull_case} />
                <NarrativeBlock label="Bear case" body={narrative?.bear_case} />
                <NarrativeBlock label="Key risks" body={narrative?.key_risks} />
              </div>
            )}
          {!narrativeAvailable && (
            <span style={{ fontSize: "0.68rem", color: "var(--muted)", fontStyle: "italic" }}>
              Numbers-only read — narrative unavailable.
            </span>
          )}
        </div>
      )}

      {hasBand && (
        <FairValueCurve
          p10={p10}
          p25={p25}
          p50={p50}
          p75={p75}
          p90={p90}
          spot={nowPrice}
          scenarios={ck.scenarios ?? null}
        />
      )}

      {hasER && (
        <ExpectedReturnBar
          carry={er.carry}
          fundamental={er.fundamental}
          rerating={er.rerating}
          total={er.expected_return}
        />
      )}

      {hasScenarios && (
        <TriggerChips scenarios={ck.scenarios} onTriggerClick={onTriggerClick} />
      )}

      {/* Phase C2 — "form your own view": ABSOLUTE engine driver sliders that
          reprice the MC-DCF live and light the ThreeWayCompare "You" curve. */}
      {showSliders && (
        <div style={{ borderTop: "1px solid var(--border-soft, var(--border))", paddingTop: 12 }}>
          <XeDriverSliders
            symbol={symbol!}
            posteriors={ck.driver_posteriors ?? null}
            appliedDriverOverrides={appliedDriverOverrides ?? null}
            appliedLabel={appliedLabel ?? null}
            onUserDistribution={onUserDistribution}
          />
        </div>
      )}
    </div>
  );
}
