"use client";

import { useState } from "react";
import { SourcesIndependencePanel } from "@/components/symbol/shared/SourcesIndependencePanel";
import type { ChatSources } from "@/lib/chat-types";

/**
 * Collapsible "Sources" trail under a chat answer — the verdict-backed evidence
 * (filing excerpts + EDGAR links, consensus datapoints, news) for the symbols
 * the answer is about, so the user can check what the claims rest on. Reuses the
 * research card's SourcesIndependencePanel (one per symbol).
 */
export function ChatSourcesPanel({ sources }: { sources: ChatSources }) {
  const [open, setOpen] = useState(false);
  const syms = (sources?.symbols || []).filter((s) => sources.by_symbol?.[s]?.evidence_buckets?.total);
  if (!syms.length) return null;
  const total = syms.reduce((n, s) => n + (sources.by_symbol[s]?.evidence_buckets?.total || 0), 0);
  if (!total) return null;

  return (
    <div style={{ marginTop: 8, borderTop: "1px solid var(--border)", paddingTop: 8 }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        style={{
          display: "inline-flex", alignItems: "center", gap: 6,
          background: "transparent", border: "none", cursor: "pointer",
          color: "var(--text-2, var(--muted))", fontSize: "0.72rem", fontWeight: 600,
          padding: 0, fontFamily: "inherit",
        }}
        aria-expanded={open}
      >
        <span style={{ fontSize: "0.7rem" }}>{open ? "▾" : "▸"}</span>
        Sources ({total}) — what backs this
      </button>
      {open && (
        <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 12 }}>
          {syms.map((sym) => {
            const bs = sources.by_symbol[sym];
            return (
              <div key={sym}>
                <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text)", marginBottom: 4 }}>
                  {sym}
                  {bs?.verdict_run_ts ? (
                    <span style={{ fontWeight: 400, color: "var(--muted)" }}>
                      {" · verdict "}{String(bs.verdict_run_ts).slice(0, 10)}
                    </span>
                  ) : null}
                </div>
                <SourcesIndependencePanel buckets={bs.evidence_buckets} embedded />
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
