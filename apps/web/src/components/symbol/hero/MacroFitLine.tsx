"use client";

import React, { useEffect, useState } from "react";
import { getMacroFit } from "@/lib/client";
import type { MacroFit } from "@/lib/types";

// Tone per label — a regime READ, not an instruction:
//   tailwind = good · headwind = warn · neutral = muted.
const LABEL_TONE: Record<MacroFit["label"], string> = {
  tailwind: "var(--tone-good, #22c55e)",
  headwind: "var(--tone-warn, #f59e0b)",
  neutral: "var(--muted, #9ca3af)",
};

/**
 * Track A3 — the per-symbol "macro fit" line on the Brief.
 *
 * A subtle, research-framed one-liner reading how the current regime sits
 * against this stock (regime + sector-in-regime 0c outcome + house view). The
 * grounded detail sits behind an expand toggle / tooltip as a secondary line.
 *
 * Lazy/guarded fetch on the active symbol; renders nothing on miss
 * (no sector / no substrate → API 404 → null). Caller gates on the redesign
 * flag, so flag-off = not rendered at all.
 */
export function MacroFitLine({ symbol, region = "us" }: { symbol: string; region?: string }) {
  const [fit, setFit] = useState<MacroFit | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    setFit(null);
    setOpen(false);
    if (!symbol) return;
    (async () => {
      try {
        const res = await getMacroFit(symbol, region);
        if (alive) setFit(res);
      } catch {
        if (alive) setFit(null);
      }
    })();
    return () => {
      alive = false;
    };
  }, [symbol, region]);

  if (!fit) return null;

  const tone = LABEL_TONE[fit.label] || "var(--muted)";

  return (
    <div style={{ marginTop: 6 }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        title={fit.detail}
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 7,
          background: "transparent",
          border: "none",
          padding: 0,
          cursor: "pointer",
          fontFamily: "inherit",
          fontSize: "0.72rem",
          color: "var(--text-2)",
          textAlign: "left",
        }}
      >
        <span
          aria-hidden
          style={{
            width: 7,
            height: 7,
            borderRadius: "50%",
            background: tone,
            flex: "0 0 auto",
          }}
        />
        <span>
          <strong style={{ color: "var(--text)", fontWeight: 600 }}>{fit.headline}</strong>
          {fit.sector ? <span style={{ color: "var(--muted)" }}> · {fit.sector}</span> : null}
        </span>
        <span style={{ color: "var(--muted)" }}>({open ? "hide" : "why"})</span>
      </button>
      {open && (
        <div
          style={{
            marginTop: 4,
            padding: "6px 10px",
            background: "var(--card2, var(--surface))",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 6,
            fontSize: "0.68rem",
            color: "var(--text-2)",
            lineHeight: 1.5,
            maxWidth: 440,
          }}
        >
          {fit.detail}
        </div>
      )}
    </div>
  );
}
