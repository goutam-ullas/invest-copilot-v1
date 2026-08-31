"use client";

/**
 * YourConvictions — the visible conviction RECORD on the Brief (ACC M1.A).
 *
 * The capture form (ConvictionCapture) writes a conviction; this is where the
 * user SEES it accumulate. It orchestrates ConvictionCapture so the Brief is
 * stateful:
 *
 *   • No call yet on this symbol → render the bare "So — what's your call?"
 *     capture form (ConvictionCapture, unchanged).
 *   • Already has a call → LEAD with the latest call ("Your call: HOLD — '…' ·
 *     3d ago", + revisit condition + resolved outcome when present), with a
 *     quiet "Update your call" affordance that re-reveals the capture form
 *     (re-authoring appends a NEW row — the record accumulates, that's the
 *     point). Below, an expandable "Your calls on {SYM}" (N) history.
 *   • After a successful capture → re-fetch so the new call appears immediately.
 *
 * This is the USER's authored record — research, not advice. It is NOT
 * ConvictionTimeline (that's DAWO's verdict history); the visual style is
 * mirrored, the data + meaning are the user's own.
 *
 * Self-fetches GET /engines/thesis/examined-conviction/{symbol}. Renders the
 * capture form regardless (so a fetch failure still lets the user author);
 * the "lead with the latest" record only appears once a call exists.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ConvictionPayback } from "./ConvictionPayback";
import { getExaminedConvictions } from "@/lib/client";
import type { ExaminedConvictionRow } from "@/lib/types";
import type { ExaminedConviction } from "@/lib/types";
import { ConvictionCapture } from "./ConvictionCapture";

const ACTION_LABEL: Record<string, string> = {
  hold: "HOLD",
  add: "ADD",
  trim: "TRIM",
  exit: "EXIT",
};

// Resolved-outcome → a calm, plain-English chip (Phase 2 fills these; today
// they're almost always null/open, so the chip stays hidden).
const OUTCOME_LABEL: Record<string, string> = {
  held_correct: "Held — in line with your condition",
  condition_fired: "Your revisit condition fired",
  reversed_early: "Reversed before your condition",
};

function relativeDate(ts: string): string {
  try {
    const d = new Date(ts.includes("T") ? ts : ts.replace(" ", "T") + "Z");
    if (Number.isNaN(d.getTime())) return ts.slice(0, 10);
    const diffMs = Date.now() - d.getTime();
    const day = 86_400_000;
    if (diffMs < 0) return "just now";
    if (diffMs < 60_000) return "just now";
    if (diffMs < 3_600_000) {
      const m = Math.floor(diffMs / 60_000);
      return `${m}m ago`;
    }
    if (diffMs < day) {
      const h = Math.floor(diffMs / 3_600_000);
      return `${h}h ago`;
    }
    if (diffMs < 7 * day) {
      const dd = Math.floor(diffMs / day);
      return `${dd}d ago`;
    }
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  } catch {
    return ts.slice(0, 10);
  }
}

function actionTone(action: string): string {
  if (action === "add" || action === "hold") return "var(--tone-good, #4ade80)";
  if (action === "exit" || action === "trim") return "var(--tone-bad, #f87171)";
  return "var(--text)";
}

export function YourConvictions({
  symbol,
  triggerProvenance = "pull",
  groundedSignals = 0,
  region = "us",
  captureMode = "held",
}: {
  symbol: string;
  triggerProvenance?: ExaminedConviction["trigger_provenance"];
  groundedSignals?: number;
  region?: string;
  /** Pass-through to ConvictionCapture. "candidate" for a non-held research
   *  idea (C1); "held" (default) preserves the existing ACC capture. */
  captureMode?: "held" | "candidate";
}) {
  const [rows, setRows] = useState<ExaminedConvictionRow[] | null>(null);
  const [loaded, setLoaded] = useState(false);
  // When the user already has a call, the capture form is hidden until they
  // explicitly choose to "Update your call". When there's no call yet, the
  // form is the primary affordance (shown immediately).
  const [editing, setEditing] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  // Focus pulse — set when something elsewhere ("Make this your call →" on a
  // what-if reprice) asks us to surface the capture. Auto-clears ~3s later.
  const [focusPulse, setFocusPulse] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await getExaminedConvictions(symbol);
      if (res?.ok && Array.isArray(res.convictions)) {
        setRows(res.convictions);
      } else {
        setRows([]);
      }
    } catch {
      setRows([]);
    } finally {
      setLoaded(true);
    }
  }, [symbol]);

  useEffect(() => {
    let alive = true;
    setRows(null);
    setLoaded(false);
    setEditing(false);
    setHistoryOpen(false);
    getExaminedConvictions(symbol)
      .then((res) => {
        if (!alive) return;
        setRows(res?.ok && Array.isArray(res.convictions) ? res.convictions : []);
      })
      .catch(() => {
        if (alive) setRows([]);
      })
      .finally(() => {
        if (alive) setLoaded(true);
      });
    return () => {
      alive = false;
    };
  }, [symbol]);

  // After a successful capture: re-fetch so the new call leads immediately,
  // then drop back out of edit mode to the record view.
  const handleSaved = useCallback(() => {
    setEditing(false);
    void refresh();
  }, [refresh]);

  // Batch 1 (hero ⇄ Lab sync) — when a conviction is committed ANYWHERE for this
  // symbol (e.g. the Idea Lab's "Record your call" capture, or another mounted
  // YourConvictions instance), re-fetch so this instance's record updates without
  // a reload. ConvictionCapture broadcasts `dawo-conviction-committed` on a
  // successful commit; `refresh()` only re-fetches (it never re-dispatches the
  // event), so there's no refresh loop. Same-instance commits also fire this and
  // re-fetch via the broadcast — harmless and idempotent alongside handleSaved.
  useEffect(() => {
    const onCommitted = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail?.symbol === symbol) void refresh();
    };
    window.addEventListener("dawo-conviction-committed", onCommitted);
    return () => window.removeEventListener("dawo-conviction-committed", onCommitted);
  }, [symbol, refresh]);

  // "Make this your call →" (CTA plan 3a) — after a what-if reprice on this
  // symbol's open Brief, the WhatIfResultCard dispatches `dawo-conviction-focus`
  // to surface the capture. Reuses the same window event-bus pattern as the
  // commit broadcast above. We scroll the capture into view, open the form when
  // a prior call exists (so "Update your call" is one step), and pulse a
  // highlight. No-op when this instance isn't mounted (Brief not open).
  useEffect(() => {
    const onFocus = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail?.symbol !== symbol) return;
      setEditing(true);
      setFocusPulse(true);
      // Defer the scroll a frame so the form has mounted before we center it.
      requestAnimationFrame(() => {
        rootRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      window.setTimeout(() => setFocusPulse(false), 3000);
    };
    window.addEventListener("dawo-conviction-focus", onFocus);
    return () => window.removeEventListener("dawo-conviction-focus", onFocus);
  }, [symbol]);

  const hasCalls = !!rows && rows.length > 0;
  const latest = hasCalls ? rows![0] : null;

  // Until the first fetch resolves we render the capture form alone (no flash
  // of an empty record); once loaded, the record leads when a call exists.
  const showCaptureForm = !loaded || !hasCalls || editing;

  return (
    <div
      ref={rootRef}
      data-conviction-capture={symbol}
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 10,
        // Focus pulse from "Make this your call →" — a calm neutral ring +
        // tint that auto-clears, matching the app's neutral-highlight language.
        borderRadius: 12,
        padding: focusPulse ? 10 : 0,
        margin: focusPulse ? -10 : 0,
        background: focusPulse ? "var(--accent-bg, rgba(26,143,212,0.08))" : "transparent",
        boxShadow: focusPulse ? "0 0 0 1px var(--accent-border, rgba(26,143,212,0.35))" : "none",
        transition: "background 0.3s ease, box-shadow 0.3s ease, padding 0.3s ease, margin 0.3s ease",
      }}
    >
      {/* Lead with the user's latest call — their record, on the record. */}
      {loaded && latest && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 8,
            padding: "12px 14px",
            background: "var(--card)",
            border: "1px solid var(--border-strong, var(--border))",
            borderRadius: 12,
          }}
        >
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
            <span
              className="rd-sechead"
              style={{
                fontSize: "0.62rem",
                fontWeight: 700,
                letterSpacing: "0.06em",
                textTransform: "uppercase",
                color: "var(--muted)",
              }}
            >
              Your call
            </span>
            <span style={{ fontSize: "0.74rem", color: "var(--muted)", marginLeft: "auto" }}>
              {relativeDate(latest.created_at)}
            </span>
          </div>

          <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
            <span
              className="rd-display"
              style={{ fontSize: "0.95rem", fontWeight: 700, color: actionTone(latest.stance_action) }}
            >
              {ACTION_LABEL[latest.stance_action] || latest.stance_action.toUpperCase()}
            </span>
            <span style={{ fontSize: "0.86rem", color: "var(--text)", lineHeight: 1.5, minWidth: 0 }}>
              — &ldquo;{latest.reason}&rdquo;
            </span>
          </div>

          {latest.revisit_condition && (
            <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.5 }}>
              Revisit: {latest.revisit_condition}
              {latest.revisit_by ? ` · by ${latest.revisit_by}` : ""}
            </div>
          )}

          {latest.resolved_outcome && OUTCOME_LABEL[latest.resolved_outcome] && (
            <div
              style={{
                display: "inline-flex",
                alignSelf: "flex-start",
                alignItems: "center",
                gap: 6,
                fontSize: "0.72rem",
                fontWeight: 600,
                color: "var(--text-2)",
                background: "var(--card2)",
                border: "1px solid var(--border)",
                borderRadius: 999,
                padding: "3px 10px",
              }}
            >
              {OUTCOME_LABEL[latest.resolved_outcome]}
            </div>
          )}

          <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap", marginTop: 2 }}>
            {!editing && (
              <button
                type="button"
                onClick={() => setEditing(true)}
                style={{
                  background: "none",
                  border: "none",
                  padding: 0,
                  fontSize: "0.78rem",
                  fontWeight: 600,
                  color: "var(--accent-text, var(--accent))",
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                Update your call
              </button>
            )}
            {rows && rows.length > 1 && (
              <button
                type="button"
                onClick={() => setHistoryOpen((v) => !v)}
                style={{
                  background: "none",
                  border: "none",
                  padding: 0,
                  fontSize: "0.78rem",
                  fontWeight: 500,
                  color: "var(--text-2)",
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                {historyOpen ? "Hide history ▴" : `Your calls on ${symbol} (${rows.length}) ›`}
              </button>
            )}
          </div>

          {/* Expandable history — every call, newest first (the accumulating
              record). The latest is already shown above, so the rail starts at
              the second entry. */}
          {historyOpen && rows && rows.length > 1 && (
            <div style={{ display: "flex", flexDirection: "column", marginTop: 4 }}>
              {rows.slice(1).map((r, i) => {
                const isLast = i === rows.length - 2;
                return (
                  <div key={String(r.id) + i} style={{ display: "flex", gap: 10, minHeight: 40 }}>
                    {/* Rail: dot + connecting line (mirrors ConvictionTimeline's
                        visual pattern — the data is the USER's, not Dawo's). */}
                    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 10 }}>
                      <span
                        style={{
                          width: 8,
                          height: 8,
                          borderRadius: "50%",
                          background: actionTone(r.stance_action),
                          marginTop: 5,
                          flexShrink: 0,
                        }}
                      />
                      {!isLast && (
                        <span style={{ flex: 1, width: 2, background: "var(--border)", marginTop: 2 }} />
                      )}
                    </div>
                    <div style={{ paddingBottom: 10, minWidth: 0, flex: 1 }}>
                      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
                        <span
                          style={{
                            fontSize: "0.78rem",
                            fontWeight: 700,
                            color: actionTone(r.stance_action),
                          }}
                        >
                          {ACTION_LABEL[r.stance_action] || r.stance_action.toUpperCase()}
                        </span>
                        <span style={{ fontSize: "0.74rem", color: "var(--muted)", marginLeft: "auto" }}>
                          {relativeDate(r.created_at)}
                        </span>
                      </div>
                      <div style={{ fontSize: "0.8rem", color: "var(--text-2)", lineHeight: 1.5, marginTop: 1 }}>
                        &ldquo;{r.reason}&rdquo;
                      </div>
                      {r.revisit_condition && (
                        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 1 }}>
                          Revisit: {r.revisit_condition}
                          {r.revisit_by ? ` · by ${r.revisit_by}` : ""}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* What you said last time, and what has changed about the reasons YOU
          gave — above the form, because the point of the record is to inform
          the next call rather than to sit in a history nobody opens. */}
      <ConvictionPayback symbol={symbol} />

      {/* The capture form. Primary affordance when there's no call yet; an
          opt-in "update" surface once a record exists. Its own internal
          confirmation state shows "Logged — …"; handleSaved re-fetches so the
          new call leads the record above. */}
      {showCaptureForm && (
        <ConvictionCapture
          key={editing ? `edit-${symbol}` : symbol}
          symbol={symbol}
          triggerProvenance={triggerProvenance}
          groundedSignals={groundedSignals}
          region={region}
          mode={captureMode}
          onSaved={handleSaved}
        />
      )}
    </div>
  );
}
