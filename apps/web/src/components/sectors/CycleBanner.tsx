"use client";

const PHASES = ["Early expansion", "Mid expansion", "Late expansion", "Recession", "Recovery"] as const;

const REGIME_TO_PHASE: Record<string, number> = {
  expansion: 1,
  early_expansion: 0,
  mid_expansion: 1,
  late_cycle: 2,
  late_expansion: 2,
  recession: 3,
  recovery: 4,
};

const REGIME_LABELS: Record<string, string> = {
  expansion: "Expansion",
  early_expansion: "Early expansion",
  mid_expansion: "Mid expansion",
  late_cycle: "Late cycle",
  late_expansion: "Late expansion",
  recession: "Recession",
  recovery: "Recovery",
};

const REGIME_READS: Record<string, string> = {
  expansion: "Broad growth supports most sectors. Cyclicals and growth stocks tend to lead.",
  early_expansion: "Early recovery favors cyclicals and beaten-down sectors. Risk appetite returns.",
  mid_expansion: "Broad market strength. Selectivity matters less than being invested.",
  late_cycle: "Industrials, Materials, and Energy tend to lead. Growth sectors face headwinds from tightening.",
  late_expansion: "Industrials, Materials, and Energy tend to lead. Growth sectors face headwinds from tightening.",
  recession: "Defensive sectors lead — Staples, Utilities, Healthcare. Avoid deep cyclicals.",
  recovery: "Cyclicals recover first. Financials benefit from steepening curve. Quality at a discount.",
};

type Props = {
  regime: { regime: string; recession_prob?: number | null } | null;
};

export function CycleBanner({ regime }: Props) {
  if (!regime) return null;
  const r = regime.regime || "expansion";
  const phaseIdx = REGIME_TO_PHASE[r] ?? 1;
  const label = REGIME_LABELS[r] || r;
  const read = REGIME_READS[r] || "";

  return (
    <div className="cycleBanner">
      <div className="cycleBannerText">
        <strong>{label}</strong> — {read}
      </div>
      <div className="cyclePhaseBar">
        {PHASES.map((p, i) => (
          <div key={p} className={`cyclePhase${i === phaseIdx ? " cyclePhaseActive" : ""}`}>
            <div className="cyclePhaseDot" />
            <span className="cyclePhaseLabel">{p}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
