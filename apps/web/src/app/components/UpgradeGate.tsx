"use client";

import { useState } from "react";
import { trackEvent } from "@/providers/PostHogProvider";

const TIER_RANK: Record<string, number> = {
  starter: 0,
  investor: 1, // legacy compat — same as pro
  pro: 1,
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
  | "research_deep"
  | "research_limit"
  | "active_coverage"
  | "chat_limit"
  | "top_ideas"
  | "daily_insights"
  | "screener_full"
  | "factor_exposure"
  | "attribution";

const UPGRADE_COPY: Record<
  UpgradeFeature,
  { title: string; body: string; requiredTier: "pro"; cta: string }
> = {
  portfolio_review: {
    title: "Your portfolio has items that need attention",
    body: "We found concentration risk and potential issues in your portfolio. Pro shows you exactly what needs attention, why it matters, and what to do about it.",
    requiredTier: "pro",
    cta: "See what needs attention",
  },
  new_money: {
    title: "Personalized allocation ready",
    body: "Based on your portfolio gaps and goals, we've built a specific plan for your new money — which sectors, which ETFs, and why.",
    requiredTier: "pro",
    cta: "See your allocation",
  },
  full_xray: {
    title: "Full X-Ray available",
    body: "See through your ETFs to find hidden concentration and overlapping positions. Your portfolio might be less diversified than it looks.",
    requiredTier: "pro",
    cta: "Unlock full X-Ray",
  },
  action_queue: {
    title: "Actions recommended for your portfolio",
    body: "Track recommended actions, mark them done or skip, and let broker sync auto-detect when you've acted. Never lose track of what your portfolio needs.",
    requiredTier: "pro",
    cta: "See your actions",
  },
  daily_pulse_full: {
    title: "Portfolio alerts available",
    body: "Get portfolio-specific alerts — earnings for your holdings, thesis changes, forensic flags, and market moves that affect your actual exposure.",
    requiredTier: "pro",
    cta: "See your alerts",
  },
  deep_research: {
    title: "Full research available",
    body: "We've analyzed this stock with forensic quality checks, valuation models, sell-side consensus, and management sentiment. Pro unlocks scenarios, target range, and the bear case.",
    requiredTier: "pro",
    cta: "Unlock full research",
  },
  active_coverage: {
    title: "Deep coverage available",
    body: "Deep coverage gives you a living thesis, earnings previews, catalyst tracking, and conviction updates for up to 75 stocks you care most about.",
    requiredTier: "pro",
    cta: "Start deep coverage",
  },
  chat_limit: {
    title: "You've used your 3 free messages today",
    body: "Dawo can do much more — unlimited conversations with deep portfolio analysis, price targets, and conviction scores. Messages reset tomorrow, or unlock now.",
    requiredTier: "pro",
    cta: "Unlock unlimited chat",
  },
  research_deep: {
    title: "Full research available",
    body: "We've analyzed this stock with forensic quality checks, valuation models, sell-side consensus, and management sentiment. Pro unlocks scenarios, target range, and the bear case.",
    requiredTier: "pro",
    cta: "Unlock full research",
  },
  research_limit: {
    title: "You've used your free research lookup today",
    body: "Pro gives you unlimited stock research with full institutional-grade depth, bear/bull scenarios, and price targets. Resets tomorrow, or unlock now.",
    requiredTier: "pro",
    cta: "Unlock unlimited research",
  },
  top_ideas: {
    title: "More ideas scored today",
    body: "Dawo has ranked today's top stock ideas with conviction scores, valuation targets, and rationale. Pro shows all of them.",
    requiredTier: "pro",
    cta: "See all ideas",
  },
  daily_insights: {
    title: "Portfolio alerts today",
    body: "We've detected events affecting your portfolio — earnings dates, forensic flags, conviction changes. Pro shows you the details.",
    requiredTier: "pro",
    cta: "See your alerts",
  },
  screener_full: {
    title: "2,500+ stocks scored and ranked",
    body: "Our screener scores every stock across value, growth, quality, and momentum. Pro unlocks the full universe plus custom filters.",
    requiredTier: "pro",
    cta: "Unlock full screener",
  },
  factor_exposure: {
    title: "Factor exposure analysis available",
    body: "See what style factors drive your portfolio — value, growth, momentum, quality, volatility. Pro unlocks full factor analysis and attribution.",
    requiredTier: "pro",
    cta: "Unlock factor analysis",
  },
  attribution: {
    title: "Performance attribution available",
    body: "Understand what drove your gains and losses — factor-based attribution breaks down your returns into explainable components.",
    requiredTier: "pro",
    cta: "Unlock attribution",
  },
};

interface UpgradeGateProps {
  feature: UpgradeFeature;
  currentTier: string;
  children: React.ReactNode;
  /** Optional teaser text shown above the blur (e.g. "3 items need attention") */
  teaserText?: string;
  /** If true, always show the gate regardless of tier (for chat limit case) */
  forceGate?: boolean;
  onUpgrade?: (tier: string) => void;
  onTrial?: (tier: string) => void;
}

export default function UpgradeGate({
  feature,
  currentTier,
  children,
  teaserText,
  forceGate = false,
  onUpgrade,
  onTrial,
}: UpgradeGateProps) {
  const [modalOpen, setModalOpen] = useState(false);

  const copy = UPGRADE_COPY[feature];
  const gated = forceGate || !meetsRequirement(currentTier, copy.requiredTier);

  if (!gated) return <>{children}</>;

  const openModal = () => {
    // Phase Q-PostHog (2026-05-15) — capture which gated feature the
    // user clicked through. `feature` is the canonical pro-feature key
    // (e.g. "deep_research", "risk_analytics") so we can rank
    // conversion intent by feature.
    trackEvent("upgrade_gate_opened", { feature, current_tier: currentTier });
    setModalOpen(true);
  };

  return (
    <>
      {/* Blurred preview — clicking opens modal */}
      <div
        style={{ position: "relative", cursor: "pointer" }}
        onClick={openModal}
      >
        <div style={{ filter: "blur(4px)", pointerEvents: "none", userSelect: "none" }}>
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
            background: "rgba(10,14,24,0.65)",
            borderRadius: 8,
            gap: 8,
            padding: 16,
          }}
        >
          {teaserText && (
            <span style={{ fontSize: "0.95rem", fontWeight: 600, color: "rgba(255,255,255,0.9)" }}>
              {teaserText}
            </span>
          )}
          <button
            className="btn btnPrimary"
            style={{ fontSize: "0.85rem" }}
            onClick={(e) => { e.stopPropagation(); openModal(); }}
          >
            {copy.cta} — start free trial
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
              Pro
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
                  trackEvent("trial_clicked", { feature, current_tier: currentTier });
                  setModalOpen(false);
                  onTrial?.("pro");
                }}
              >
                Start 30-day free trial — no credit card
              </button>
              <button
                className="btn"
                style={{ fontSize: "0.85rem" }}
                onClick={() => {
                  trackEvent("upgrade_clicked", { feature, current_tier: currentTier });
                  setModalOpen(false);
                  onUpgrade?.("pro");
                }}
              >
                Upgrade to Pro — $19/mo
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
                Compare plans →
              </a>
            </p>
          </div>
        </div>
      )}
    </>
  );
}

export type { UpgradeFeature };
