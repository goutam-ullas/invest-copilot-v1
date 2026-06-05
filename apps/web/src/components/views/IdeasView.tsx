"use client";

import React, { useState, useEffect } from "react";
import { opportunities } from "@/lib/client";

type Props = {
  onOpenSymbol: (symbol: string) => void;
};

export function IdeasView({ onOpenSymbol }: Props) {
  const [ideas, setIdeas] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r: any) => {
        if (!cancelled) setIdeas(r?.opportunities || []);
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div style={{ padding: 20, color: "var(--muted)" }}>Loading ideas...</div>;
  if (ideas.length === 0) return <div style={{ padding: 20, color: "var(--muted)" }}>No ideas yet. Ask Dawo to screen for opportunities.</div>;

  return (
    <div style={{ padding: "0 16px" }}>
      <div style={{ fontSize: "0.68rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", padding: "12px 0 8px" }}>
        Top Ideas · {ideas.length} ranked by upside
      </div>
      {ideas.map((idea: any) => {
        const sym = idea.symbol;
        const view = idea.view || idea.analyst_view;
        const conviction = idea.conviction ?? idea.conviction_score;
        const upside = idea.upside_pct;
        const note = idea.channel_reason || idea.why_now || idea.summary || "";
        const name = idea.name;
        const viewColor = view === "POSITIVE" ? "var(--tone-good)" : view === "NEGATIVE" ? "var(--tone-bad)" : "var(--muted)";

        return (
          <div
            key={sym}
            onClick={() => onOpenSymbol(sym)}
            style={{
              display: "flex", alignItems: "center", gap: 10, padding: "8px 0",
              borderBottom: "1px solid var(--border-soft, var(--border))",
              cursor: "pointer", transition: "background 0.1s",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.05))"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
          >
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontWeight: 700, fontSize: "0.84rem", color: "var(--text)" }}>{sym}</span>
                {name && <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{name}</span>}
              </div>
              {note && <div style={{ fontSize: "0.72rem", color: "var(--text-2)", marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{note}</div>}
            </div>
            <div style={{ textAlign: "right", flexShrink: 0, display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 2 }}>
              {upside != null && (
                <span style={{ fontSize: "0.78rem", fontWeight: 700, fontVariantNumeric: "tabular-nums", color: upside >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                  {upside >= 0 ? "+" : ""}{typeof upside === "number" ? upside.toFixed(0) : upside}%
                </span>
              )}
              <span style={{ fontSize: "0.62rem", fontWeight: 600, color: viewColor, textTransform: "uppercase" }}>
                {view} {conviction != null && `· ${conviction}%`}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
