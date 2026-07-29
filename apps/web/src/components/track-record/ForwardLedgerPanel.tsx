"use client";

/**
 * ForwardLedgerPanel — the sealed forward ledger, rendered publicly (E1).
 *
 * The point of this panel is the CLAIM STRUCTURE, not the numbers. Every other
 * accuracy surface on this page reports outcomes we scored after the fact. This
 * one shows predictions that were committed *before* the outcome existed, each
 * anchor carrying a SHA-256 digest over its sealed rows so a reader can
 * re-derive the record later and see that nothing moved.
 *
 * It therefore renders honestly at zero data: an anchor that hasn't reached its
 * horizon says "sealed — matures <date>" and no performance number is shown.
 * That empty state is the product, not a placeholder.
 */

import React, { useEffect, useState } from "react";
import { getForwardLedgerRecord, type ForwardLedgerRecord } from "@/lib/client";

const STATUS_TONE: Record<string, { label: string; bg: string; fg: string }> = {
  sealed: { label: "Sealed", bg: "var(--accent-bg)", fg: "var(--accent-text, #4ea1d3)" },
  matured: { label: "Matured", bg: "var(--tone-warn-bg)", fg: "var(--tone-warn)" },
  settled: { label: "Settled", bg: "var(--tone-good-bg)", fg: "var(--tone-good)" },
};

// The forward-vs-backtest honesty guard, surfaced as a chip. A "backtest" anchor was sealed after
// its outcome window and must never read as forward validation.
const PROV_TONE: Record<string, { label: string; bg: string; fg: string; border: string }> = {
  forward: { label: "Sealed forward", bg: "var(--accent-bg)", fg: "var(--accent-text, #4ea1d3)", border: "var(--accent-border)" },
  backtest: { label: "Backtest", bg: "var(--tone-warn-bg)", fg: "var(--tone-warn)", border: "var(--tone-warn-border)" },
  unverified: { label: "Unverified seal", bg: "var(--tone-warn-bg)", fg: "var(--tone-warn)", border: "var(--tone-warn-border)" },
};

function shortDigest(d: string | null): string {
  return d ? `${d.slice(0, 12)}…` : "—";
}

