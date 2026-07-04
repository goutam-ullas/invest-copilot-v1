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
import { isEngineChecklist, type XeChecklist } from "./xeTypes";
import { FairValueBand } from "./FairValueBand";
import { ExpectedReturnBar } from "./ExpectedReturnBar";
import { TriggerChips } from "./TriggerChips";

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

export function XeBriefPanel({
  checklist,
  spot,
  onTriggerClick,
}: {
  checklist: any;
  /** Live price — preferred over the stored snapshot for the "Now" marker. */
  spot?: number | null;
  onTriggerClick?: () => void;
}) {
  if (!isXeBriefOn() || !isEngineChecklist(checklist)) return null;
  const ck = checklist as XeChecklist;

  const stress = ck.stress_summary || {};
  const p10 = stress.fair_value_p10 ?? null;
  const p50 = stress.fair_value_p50 ?? null;
  const p90 = stress.fair_value_p90 ?? null;
  const nowPrice =
    typeof spot === "number" && Number.isFinite(spot) ? spot : stress.spot ?? null;

  const er = ck.expected_return || {};
  const narrative = ck.narrative || null;
  const narrativeAvailable = !!narrative && narrative.available === true;
  const variant = ck.variant_perception || null;
  const pBeat = ck.p_beat_sector_pct;

  const hasBand =
    typeof p10 === "number" && typeof p50 === "number" && typeof p90 === "number";
  const hasER =
    typeof er.carry === "number" ||
    typeof er.fundamental === "number" ||
    typeof er.rerating === "number";
  const hasScenarios = Array.isArray(ck.scenarios) && ck.scenarios.length > 0;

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
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <SectionEyebrow>What&apos;s priced in</SectionEyebrow>
        {typeof pBeat === "number" && (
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
      </div>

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
          {!narrativeAvailable && (
            <span style={{ fontSize: "0.68rem", color: "var(--muted)", fontStyle: "italic" }}>
              Numbers-only read — narrative unavailable.
            </span>
          )}
        </div>
      )}

      {hasBand && (
        <FairValueBand p10={p10} p50={p50} p90={p90} spot={nowPrice} />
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
    </div>
  );
}
