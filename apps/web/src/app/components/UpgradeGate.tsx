"use client";

import { useState } from "react";

const TIER_RANK: Record<string, number> = {
  starter: 0,
  investor: 1,
  pro: 2,
  fund_manager: 3,
};

function meetsRequirement(currentTier: string, requiredTier: string): boolean {
  return (TIER_RANK[currentTier] ?? 0) >= (TIER_RANK[requiredTier] ?? 99);
}

type UpgradeFeature =
  | "active_coverage"
  | "forward_model"
  | "debate_agent"
  | "chat_limit"
  | "trade_plan";

const UPGRADE_COPY: Record<
  UpgradeFeature,
  { title: string; body: string; requiredTier: "investor" | "pro"; cta: string }
> = {
  active_coverage: {
    title: "Active Coverage requires Investor",
    body: "Active Coverage gives you full deep-dive analysis: forward model, comps, forensic signals, thesis management, and conviction scoring on up to 25 positions.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  forward_model: {
    title: "Forward Model requires Pro",
    body: "The Forward Model builds a scenario-based DCF with bear/base/bull cases, intrinsic value ranges, and WACC sensitivity — the same model sell-side analysts build manually.",
    requiredTier: "pro",
    cta: "Upgrade to Pro — $79/mo",
  },
  debate_agent: {
    title: "Debate Agent requires Pro",
    body: "The Debate Agent runs a structured bull vs. bear analysis, challenges your thesis, and surfaces the key risks and opportunities you might have missed.",
    requiredTier: "pro",
    cta: "Upgrade to Pro — $79/mo",
  },
  chat_limit: {
    title: "Unlock unlimited advisor messages",
    body: "You've used your free daily messages. Upgrade to Investor for unlimited conversations with your AI equity analyst — portfolio-aware, always context-rich.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  trade_plan: {
    title: "Trade Plan requires Investor",
    body: "The Trade Plan generates a prioritized rebalancing schedule based on your conviction scores, target weights, and portfolio drift — with estimated dollar amounts per trade.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
};

interface UpgradeGateProps {
  feature: UpgradeFeature;
  currentTier: string;
  children: React.ReactNode;
  /** If true, always show the gate regardless of tier (for chat limit case) */
  forceGate?: boolean;
  onUpgrade?: (tier: string) => void;
  onTrial?: (tier: string) => void;
}

export default function UpgradeGate({
  feature,
  currentTier,
  children,
  forceGate = false,
  onUpgrade,
  onTrial,
}: UpgradeGateProps) {
  const [modalOpen, setModalOpen] = useState(false);

  const copy = UPGRADE_COPY[feature];
  const gated = forceGate || !meetsRequirement(currentTier, copy.requiredTier);

  if (!gated) return <>{children}</>;

  const isInvestorGate = copy.requiredTier === "investor";

  return (
    <>
      {/* Blurred preview — clicking opens modal */}
      <div
        style={{ position: "relative", cursor: "pointer" }}
        onClick={() => setModalOpen(true)}
      >
        <div style={{ filter: "blur(3px)", pointerEvents: "none", userSelect: "none" }}>
          {children}
        </div>
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            background: "rgba(10,14,24,0.6)",
            borderRadius: 8,
            gap: 8,
          }}
        >
          <span style={{ fontSize: "1.1rem", fontWeight: 700, color: "#fff" }}>
            {isInvestorGate ? "Investor" : "Pro"} feature
          </span>
          <button
            className="btn btnPrimary"
            style={{ fontSize: "0.85rem" }}
            onClick={(e) => { e.stopPropagation(); setModalOpen(true); }}
          >
            {copy.cta}
          </button>
        </div>
      </div>

      {/* Upgrade modal */}
      {modalOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,0.7)",
            zIndex: 9999,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 16,
          }}
          onClick={() => setModalOpen(false)}
        >
          <div
            style={{
              background: "#131926",
              border: "1px solid rgba(255,255,255,0.1)",
              borderRadius: 12,
              padding: 32,
              maxWidth: 440,
              width: "100%",
              boxShadow: "0 24px 64px rgba(0,0,0,0.6)",
            }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Badge */}
            <div
              style={{
                display: "inline-block",
                padding: "3px 10px",
                borderRadius: 20,
                fontSize: "0.75rem",
                fontWeight: 700,
                marginBottom: 16,
                background: isInvestorGate
                  ? "rgba(106,198,142,0.15)"
                  : "rgba(10,132,255,0.15)",
                color: isInvestorGate ? "#6ac68e" : "#4a9eff",
              }}
            >
              {isInvestorGate ? "Investor" : "Pro"}
            </div>

            <h2 style={{ fontSize: "1.15rem", fontWeight: 700, margin: "0 0 10px", lineHeight: 1.3 }}>
              {copy.title}
            </h2>
            <p style={{ fontSize: "0.88rem", color: "var(--muted)", margin: "0 0 24px", lineHeight: 1.6 }}>
              {copy.body}
            </p>

            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {isInvestorGate ? (
                <>
                  <button
                    className="btn btnPrimary"
                    style={{ fontSize: "0.9rem", padding: "10px 0" }}
                    onClick={() => {
                      setModalOpen(false);
                      onTrial?.("investor");
                    }}
                  >
                    Start 14-day free trial — no credit card
                  </button>
                  <button
                    className="btn"
                    style={{ fontSize: "0.85rem" }}
                    onClick={() => {
                      setModalOpen(false);
                      onUpgrade?.("investor");
                    }}
                  >
                    Upgrade to Investor — $15/mo
                  </button>
                </>
              ) : (
                <button
                  className="btn btnPrimary"
                  style={{ fontSize: "0.9rem", padding: "10px 0" }}
                  onClick={() => {
                    setModalOpen(false);
                    onUpgrade?.("pro");
                  }}
                >
                  Upgrade to Pro — $79/mo
                </button>
              )}
              <button
                className="btn"
                style={{ fontSize: "0.82rem", color: "var(--muted)" }}
                onClick={() => setModalOpen(false)}
              >
                Maybe later
              </button>
            </div>

            <p style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 16, textAlign: "center" }}>
              <a href="/pricing" style={{ color: "var(--muted)", textDecoration: "underline" }}>
                Compare all plans →
              </a>
            </p>
          </div>
        </div>
      )}
    </>
  );
}