export function ForwardLedgerPanel() {
  const [rec, setRec] = useState<ForwardLedgerRecord | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getForwardLedgerRecord()
      .then((d) => { if (!cancelled) setRec(d); })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
  }, []);

  // Nothing sealed yet (or the record is unavailable) — say nothing rather than
  // render an empty scaffold that implies a record exists.
  // HONESTY GUARD (2): the live LLM record shows only current-LLM + deterministic arms; a dated-model
  // arm (gpt-4o backtest-consistency) is never presented as the live forward LLM pod.
  const arms = (rec?.arms ?? []).filter((a) => a.llm_provenance !== "llm_dated");
  if (failed || !rec || !rec.ok || arms.length === 0) return null;

  return (
    <section style={{ marginBottom: 36 }}>
      <div style={{
        padding: "22px 24px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
      }}>
        <h2 style={{ fontSize: "1.05rem", fontWeight: 800, margin: 0 }}>
          Sealed forward ledger
        </h2>
        <p style={{ marginTop: 8, marginBottom: 0, fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.6 }}>
          A separate, stricter record. On each anchor date we commit a full set of signal values for
          a fixed universe of {(rec.universe ?? "").replace(/_/g, " ")} names and publish a hash of them. The{" "}
          {rec.horizon_days}-day return does not exist yet at that moment, so no model — whatever its
          training cutoff — can have seen it. When an anchor matures we join the realized return and
          score it. Nothing is added, removed, or re-weighted in between.
        </p>

        {arms.map((arm) => (
          <div key={arm.model_version} style={{ marginTop: 22 }}>
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: 10 }}>
              <div style={{ fontSize: "0.9rem", fontWeight: 700 }}>{arm.reasoning_model}</div>
              <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
                {arm.total_sealed} sealed prediction{arm.total_sealed === 1 ? "" : "s"} ·{" "}
                <code style={{ fontSize: "0.72rem" }}>{arm.model_version}</code>
              </div>
            </div>

            {arm.performance?.ensemble_ic ? (
              <div style={{ marginTop: 10, fontSize: "0.84rem" }}>
                Ensemble rank IC{" "}
                <strong>{arm.performance.ensemble_ic.orth_to_qv?.toFixed(3) ?? "—"}</strong>{" "}
                <span style={{ color: "var(--muted)" }}>
                  (orthogonal to value + quality; raw {arm.performance.ensemble_ic.raw?.toFixed(3) ?? "—"})
                </span>
              </div>
            ) : (
              <div style={{ marginTop: 10, fontSize: "0.82rem", color: "var(--muted)" }}>
                {arm.performance_note}
              </div>
            )}

            <div style={{ marginTop: 12, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 520 }}>
                <thead>
                  <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                    <th style={{ padding: "6px 10px 6px 0", fontWeight: 600 }}>Anchor</th>
                    <th style={{ padding: "6px 10px", fontWeight: 600 }}>Sealed</th>
                    <th style={{ padding: "6px 10px", fontWeight: 600 }}>Matures</th>
                    <th style={{ padding: "6px 10px", fontWeight: 600 }}>Status</th>
                    <th style={{ padding: "6px 0 6px 10px", fontWeight: 600 }}>Commitment</th>
                  </tr>
                </thead>
                <tbody>
                  {arm.anchors.map((a) => {
                    const tone = STATUS_TONE[a.status] ?? STATUS_TONE.sealed;
                    return (
                      <tr key={a.anchor_date} style={{ borderTop: "1px solid var(--border-soft, rgba(255,255,255,0.06))" }}>
                        <td style={{ padding: "8px 10px 8px 0", fontWeight: 600 }}>{a.anchor_date}</td>
                        <td style={{ padding: "8px 10px", color: "var(--text-2, var(--text))" }}>
                          {a.sealed_predictions}
                          {a.settled > 0 && (
                            <span style={{ color: "var(--muted)" }}> · {a.settled} settled</span>
                          )}
                        </td>
                        <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{a.matures_on}</td>
                        <td style={{ padding: "8px 10px" }}>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 4, alignItems: "center" }}>
                            <span style={{
                              padding: "2px 8px", borderRadius: 999, fontSize: "0.68rem",
                              fontWeight: 700, background: tone.bg, color: tone.fg,
                            }}>
                              {tone.label}
                            </span>
                            {a.provenance && a.provenance !== "forward" && (() => {
                              const pt = PROV_TONE[a.provenance];
                              return (
                                <span title="Sealed after its outcome window — shown for transparency, never counted as forward validation."
                                  style={{
                                    padding: "2px 8px", borderRadius: 999, fontSize: "0.66rem",
                                    fontWeight: 700, background: pt.bg, color: pt.fg,
                                    border: `1px solid ${pt.border}`,
                                  }}>
                                  {pt.label}
                                </span>
                              );
                            })()}
                          </div>
                        </td>
                        <td style={{ padding: "8px 0 8px 10px" }}>
                          <code
                            title={a.commitment_digest ?? undefined}
                            style={{ fontSize: "0.72rem", color: "var(--muted)" }}
                          >
                            {shortDigest(a.commitment_digest)}
                          </code>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ))}

        {rec.methodology && (
          <details style={{ marginTop: 20 }}>
            <summary style={{ cursor: "pointer", fontSize: "0.84rem", fontWeight: 700 }}>
              What makes this checkable
            </summary>
            <ul style={{ margin: "10px 0 0", paddingLeft: 20, display: "flex", flexDirection: "column", gap: 6, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.6 }}>
              {Object.entries(rec.methodology).map(([k, v]) => (
                <li key={k}>
                  <strong>{k.replace(/_/g, " ")}</strong> — {v}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </section>
  );
}
