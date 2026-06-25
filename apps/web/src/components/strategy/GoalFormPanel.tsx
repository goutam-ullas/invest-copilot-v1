"use client";

import { useState, useEffect } from "react";
import { fetchGoals, createGoal, updateGoal, deleteGoal } from "@/lib/client";
import type { InvestmentGoal } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  onClose: () => void;
};

const GOAL_OPTIONS = [
  {
    key: "growth",
    icon: "📈",
    title: "Growth",
    subtitle: "Maximize long-term returns",
    detail: "Favors high-conviction, high-upside stocks in Tech, Healthcare, and Communication Services. Accepts higher volatility for bigger gains.",
    defaultTimeline: 10,
    defaultRisk: "aggressive" as const,
  },
  {
    key: "income",
    icon: "💰",
    title: "Income",
    subtitle: "Steady cash flow from dividends",
    detail: "Favors stocks with dividend yield >2% and low beta (<0.9). Prefers Utilities, Real Estate, Consumer Staples, and Financials.",
    defaultTimeline: 5,
    defaultRisk: "moderate" as const,
  },
  {
    key: "retirement",
    icon: "🏖️",
    title: "Retirement",
    subtitle: "Build wealth for later years",
    detail: "Balanced approach: moderate dividend yield, controlled beta, and broad conviction. Transitions from growth to income as timeline shortens.",
    defaultTimeline: 20,
    defaultRisk: "moderate" as const,
  },
  {
    key: "preservation",
    icon: "🛡️",
    title: "Preserve",
    subtitle: "Protect what you have",
    detail: "Favors low-volatility, low-beta, defensive positions. Limits concentration. Prefers Utilities, Consumer Staples, and Healthcare.",
    defaultTimeline: 5,
    defaultRisk: "conservative" as const,
  },
];

const RISK_OPTIONS = [
  { key: "conservative", label: "Conservative", desc: "Prioritize capital preservation, accept lower returns" },
  { key: "moderate", label: "Moderate", desc: "Balance growth and stability" },
  { key: "aggressive", label: "Aggressive", desc: "Maximize growth, accept higher volatility" },
];

const _CURRENCY_SYMBOLS: Record<string, string> = { USD: "$", GBP: "£", EUR: "€" };

