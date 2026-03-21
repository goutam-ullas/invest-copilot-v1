"use client";

import { useState } from "react";

const TIER_RANK: Record<string, number> = {
  starter: 0,
  investor: 1,
  pro: 2,
};

function meetsRequirement(currentTier: string, requiredTier: string): boolean {
  return (TIER_RANK[currentTier] ?? 0) >= (TIER_RANK[requiredTier] ?? 99);
}

type UpgradeFeature =
  | "portfolio_review"
  | "new_money"
  | "full_xray"
  | "action_queue"
  | "daily_pulse_full"
  | "deep_research"
  | "active_coverage"
  | "chat_limit";

const UPGRADE_COPY: Record<
  UpgradeFeature,
  { title: string; body: string; requiredTier: "investor"; cta: string }
> = {
  portfolio_review: {
    title: "Portfolio Review requires Investor",
    body: "See what needs attention in your portfolio — with clear explanations of why it matters, what happens if you act or don't, and recommended actions with tradeoffs.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  new_money: {
    title: "New-Money Allocator requires Investor",
    body: "Get personalized allocation recommendations based on your actual portfolio — by asset class and sector, with rationale, tradeoffs, and projected impact for each suggestion.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  full_xray: {
    title: "Full X-Ray requires Investor",
    body: "See through your ETFs to find hidden concentration and overlapping positions. Your portfolio might be less diversified than it looks.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  action_queue: {
    title: "Action Queue requires Investor",
    body: "Track recommended actions, mark them done or skip, and let broker sync auto-detect when you've acted. Never lose track of what your portfolio needs.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  daily_pulse_full: {
    title: "Full Daily Pulse requires Investor",
    body: "Get portfolio-specific alerts — earnings for your holdings, thesis changes, forensic flags, and market moves that affect your actual exposure. Not a news feed.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  deep_research: {
    title: "Deep Research requires Investor",
    body: "Get the full picture on any holding — 15 quantitative signals, bear/base/bull scenarios, forensic checks, forward model, debate agent, and SEC evidence.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  active_coverage: {
    title: "Deep Coverage requires Investor",
    body: "Deep coverage gives you a living thesis, earnings previews, catalyst tracking, and conviction updates for up to 5 stocks you care most about.",
    requiredTier: "investor",
    cta: "Start 14-day free trial",
  },
  chat_limit: {
    title: "Unlock unlimited chat",
    body: "You've used your 5 free messages for today. Investor gives you unlimited portfolio-aware conversations with Alex.",
    requiredTier: "investor",
    cta: "Unlock unlimited chat",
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
            Investor feature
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
                background: "rgba(106,198,142,0.15)",
                color: "#6ac68e",
              }}
            >
              Investor
            </div>

            <h2 style={{ fontSize: "1.15rem", fontWeight: 700, margin: "0 0 10px", lineHeight: 1.3 }}>
              {copy.title}
            </h2>
            <p style={{ fontSize: "0.88rem", color: "var(--muted)", margin: "0 0 24px", lineHeight: 1.6 }}>
              {copy.body}
            </p>

            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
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
