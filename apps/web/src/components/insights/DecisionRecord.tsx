"use client";

/**
 * The mirror — what you decided, and how it went.
 *
 * The customer asked for "an honest and objective bookkeeper of their own
 * investment decisions". Nobody serves that: a broker shows returns, not
 * judgement, and an adviser will never show you their last three calls were
 * wrong. It is the only station that compounds and the only one a competitor
 * cannot clone by copying a screen.
 *
 * It is also the easiest place here to do harm, because the obvious rendering
 * is a big percentage. "Right 100% of the time" off three decisions would be
 * the most confident thing on the screen and the least supported — exactly the
 * overconfidence the product exists to work against, and worse than showing
 * nothing because it carries Dawo's authority. So below the sample floor this
 * shows counts and says what would be needed, and the number simply is not
 * rendered.
 *
 * Unresolved is drawn as its own state rather than as a failure. A decision
 * you have not revisited is not a wrong one, and shading it that way would
 * make the record lie in the flattering direction for anyone who stopped
 * looking.
 */

import React from "react";
import { getDecisionRecord, type Decision, type DecisionRecord as Record_ } from "@/lib/client";

const STATE_TONE: Record<Decision["state"], { label: string; colour: string }> = {
  resolved: { label: "resolved", colour: "var(--tone-good)" },
  due: { label: "due a look", colour: "var(--tone-warn)" },
  open: { label: "open", colour: "var(--muted)" },
};

export function DecisionRecord({ onOpenSymbol }: { onOpenSymbol?: (s: string) => void }) {
  const [record, setRecord] = React.useState<Record_ | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    getDecisionRecord()
      .then((res) => !cancelled && res?.ok && setRecord(res))
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, []);

  if (!record?.ok) return null;

  const track = record.track_record;

  return (
    <section
      style={{
        border: "1px solid var(--border)", background: "var(--card)",
        borderRadius: 12, padding: "14px 16px", display: "grid", gap: 10,
        marginBottom: 14,
      }}
    >
      <div
        style={{
          fontSize: "0.64rem", letterSpacing: "0.1em", textTransform: "uppercase",
          color: "var(--muted)", fontWeight: 600,
        }}
      >
        Your decisions
      </div>

      {record.total === 0 ? (
        <div style={{ fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "56ch" }}>
          {record.empty_note}
        </div>
      ) : (
        <>
          <div style={{ display: "flex", gap: 22, flexWrap: "wrap" }}>
            <Figure label="Recorded" value={String(record.total)} />
            <Figure label="Resolved" value={String(track.resolved)} />
            {record.due > 0 && (
              <Figure label="Due a look" value={String(record.due)} tone="var(--tone-warn)" />
            )}
            {/* The rate renders only when a rate means something. */}
            {track.enough_to_rate && track.held_rate != null && (
              <Figure
                label="Held up"
                value={`${Math.round(track.held_rate * 100)}%`}
                tone="var(--tone-good)"
              />
            )}
          </div>

          <div style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.55, maxWidth: "58ch" }}>
            {track.note}
          </div>

          <div style={{ display: "grid", gap: 8, borderTop: "1px solid var(--border-soft)", paddingTop: 10 }}>
            {record.decisions.slice(0, 8).map((d) => (
              <div key={d.id} style={{ display: "grid", gap: 2 }}>
                <div style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    onClick={() => onOpenSymbol?.(d.symbol)}
                    style={{
                      appearance: "none", background: "none", border: "none", padding: 0,
                      fontWeight: 700, fontSize: "0.86rem", color: "var(--text)",
                      cursor: onOpenSymbol ? "pointer" : "default",
                    }}
                  >
                    {d.symbol}
                  </button>
                  {d.action && (
                    <span style={{ fontSize: "0.76rem", color: "var(--text-2)" }}>{d.action}</span>
                  )}
                  <span style={{ fontSize: "0.7rem", color: STATE_TONE[d.state].colour, fontWeight: 600 }}>
                    {STATE_TONE[d.state].label}
                  </span>
                  <span style={{ fontSize: "0.7rem", color: "var(--muted)", marginLeft: "auto", fontVariantNumeric: "tabular-nums" }}>
                    {d.decided_on}
                  </span>
                </div>
                {d.reason && (
                  <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.5, fontStyle: "italic" }}>
                    “{d.reason}”
                  </div>
                )}
              </div>
            ))}
          </div>

          {record.basis && (
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.5 }}>
              {record.basis}
            </div>
          )}
        </>
      )}
    </section>
  );
}

function Figure({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <div style={{ display: "grid", gap: 1 }}>
      <div style={{ fontSize: "0.62rem", letterSpacing: "0.09em", textTransform: "uppercase", color: "var(--muted)" }}>
        {label}
      </div>
      <div style={{ fontSize: "1.1rem", fontWeight: 600, color: tone ?? "var(--text)", fontVariantNumeric: "tabular-nums" }}>
        {value}
      </div>
    </div>
  );
}