export function GoalFormPanel({ onClose }: Props) {
  const { displayCurrency } = useAuth();
  const [existingGoals, setExistingGoals] = useState<InvestmentGoal[]>([]);
  const [selectedType, setSelectedType] = useState<string | null>(null);
  const [targetAmount, setTargetAmount] = useState("");
  const [timeline, setTimeline] = useState("");
  const [riskTolerance, setRiskTolerance] = useState("moderate");
  const [saving, setSaving] = useState(false);
  const [loadingGoals, setLoadingGoals] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const result = await fetchGoals();
        if (result?.goals?.length) {
          const g = result.goals[0];
          setExistingGoals(result.goals);
          setSelectedType(g.goal_type || "growth");
          if (g.target_amount > 0) setTargetAmount(String(g.target_amount));
          if (g.timeline_years > 0) setTimeline(String(g.timeline_years));
          if ((g as any).risk_tolerance) setRiskTolerance((g as any).risk_tolerance);
        }
      } catch { /* ignore */ }
      finally { setLoadingGoals(false); }
    })();
  }, []);

  const handleSave = async () => {
    if (!selectedType) return;
    setSaving(true);
    try {
      const preset = GOAL_OPTIONS.find(o => o.key === selectedType);
      const data = {
        name: preset?.title || selectedType,
        goal_type: selectedType,
        target_amount: parseFloat(targetAmount) || 0,
        timeline_years: parseFloat(timeline) || preset?.defaultTimeline || 10,
        risk_tolerance: riskTolerance,
      };

      if (existingGoals.length > 0) {
        await updateGoal(existingGoals[0].id, data);
      } else {
        await createGoal(data);
      }
      window.dispatchEvent(new Event("goal-saved"));
      onClose();
    } finally { setSaving(false); }
  };

  const handleDelete = async () => {
    if (existingGoals.length > 0) {
      await deleteGoal(existingGoals[0].id);
      onClose();
    }
  };

  const selectedPreset = GOAL_OPTIONS.find(o => o.key === selectedType);

  // 2026-05-17 — rendered as a centered modal (matching CsvUploadModal)
  // instead of a side SlideOver. Same modalBackdrop + modalCard chrome
  // so the goal form, csv import, and other primary forms share visual
  // language.
  return (
    <div
      className="modalBackdrop"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div className="modalCard goalFormModal">
        <div className="csvUploadHeader">
          <div>
            <div className="csvUploadTitle rd-display">
              {existingGoals.length > 0 ? "Edit your goal" : "Set your investment goal"}
            </div>
            <div className="csvUploadSub">
              This helps inform Dawo's analysis of your portfolio.
            </div>
          </div>
          <button className="csvUploadClose" onClick={onClose} aria-label="Close">✕</button>
        </div>

        {loadingGoals ? (
          <div className="goalPanelLoading">Loading...</div>
        ) : (
        <>

      {/* Goal type cards — 2x2 grid */}
      <div className="goalTypeGrid">
        {GOAL_OPTIONS.map((opt) => (
          <button
            key={opt.key}
            className={`goalTypeCard ${selectedType === opt.key ? "goalTypeCardSelected" : ""}`}
            onClick={() => {
              setSelectedType(opt.key);
              if (!timeline) setTimeline(String(opt.defaultTimeline));
              setRiskTolerance(opt.defaultRisk);
            }}
          >
            <span className="goalTypeIcon">{opt.icon}</span>
            <span className="goalTypeTitle">{opt.title}</span>
            <span className="goalTypeSubtitle">{opt.subtitle}</span>
          </button>
        ))}
      </div>

      {/* What this changes — only show when a type is selected */}
      {selectedPreset && (
        <div className="goalImpactBox">
          <h4 className="goalImpactTitle rd-sechead">How this affects your strategy</h4>
          <p className="goalImpactDetail">{selectedPreset.detail}</p>
        </div>
      )}

      {/* Risk tolerance — always visible, defaults to moderate */}
      <div className="goalDetailsSection">
        <h4 className="goalDetailsSectionTitle rd-sechead">Risk tolerance</h4>
        <div className="goalRiskOptions">
          {RISK_OPTIONS.map((r) => (
            <button
              key={r.key}
              className={`goalRiskOption ${riskTolerance === r.key ? "goalRiskOptionSelected" : ""}`}
              onClick={() => setRiskTolerance(r.key)}
            >
              <span className="goalRiskLabel">{r.label}</span>
              <span className="goalRiskDesc">{r.desc}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Optional details */}
      <div className="goalDetailsSection">
        <h4 className="goalDetailsSectionTitle rd-sechead">Details (optional)</h4>
        <div className="goalDetailsFields">
          <div className="goalDetailField">
            <label className="goalDetailLabel">Target amount</label>
            <div className="goalDetailInputWrap">
              <span className="goalDetailPrefix">{_CURRENCY_SYMBOLS[displayCurrency] || "$"}</span>
              <input
                type="number"
                className="goalDetailInput rd-num"
                placeholder="500,000"
                value={targetAmount}
                onChange={(e) => setTargetAmount(e.target.value)}
              />
            </div>
          </div>
          <div className="goalDetailField">
            <label className="goalDetailLabel">Timeline</label>
            <div className="goalDetailInputWrap">
              <input
                type="number"
                className="goalDetailInput rd-num"
                placeholder={String(selectedPreset?.defaultTimeline || 10)}
                value={timeline}
                onChange={(e) => setTimeline(e.target.value)}
              />
              <span className="goalDetailSuffix">years</span>
            </div>
          </div>
        </div>
        <p className="goalTimelineHint">
          Timeline affects bond allocation: shorter timeline = more bonds for safety.
          {timeline && parseFloat(timeline) < 3 && " (<3y → 40% bonds)"}
          {timeline && parseFloat(timeline) >= 3 && parseFloat(timeline) < 7 && " (3-7y → 25% bonds)"}
          {timeline && parseFloat(timeline) >= 7 && parseFloat(timeline) < 15 && " (7-15y → 15% bonds)"}
          {timeline && parseFloat(timeline) >= 15 && " (>15y → 5% bonds)"}
        </p>
      </div>

      {/* Actions */}
      <div className="goalPanelActions">
        <button
          className="goalPanelSave"
          disabled={saving || !selectedType}
          onClick={handleSave}
        >
          {saving ? "Saving..." : existingGoals.length > 0 ? "Update goal" : "Save goal"}
        </button>
        {existingGoals.length > 0 && (
          <button className="goalPanelDelete" onClick={handleDelete}>
            Remove goal
          </button>
        )}
      </div>
        </>
        )}
      </div>
    </div>
  );
}
