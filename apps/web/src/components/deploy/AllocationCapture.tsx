"use client";

/**
 * AllocationCapture — Track B, section 4: the capture (the wedge — the whole
 * point). A BATCH conviction: one "because →" reason authored across the N
 * names in the plan, recorded via `recordAllocationConviction` (one authoring
 * act → N examined_conviction rows that share a batch_id and count toward ACC).
 *
 * Mirrors the single-symbol ConvictionCapture form's look + validation
 * (required reason, optional revisit) but wires to the allocation endpoint, and
 * shows the names entering the held-name loop on success.
 *
 * Research-not-advice: Dawo supplied the macro case + the names; the USER
 * authors the call. No "buy"/"you should" imperatives anywhere in the copy.
 */

import React, { useState } from "react";
import { recordAllocationConviction } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import type { AllocationConvictionBody } from "@/lib/types";

const REVISIT_TEMPLATE = "revisit at the next earnings round, or if the regime read flips";

export type AllocationCaptureItem = { symbol: string; pct: number };

export function AllocationCapture({
  items,
  amountUsd,
  region = "us",
  onSaved,
}: {
  /** The plan's names + their plan weights (pct_of_plan). */
  items: AllocationCaptureItem[];
  amountUsd?: number | null;
  region?: string;
  onSaved?: (batchId?: string) => void;
}) {
  const [reason, setReason] = useState("");
  const [showRevisit, setShowRevisit] = useState(false);
  const [revisitCondition, setRevisitCondition] = useState("");
  const [revisitBy, setRevisitBy] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [saved, setSaved] = useState<{ count: number; symbols: string[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cleanItems = (items || [])
    .map((it) => ({ symbol: (it.symbol || "").toUpperCase().trim(), pct: Number(it.pct) || 0 }))
    .filter((it) => it.symbol);

  const canSubmit = reason.trim().length > 0 && cleanItems.length > 0 && !submitting;

  const handleSubmit = async () => {
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      const body: AllocationConvictionBody = {
        items: cleanItems,
        reason: reason.trim(),
        region,
      };
      if (amountUsd && amountUsd > 0) body.amount_usd = amountUsd;
      const rc = revisitCondition.trim();
      const rb = revisitBy.trim();
      if (rc) body.revisit_condition = rc;
      if (rb) body.revisit_by = rb;

      const res = await recordAllocationConviction(body);
      if (res?.ok) {
        const symbols = res.symbols || cleanItems.map((i) => i.symbol);
        setSaved({ count: res.count ?? symbols.length, symbols });
        trackEvent("allocation_conviction_committed", {
          symbol_count: symbols.length,
          has_revisit: !!rc,
          amount_usd: amountUsd || 0,
          source: "deploy_surface",
        });
        if (onSaved) {
          setTimeout(() => onSaved(res.batch_id), 1200);
        }
      } else {
        setError(res?.error || "Could not save — try again.");
      }
    } catch {
      setError("Could not save — try again.");
    } finally {
      setSubmitting(false);
    }
  };

  // ── Captured state — the names now enter the held-name loop. ──
  if (saved) {
    return (
      <section
        aria-label="Allocation conviction recorded"
        style={{
          display: "flex",
          flexDirection: "column",
          gap: 10,
          padding: "18px 20px",
          background: "var(--tone-good-bg, var(--card2))",
          border: "1px solid var(--tone-good-border, var(--border))",
          borderRadius: 14,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="var(--tone-good)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <polyline points="20 6 9 17 4 12" />
          </svg>
          <div style={{ fontSize: "0.96rem", fontWeight: 700, color: "var(--text)" }}>
            Logged — your allocation call is on the record.
          </div>
        </div>
        <div style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.55 }}>
          {saved.count} {saved.count === 1 ? "name" : "names"} ({saved.symbols.join(", ")}) now enter your
          held-name loop. Dawo keeps the record and will tell you if the facts change.
        </div>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
          Reasoned, not reactive — that&apos;s the point. This is your conviction, not a Dawo recommendation.
        </div>
      </section>
    );
  }

  return (
    <section
      aria-label="Capture your allocation call"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 14,
        padding: "20px 22px",
        background: "var(--card)",
        border: "1px solid var(--border-strong, var(--border))",
        borderRadius: 14,
      }}
    >
      {/* Prompt — the decision belongs to the user. */}
      <div>
        <div className="rd-display" style={{ fontSize: "1.1rem", color: "var(--text)" }}>
          So — what&apos;s your call on this allocation?
        </div>
        <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 4, lineHeight: 1.55 }}>
          You&apos;ve seen the macro case and the names. Author the call — Dawo keeps the record and
          tells you if the facts change.
        </div>
      </div>

      {/* The names being committed — a compact ledger */}
      {cleanItems.length > 0 && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 7,
            padding: "10px 12px",
            background: "var(--card2)",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 10,
          }}
        >
          {cleanItems.map((it) => (
            <span
              key={it.symbol}
              style={{
                display: "inline-flex",
                alignItems: "baseline",
                gap: 5,
                fontSize: "0.8rem",
                color: "var(--text)",
                fontWeight: 600,
              }}
            >
              {it.symbol}
              <span className="rd-num" style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 500, fontVariantNumeric: "tabular-nums" }}>
                {it.pct.toFixed(it.pct >= 10 ? 0 : 1)}%
              </span>
            </span>
          ))}
        </div>
      )}

      {/* Required "because →" */}
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <label
          htmlFor="alloc-reason"
          className="rd-sechead"
          style={{ fontSize: "0.72rem", color: "var(--text-2)", fontWeight: 600 }}
        >
          because →
        </label>
        <textarea
          id="alloc-reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="Why is this the right way to deploy? Cite the macro read + what convinced you on these names."
          rows={3}
          style={{
            width: "100%",
            resize: "vertical",
            fontFamily: "inherit",
            fontSize: "0.86rem",
            lineHeight: 1.5,
            color: "var(--text)",
            background: "var(--input-bg, var(--card2))",
            border: "1px solid var(--border)",
            borderRadius: 8,
            padding: "10px 12px",
            boxSizing: "border-box",
          }}
        />

        {/* Optional revisit */}
        {showRevisit ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 2 }}>
            <label htmlFor="alloc-revisit" className="rd-sechead" style={{ fontSize: "0.72rem", color: "var(--text-2)", fontWeight: 600 }}>
              revisit when / unless
            </label>
            <input
              id="alloc-revisit"
              type="text"
              value={revisitCondition}
              onChange={(e) => setRevisitCondition(e.target.value)}
              placeholder={REVISIT_TEMPLATE}
              style={{
                width: "100%",
                fontFamily: "inherit",
                fontSize: "0.82rem",
                color: "var(--text)",
                background: "var(--input-bg, var(--card2))",
                border: "1px solid var(--border)",
                borderRadius: 8,
                padding: "8px 11px",
                boxSizing: "border-box",
              }}
            />
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <input
                type="text"
                value={revisitBy}
                onChange={(e) => setRevisitBy(e.target.value)}
                placeholder="by when? e.g. next earnings round"
                style={{
                  flex: "1 1 180px",
                  fontFamily: "inherit",
                  fontSize: "0.8rem",
                  color: "var(--text)",
                  background: "var(--input-bg, var(--card2))",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "7px 11px",
                  boxSizing: "border-box",
                }}
              />
              {!revisitCondition.trim() && (
                <button type="button" className="dawoChip" onClick={() => setRevisitCondition(REVISIT_TEMPLATE)}>
                  Use a template
                </button>
              )}
            </div>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setShowRevisit(true)}
            style={{
              alignSelf: "flex-start",
              background: "none",
              border: "none",
              padding: "2px 0",
              fontSize: "0.76rem",
              fontWeight: 500,
              color: "var(--accent-text, var(--accent))",
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            + Add a revisit condition (recommended)
          </button>
        )}

        {error && <div style={{ fontSize: "0.76rem", color: "var(--tone-bad)" }}>{error}</div>}

        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 10, marginTop: 4 }}>
          <button
            type="button"
            onClick={handleSubmit}
            disabled={!canSubmit}
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              gap: 6,
              flexShrink: 0,
              whiteSpace: "nowrap",
              background: canSubmit ? "var(--accent)" : "var(--card2)",
              color: canSubmit ? "#fff" : "var(--muted)",
              border: `1px solid ${canSubmit ? "var(--accent)" : "var(--border)"}`,
              borderRadius: 10,
              padding: "11px 22px",
              fontSize: "0.86rem",
              fontWeight: 600,
              cursor: canSubmit ? "pointer" : "default",
              fontFamily: "inherit",
            }}
          >
            {submitting ? "Logging…" : "Log my allocation call"}
          </button>
          <span style={{ fontSize: "0.72rem", color: "var(--muted)", flex: "1 1 200px", minWidth: 0 }}>
            This is your record, not advice — Dawo just keeps it and watches the facts.
          </span>
        </div>
      </div>
    </section>
  );
}
