"use client";

/**
 * ConvictionTimeline — how Dawo's verdict + conviction on this symbol evolved
 * over time ("Dawo was 75% POSITIVE on TSLA in March; what's it now, and what
 * changed?"). The killer trust signal a general-purpose LLM can't fake.
 *
 * Self-fetches GET /engines/analyst/history/{symbol} (already-persisted Lead
 * Analyst rows + a per-step change + heuristic trigger reason). Renders nothing
 * until there are ≥2 tracked points (no evolution to show).
 */
import { useEffect, useState } from "react";
import { getConvictionHistory, type ConvictionPoint } from "@/lib/client";
import { Section } from "./system/Section";
import { TYPE, SPACE, tone, type Tone } from "./system/tokens";

function viewTone(view: string | null): Tone {
  const v = (view || "").toUpperCase();
  if (v === "POSITIVE") return "good";
  if (v === "NEGATIVE") return "bad";
  return "caution";
}

function fmtDate(ts: string): string {
  try {
    const d = new Date(ts.includes("T") ? ts : ts.replace(" ", "T") + "Z");
    if (Number.isNaN(d.getTime())) return ts.slice(0, 10);
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  } catch {
    return ts.slice(0, 10);
  }
}

export function ConvictionTimeline({ symbol }: { symbol: string }) {
  const [points, setPoints] = useState<ConvictionPoint[]>([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    getConvictionHistory(symbol, 12)
      .then((res) => { if (alive) setPoints(res?.points || []); })
      .catch(() => { if (alive) setPoints([]); })
      .finally(() => { if (alive) setLoaded(true); });
    return () => { alive = false; };
  }, [symbol]);

  // Need at least two points for an evolution worth showing.
  if (!loaded || points.length < 2) return null;

  return (
    <Section
      title="How Dawo's view has evolved"
      subtitle="Every time Dawo re-ran the analysis — the verdict, the conviction, and what moved it."
      collapsible
    >
      <div style={{ display: "flex", flexDirection: "column" }}>
        {points.map((p, i) => {
          const t = tone(viewTone(p.view));
          const isLast = i === points.length - 1;
          const changed = p.change?.view_changed;
          const cd = p.change?.conviction_delta ?? null;
          return (
            <div key={p.run_ts + i} style={{ display: "flex", gap: 12, minHeight: 44 }}>
              {/* Rail: dot + connecting line */}
              <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 12 }}>
                <span style={{
                  width: 10, height: 10, borderRadius: "50%", background: t,
                  marginTop: 4, flexShrink: 0,
                  boxShadow: changed ? `0 0 0 3px color-mix(in srgb, ${t} 22%, transparent)` : "none",
                }} />
                {!isLast && <span style={{ flex: 1, width: 2, background: "var(--border)", marginTop: 2 }} />}
              </div>
              {/* Content */}
              <div style={{ paddingBottom: SPACE.md, minWidth: 0, flex: 1 }}>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ ...TYPE.bodyStrong, color: t }}>{p.view || "—"}</span>
                  {typeof p.conviction === "number" && (
                    <span style={{ ...TYPE.caption, ...TYPE.numeric }}>{p.conviction} conviction</span>
                  )}
                  {typeof cd === "number" && cd !== 0 && (
                    <span style={{ ...TYPE.caption, ...TYPE.numeric, color: cd > 0 ? tone("good") : tone("bad") }}>
                      {cd > 0 ? "+" : ""}{cd}
                    </span>
                  )}
                  <span style={{ ...TYPE.caption, color: "var(--muted)", marginLeft: "auto" }}>{fmtDate(p.run_ts)}</span>
                </div>
                {p.trigger_reason && (
                  <div style={{ ...TYPE.caption, color: "var(--text-2)", marginTop: 2 }}>{p.trigger_reason}</div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </Section>
  );
}
