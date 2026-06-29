"use client";

/**
 * PortfolioReviewLauncher — B1 on-demand trigger (holistic-agentic build).
 *
 * The Portfolio Review Agent has no live trigger when the nightly cron is held,
 * so this wraps the verdict card with an on-demand "Run my portfolio review"
 * action that streams the agent's stages live (reading the book → ranking risk →
 * checking coherence → challenging → scoring → writing) and then renders the
 * KEEP/REBALANCE/PIVOT verdict. If a persisted review already exists, it shows
 * that immediately (with a quiet re-run affordance).
 */

import { useEffect, useRef, useState } from "react";
import { streamPortfolioReview, type PortfolioAgentReview, type AgentStageEvent } from "@/lib/client";
import { PortfolioVerdictCard } from "@/components/screens/PortfolioVerdictCard";

export function PortfolioReviewLauncher({
  initialReview,
  onAsk,
}: {
  initialReview: PortfolioAgentReview | null;
  onAsk?: (prompt: string) => void;
}) {
  const [review, setReview] = useState<PortfolioAgentReview | null>(initialReview);
  const [state, setState] = useState<"idle" | "running" | "error">("idle");
  const [reason, setReason] = useState<string | null>(null);
  const [stages, setStages] = useState<AgentStageEvent[]>([]);
  const [curIdx, setCurIdx] = useState<number>(-1);
  const abortRef = useRef<(() => void) | null>(null);

  useEffect(() => setReview(initialReview), [initialReview]);
  useEffect(() => () => abortRef.current?.(), []);

  const run = () => {
    abortRef.current?.();  // abort any prior in-flight stream (kills its callbacks)
    abortRef.current = null;
    setState("running");
    setReason(null);
    setStages([]);
    setCurIdx(-1);
    abortRef.current = streamPortfolioReview({
      onStage: (s) => {
        setCurIdx(s.index);
        setStages((prev) => (prev.some((p) => p.index === s.index) ? prev : [...prev, s]));
      },
      onVerdict: (v) => { setReview({ ...v, run_ts: v.run_ts ?? null, source: v.source ?? "portfolio_review:v1" }); setState("idle"); },
      onError: (r) => { setReason(r); setState("error"); },
      onDone: () => setState((s) => (s === "running" ? "error" : s)),
    });
  };

  if (state === "running") {
    return (
      <div style={{ border: "1px solid var(--border)", background: "var(--card)", borderRadius: 12, padding: "12px 14px", marginBottom: 12 }}>
        <div style={{ fontSize: "0.8rem", color: "var(--text-2)", fontWeight: 600, marginBottom: 8 }}>
          Dawo is reviewing your whole portfolio…
        </div>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {stages.map((s) => {
            const isCur = s.index === curIdx;
            return (
              <li key={s.index} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 5, fontSize: "0.84rem" }}>
                <span aria-hidden style={{ color: isCur ? "var(--accent, #1A8FD4)" : "var(--tone-good)", width: 14 }}>{isCur ? "◐" : "✓"}</span>
                <span style={{ color: isCur ? "var(--text)" : "var(--muted)" }}>{s.label || s.name}</span>
              </li>
            );
          })}
          {stages.length === 0 && <li style={{ color: "var(--muted)", fontSize: "0.82rem" }}>Starting…</li>}
        </ul>
      </div>
    );
  }

  if (review) {
    return (
      <div style={{ marginBottom: 12 }}>
        <PortfolioVerdictCard review={review} onAsk={onAsk} />
        <button
          type="button"
          onClick={run}
          style={{ background: "none", border: "none", color: "var(--muted)", cursor: "pointer", fontFamily: "inherit", fontSize: "0.74rem", padding: "2px 0", marginTop: 2 }}
        >
          ↻ Re-run review
        </button>
      </div>
    );
  }

  return (
    <div style={{ marginBottom: 12 }}>
      <button
        type="button"
        onClick={run}
        style={{
          background: "transparent", border: "1px solid var(--border)", color: "var(--text-2)",
          borderRadius: 8, padding: "8px 14px", fontSize: "0.85rem", cursor: "pointer",
          fontFamily: "inherit", fontWeight: 600,
        }}
      >
        Run a holistic review of my portfolio →
      </button>
      {state === "error" && (
        <div style={{ marginTop: 6, fontSize: "0.8rem", color: "var(--muted)" }}>
          {reason === "pro_required"
            ? "A holistic portfolio review is a Pro feature."
            : reason === "feature_disabled"
              ? "Portfolio review isn't enabled yet."
              : `Couldn't run the review${reason ? ` (${reason})` : ""}.`}
        </div>
      )}
    </div>
  );
}

export default PortfolioReviewLauncher;
