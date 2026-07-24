"use client";

/**
 * VerdictTrustLine — M2.3 trust surfacing.
 *
 * Surfaces Dawo's PER-SYMBOL track record on the verdict ("Dawo's NVDA calls:
 * 7 of 9 right") — the one trust signal a general-purpose LLM structurally
 * cannot fake. Expander reveals hit rate / reached-target / median return /
 * beat-S&P, scored against the published calibration methodology.
 *
 * Honest empty state (S3): a young feed has no matured per-symbol calls yet
 * (predictions must age to their horizon before scoring), so instead of a dead
 * "building" line — or, worse, a fabricated hit-rate — the empty state anchors
 * trust on the PROCESS: a link to the public /methodology record, where the
 * sealed, leak-proof forward ledger (E1) lives. No per-card network fetch is
 * added for this (the feed can mount ~50 of these), so it's a plain link.
 *
 * Color is allowed here — the hit-rate is a genuine quality signal (good /
 * caution / bad), consistent with the design system's "color for real signal".
 */

import React, { useEffect, useState } from "react";
import { symbolTrackRecord, type SymbolTrackRecord } from "@/lib/client";

function pct(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${Math.round(v * 100)}%`;
}
function signedPct(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const p = v * 100;
  return `${p >= 0 ? "+" : ""}${p.toFixed(0)}%`;
}

export function VerdictTrustLine({ symbol }: { symbol: string }) {
  const [tr, setTr] = useState<SymbolTrackRecord | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    if (!symbol || symbol === "???") { setTr(null); return; }
    symbolTrackRecord(symbol)
      .then((r) => { if (!cancelled) setTr(r); })
      .catch(() => { if (!cancelled) setTr(null); });
    return () => { cancelled = true; };
  }, [symbol]);

  if (!tr) return null;
  const n = tr.evaluated_count ?? 0;
  const hr = tr.hit_rate;

  // Honest empty state (S3) — no matured calls on this name yet, so anchor
  // trust on the public process rather than a number that doesn't exist.
  if (!n || hr == null) {
    return (
      <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 6 }}>
        No scored {symbol} calls yet ·{" "}
        <a
          href="/methodology"
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: "var(--text-2)", textDecoration: "underline" }}
          title="Every Dawo call is sealed before the outcome exists and scored publicly"
        >
          how Dawo is scored →
        </a>
      </div>
    );
  }

  const color = hr >= 0.6 ? "var(--tone-good)" : hr >= 0.4 ? "var(--tone-warn)" : "var(--tone-bad)";
  const hits = tr.hits ?? Math.round(hr * n);

  return (
    <div style={{ marginBottom: 6 }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        style={{
          display: "inline-flex", alignItems: "center", gap: 6,
          background: "transparent", border: "none", padding: 0, cursor: "pointer",
          fontFamily: "inherit", fontSize: "0.72rem", color: "var(--text-2)",
        }}
        title="How Dawo's past calls on this stock have actually played out"
      >
        <span>Dawo&apos;s {symbol} calls:</span>
        <strong className="rd-num" style={{ color }}>{hits} of {n} right</strong>
        <span style={{ color: "var(--muted)" }}>(<span className="rd-num">{pct(hr)}</span> · {open ? "hide" : "details"})</span>
      </button>
      {open && (
        <div style={{
          marginTop: 4, padding: "6px 9px",
          background: "var(--card2, var(--surface))",
          border: "1px solid var(--border-soft, var(--border))",
          borderRadius: 6, fontSize: "0.68rem", color: "var(--text-2)",
          display: "flex", flexWrap: "wrap", gap: 12, lineHeight: 1.5,
        }}>
          <span>Hit rate <strong className="rd-num" style={{ color }}>{pct(hr)}</strong></span>
          {tr.reached_target_rate != null && <span>Reached target <strong className="rd-num">{pct(tr.reached_target_rate)}</strong></span>}
          {tr.median_return != null && <span>Median return <strong className="rd-num">{signedPct(tr.median_return)}</strong></span>}
          {tr.beat_sp_rate != null && <span>Beat S&amp;P <strong className="rd-num">{pct(tr.beat_sp_rate)}</strong></span>}
          <span style={{ color: "var(--muted)" }}>~12-month calls, scored vs the published methodology</span>
        </div>
      )}
    </div>
  );
}
