"use client";

/**
 * DeployVerificationPanel — B3 + A1 bridge (holistic-agentic build, 2026-06-29).
 *
 * Sits between the proposed allocation (ResearchPlanCard) and the conviction
 * capture (AllocationCapture). On demand it runs the Deploy Verification agent
 * and STREAMS its stages live (applying the plan → stress-testing → challenging
 * it → writing the verdict) before showing a PROCEED / ADJUST / RECONSIDER
 * verdict + plan risks + sizing critique. Research, not advice; never executes.
 */

import { useEffect, useRef, useState } from "react";
import { streamDeployVerification, type DeployVerificationVerdict, type DeployVerifyStage } from "@/lib/client";

const TONE: Record<string, { bg: string; border: string; text: string; label: string }> = {
  PROCEED: { bg: "var(--tone-good-bg)", border: "var(--tone-good-border)", text: "var(--tone-good)", label: "Proceed" },
  ADJUST: { bg: "var(--tone-warn-bg)", border: "var(--tone-warn-border)", text: "var(--tone-warn)", label: "Adjust" },
  RECONSIDER: { bg: "var(--tone-bad-bg)", border: "var(--tone-bad-border)", text: "var(--tone-bad)", label: "Reconsider" },
};

export function DeployVerificationPanel({ plan }: { plan: unknown }) {
  const [state, setState] = useState<"idle" | "running" | "done" | "error">("idle");
  const [verdict, setVerdict] = useState<DeployVerificationVerdict | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [stages, setStages] = useState<DeployVerifyStage[]>([]);
  const [curIdx, setCurIdx] = useState<number>(-1);
  const abortRef = useRef<(() => void) | null>(null);

  useEffect(() => () => abortRef.current?.(), []);

  const run = () => {
    abortRef.current?.();  // abort any prior in-flight stream (kills its callbacks)
    abortRef.current = null;
    setState("running");
    setReason(null);
    setVerdict(null);
    setStages([]);
    setCurIdx(-1);
    abortRef.current = streamDeployVerification(plan, {
      onStage: (s) => {
        setCurIdx(s.index);
        setStages((prev) => (prev.some((p) => p.index === s.index) ? prev : [...prev, s]));
      },
      onVerdict: (v) => { setVerdict(v); setState("done"); },
      onError: (r) => { setReason(r); setState("error"); },
      onDone: () => setState((s) => (s === "running" ? "error" : s)),  // stream ended w/o verdict
    });
  };

  const v = (verdict?.verdict || "").toUpperCase();
  const tone = TONE[v] || { bg: "var(--card)", border: "var(--border)", text: "var(--text-2)", label: v };

  return (
    <div style={{ marginTop: 8, marginBottom: 8 }}>
      {state === "idle" && (
        <button
          type="button"
          onClick={run}
          style={{
            background: "transparent", border: "1px solid var(--border)", color: "var(--text-2)",
            borderRadius: 8, padding: "8px 14px", fontSize: "0.85rem", cursor: "pointer",
            fontFamily: "inherit", fontWeight: 600,
          }}
        >
          Pressure-test this plan before you commit →
        </button>
      )}

      {state === "running" && (
        <div style={{ border: "1px solid var(--border)", background: "var(--card)", borderRadius: 12, padding: "12px 14px" }}>
          <div style={{ fontSize: "0.8rem", color: "var(--text-2)", fontWeight: 600, marginBottom: 8 }}>
            Dawo is pressure-testing the plan…
          </div>
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {stages.map((s) => {
              const isCur = s.index === curIdx;
              return (
                <li key={s.index} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 5, fontSize: "0.84rem" }}>
                  <span aria-hidden style={{ color: isCur ? "var(--accent, #1A8FD4)" : "var(--tone-good)", width: 14 }}>
                    {isCur ? "◐" : "✓"}
                  </span>
                  <span style={{ color: isCur ? "var(--text)" : "var(--muted)" }}>{s.label || s.name}</span>
                </li>
              );
            })}
            {stages.length === 0 && (
              <li style={{ color: "var(--muted)", fontSize: "0.82rem" }}>Starting…</li>
            )}
          </ul>
        </div>
      )}

      {state === "error" && (
        <div style={{ color: "var(--muted)", fontSize: "0.82rem", padding: "8px 2px" }}>
          {reason === "pro_required"
            ? "Pressure-testing plans is a Pro feature."
            : reason === "feature_disabled"
              ? "Decision pressure-testing isn't enabled yet."
              : `Couldn't pressure-test the plan${reason ? ` (${reason})` : ""}.`}{" "}
          {reason !== "pro_required" && reason !== "feature_disabled" && (
            <button type="button" onClick={run} style={{ background: "none", border: "none", color: "var(--accent, #1A8FD4)", cursor: "pointer", fontFamily: "inherit", padding: 0 }}>
              Try again
            </button>
          )}
        </div>
      )}

      {state === "done" && verdict && (
        <div style={{ border: `1px solid ${tone.border}`, background: tone.bg, borderRadius: 12, padding: "14px 16px" }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
            <span style={{ fontSize: "0.66rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", fontWeight: 600 }}>
              Dawo pressure-tested this plan
            </span>
            <span style={{ fontSize: "0.78rem", fontWeight: 700, color: tone.text, border: `1px solid ${tone.border}`, borderRadius: 999, padding: "1px 10px" }}>
              {tone.label}
            </span>
          </div>

          {verdict.plan_risks?.length > 0 && (
            <ul style={{ margin: "10px 0 0", paddingLeft: 18, color: "var(--text-2)", fontSize: "0.84rem" }}>
              {verdict.plan_risks.slice(0, 5).map((r, i) => (
                <li key={i} style={{ marginBottom: 3 }}>{r}</li>
              ))}
            </ul>
          )}

          {verdict.sizing_critique && (
            <div style={{ marginTop: 10, fontSize: "0.84rem", color: "var(--text)" }}>
              <span style={{ color: "var(--muted)" }}>Sizing: </span>{verdict.sizing_critique}
            </div>
          )}

          <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 10 }}>
            {verdict.worst_case_drawdown && (
              <span style={{ fontSize: "0.8rem", color: "var(--text-2)" }}>
                <span style={{ color: "var(--muted)" }}>Worst case: </span>{verdict.worst_case_drawdown}
              </span>
            )}
            {verdict.regime_fit && (
              <span style={{ fontSize: "0.8rem", color: "var(--text-2)" }}>
                <span style={{ color: "var(--muted)" }}>Regime fit: </span>{verdict.regime_fit}
              </span>
            )}
          </div>

          <div style={{ marginTop: 10, fontSize: "0.7rem", color: "var(--muted)" }}>
            Research that strengthens your own decision — not a directive. Your call.
          </div>
        </div>
      )}
    </div>
  );
}

export default DeployVerificationPanel;
