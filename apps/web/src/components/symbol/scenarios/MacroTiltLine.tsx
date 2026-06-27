"use client";

/**
 * MacroTiltLine — 2026-06-27 (Macro Research Desk, Track A1).
 *
 * A single compact, research-framed line above the bull/base/bear cards
 * that explains HOW the current macro regime moved the odds the analyst
 * published. The scenario weights rendered below already INCLUDE this
 * adjustment — this line is an *explanation of the odds*, not advice.
 *
 * Data comes from `checklist.macro_tilt` (persisted by the backend in
 * lead_analyst.persist_verdict + analyst_modules/evidence.py). Renders
 * nothing when the tilt is absent (flag off / no tilt applied / pre-tilt
 * rows). Caller already gates on useRedesign(); this component is purely
 * presentational + degrades gracefully on partial data.
 *
 * Tokens-only (no hardcoded colors) so both themes stay intact. The
 * informational tint (--tone-info-*) signals "context", deliberately not
 * good/bad — a regime headwind is not a sell signal.
 */

import React from "react";
import { TYPE } from "../system/tokens";
import type { MacroTilt } from "@/lib/symbolTypes";

export function MacroTiltLine({ tilt }: { tilt: MacroTilt | null | undefined }) {
  if (!tilt || typeof tilt !== "object") return null;

  const deltaBear =
    typeof tilt.delta_bear_pp === "number" && Number.isFinite(tilt.delta_bear_pp)
      ? tilt.delta_bear_pp
      : null;
  const rationale =
    typeof tilt.rationale === "string" && tilt.rationale.trim()
      ? tilt.rationale.trim()
      : null;

  // Need at least one substantive signal to be worth showing. A zero delta
  // with no rationale is a no-op tilt — suppress rather than show noise.
  if (deltaBear === null && !rationale) return null;
  if (deltaBear !== null && Math.abs(deltaBear) < 0.05 && !rationale) return null;

  // "+5pp" / "−3pp" on the bear weight — direction-aware, no false precision.
  // The backend `rationale` already restates the magnitude in prose, so the
  // chip carries the number and the body carries the reasoning — no double.
  const deltaTxt =
    deltaBear !== null
      ? `${deltaBear >= 0 ? "+" : "−"}${Math.abs(deltaBear).toFixed(deltaBear % 1 === 0 ? 0 : 1)}pp`
      : null;

  // Body sentence: prefer the analyst's authored rationale verbatim (it is a
  // complete plain-English read incl. the regime + sector beta + signals).
  // When the rationale is absent, synthesize a minimal sentence from the delta.
  const direction = deltaBear !== null && deltaBear < 0 ? "lowered" : "raised";
  const bodyText =
    rationale ||
    (deltaTxt
      ? `The current regime ${direction} the bear scenario by ${deltaTxt
          .replace("+", "")
          .replace("−", "")}.`
      : "");

  return (
    <div
      role="note"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 4,
        padding: "9px 12px",
        background: "var(--tone-info-bg)",
        border: "1px solid var(--tone-info-border)",
        borderRadius: 10,
      }}
    >
      <div
        style={{
          ...TYPE.microLabel,
          color: "var(--tone-info)",
          display: "flex",
          alignItems: "center",
          gap: 6,
        }}
      >
        <span aria-hidden="true">◴</span>
        Macro regime adjustment
        {deltaTxt && (
          <span
            className="rd-num"
            style={{
              ...TYPE.numeric,
              fontWeight: 700,
              color: "var(--text)",
              letterSpacing: 0,
              textTransform: "none",
            }}
          >
            bear {deltaTxt}
          </span>
        )}
      </div>
      {bodyText && <div style={{ ...TYPE.body }}>{bodyText}</div>}
      <div style={{ ...TYPE.caption }}>
        The bull / base / bear odds below already reflect this — it explains how
        the regime moved the weights, it isn&apos;t a recommendation.
      </div>
    </div>
  );
}
