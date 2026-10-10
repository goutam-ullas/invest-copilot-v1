"use client";

import { useState } from "react";
import { SourcesIndependencePanel } from "@/components/symbol/shared/SourcesIndependencePanel";
import type { ChatSources } from "@/lib/chat-types";

/**
 * Collapsible "Sources" trail under a chat answer — the verdict-backed evidence
 * (filing excerpts + EDGAR links, consensus datapoints, news) for the symbols
 * the answer is about, so the user can check what the claims rest on. Reuses the
 * research card's SourcesIndependencePanel (one per symbol). When the answer
 * contains precise figures Dawo can't ground in that evidence (P1.3), a subtle
 * footer notes how many came from general knowledge.
 */
export function ChatSourcesPanel({ sources }: { sources: ChatSources }) {
  const syms = (sources?.symbols || []).filter((s) => sources.by_symbol?.[s]?.evidence_buckets?.total);
  const total = syms.reduce((n, s) => n + (sources.by_symbol[s]?.evidence_buckets?.total || 0), 0);
  const ungroundedCt = sources?.ungrounded_figure_count || 0;
  const [open, setOpen] = useState(total > 0 && total <= 3);
  if (!total && ungroundedCt <= 0) return null;

  return (
    <div style={{ marginTop: 8, borderTop: "1px solid var(--border)", paddingTop: 8 }}>
      {total > 0 && (
        <>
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
            Evidence checked · {total} source{total === 1 ? "" : "s"}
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
        </>
      )}
      {ungroundedCt > 0 ? (
        <div
          style={{
            marginTop: total > 0 ? 8 : 0,
            display: "flex", alignItems: "flex-start", gap: 6,
            fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.4,
          }}
        >
          <span aria-hidden style={{ flexShrink: 0 }}>ⓘ</span>
          <span>
            {ungroundedCt === 1
              ? "1 figure here comes"
              : `${ungroundedCt} figures here come`}{" "}
            from general knowledge, not Dawo&apos;s data — worth verifying independently.
          </span>
        </div>
      ) : null}
    </div>
  );
}
