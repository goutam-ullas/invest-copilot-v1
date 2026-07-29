"use client";

/**
 * TrackAlongTeaser — the public, show-don't-hide preview of the Pro replication surface (design §2.2 teaser
 * rule). A legible, blurred glimpse of what Pro contains — live pod weights, the monthly rebalance diffs with
 * reasoning, and the retail ETF-proxy kit — with a CTA. Never a dead "Pro only" wall.
 *
 * Public trust is free (the sealed record + methodology). Replication is paid. This card sits on the free
 * side and advertises the paid side honestly: what you get, and what it is NOT (never a buy recommendation).
 */

import React from "react";
import Link from "next/link";
import { LabelChip } from "./labels";

const card: React.CSSProperties = {
  padding: "22px 24px", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
};

// A blurred, illustrative preview (not live data) of the paid position table.
const PREVIEW_ROWS = [
  ["DBMF", "12.0%", "Managed futures / trend"],
  ["LRGF", "12.0%", "Equity factor tilt"],
  ["MNA", "12.0%", "Merger arb"],
  ["GLDM", "10.0%", "Gold"],
  ["GOVT", "10.0%", "Rates / duration"],
];

export function TrackAlongTeaser() {
  return (
    <section style={{ ...card, marginTop: 20 }}>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 6 }}>
        <h2 style={{ fontSize: "1.05rem", fontWeight: 800, margin: 0 }}>Follow along — the replication kit</h2>
        <LabelChip label="PRO" tone="accent" />
      </div>
      <p style={{ margin: "0 0 16px", fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.6 }}>
        The record above is free — enough to <strong>trust</strong> it. Pro is what you need to{" "}
        <strong>replicate</strong> it: the model&apos;s current target weights per pod, every monthly rebalance
        diff <em>with the reasoning</em>, rebalance alerts, and a retail ETF-proxy portfolio you can approximate
        in your own brokerage — with the fidelity gap honestly disclosed. It is the model&apos;s state, published
        identically to everyone — never a recommendation to buy.
      </p>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14, marginBottom: 18 }}>
        {[
          { t: "Live pod weights", d: "Current target weights for each of ~15 sealed pods + the retail proxy." },
          { t: "Rebalance diffs + why", d: "Every monthly change — added / trimmed / removed — with a short reasoning note." },
          { t: "Retail ETF-proxy kit", d: "A ~12-ticker long-only approximation sized for a small account, fidelity-disclosed." },
        ].map((f) => (
          <div key={f.t} style={{ padding: "12px 14px", background: "var(--card2)", border: "1px solid var(--border-soft)", borderRadius: 8 }}>
            <div style={{ fontWeight: 700, fontSize: "0.84rem", marginBottom: 4 }}>{f.t}</div>
            <div style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.5 }}>{f.d}</div>
          </div>
        ))}
      </div>

      {/* Blurred locked preview of the position table. */}
      <div style={{ position: "relative", borderRadius: 10, overflow: "hidden", border: "1px solid var(--border-soft)" }}>
        <div style={{ filter: "blur(4px)", opacity: 0.55, pointerEvents: "none", padding: "14px 16px" }} aria-hidden>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
            <thead>
              <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                <th style={{ padding: "4px 8px 4px 0" }}>ETF</th>
                <th style={{ padding: "4px 8px" }}>Weight</th>
                <th style={{ padding: "4px 0 4px 8px" }}>Sleeve</th>
              </tr>
            </thead>
            <tbody>
              {PREVIEW_ROWS.map((r) => (
                <tr key={r[0]} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ padding: "6px 8px 6px 0", fontWeight: 700 }}>{r[0]}</td>
                  <td style={{ padding: "6px 8px" }}>{r[1]}</td>
                  <td style={{ padding: "6px 0 6px 8px", color: "var(--muted)" }}>{r[2]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div style={{
          position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center",
          justifyContent: "center", gap: 10, background: "var(--scrim)", textAlign: "center", padding: 16,
        }}>
          <div style={{ fontSize: "0.86rem", fontWeight: 700, color: "var(--text)" }}>
            Current weights + rebalance reasoning + proxy kit
          </div>
          <Link href="/pricing" style={{
            padding: "8px 18px", borderRadius: 8, background: "var(--accent, #1A8FD4)", color: "#fff",
            fontSize: "0.82rem", fontWeight: 700, textDecoration: "none",
          }}>
            Unlock with Pro
          </Link>
        </div>
      </div>

      <p style={{ margin: "14px 0 0", fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.5 }}>
        No performance is claimed on the paid surface until the ledger matures — you get the current book, the
        proxy, and the reasoning. Research, not advice; Dawo never trades or moves money.
      </p>
    </section>
  );
}
