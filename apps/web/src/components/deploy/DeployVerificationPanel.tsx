"use client";

/**
 * DeployVerificationPanel — B3 polish (holistic-agentic build, 2026-06-29).
 *
 * Sits between the proposed allocation (ResearchPlanCard) and the conviction
 * capture (AllocationCapture) on the Deploy screen. On demand, it runs the
 * Deploy Verification agent against the CURRENT plan and surfaces a
 * PROCEED / ADJUST / RECONSIDER verdict + the plan's risks + a sizing critique
 * — so the user commits with eyes open. Research, not advice; never executes.
 */

import { useState } from "react";
import { runDeployVerification, type DeployVerificationVerdict } from "@/lib/client";

const TONE: Record<string, { bg: string; border: string; text: string; label: string }> = {
  PROCEED: { bg: "var(--tone-good-bg)", border: "var(--tone-good-border)", text: "var(--tone-good)", label: "Proceed" },
  ADJUST: { bg: "var(--tone-warn-bg)", border: "var(--tone-warn-border)", text: "var(--tone-warn)", label: "Adjust" },
  RECONSIDER: { bg: "var(--tone-bad-bg)", border: "var(--tone-bad-border)", text: "var(--tone-bad)", label: "Reconsider" },
};

export function DeployVerificationPanel({ plan }: { plan: unknown }) {
  const [state, setState] = useState<"idle" | "running" | "done" | "error">("idle");
  const [verdict, setVerdict] = useState<DeployVerificationVerdict | null>(null);
  const [reason, setReason] = useState<string | null>(null);

  const run = async () => {
    setState("running");
    setReason(null);
    try {
      const res = await runDeployVerification(plan);
      if (res?.ok && res.verdict) {
        setVerdict(res.verdict);
        setState("done");
      } else {
        setReason(res?.reason || "unavailable");
        setState("error");
      }
    } catch {
      setReason("request failed");
      setState("error");
    }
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
        <div style={{ color: "var(--muted)", fontSize: "0.85rem", padding: "8px 2px" }}>
          Dawo is stress-testing the plan — applying it, stressing the result, and challenging it…
        </div>
      )}

      {state === "error" && (
        <div style={{ color: "var(--muted)", fontSize: "0.82rem", padding: "8px 2px" }}>
          Couldn&apos;t pressure-test the plan{reason ? ` (${reason})` : ""}.{" "}
          <button type="button" onClick={run} style={{ background: "none", border: "none", color: "var(--accent, #1A8FD4)", cursor: "pointer", fontFamily: "inherit", padding: 0 }}>
            Try again
          </button>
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
