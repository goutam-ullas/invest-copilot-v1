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
  expansion: "Markets are broadly healthy. Most sectors benefit, but the biggest gains typically come from companies growing fastest.",
  early_expansion: "The economy is turning a corner. Beaten-down sectors tend to bounce first — think banks, industrials, travel.",
  mid_expansion: "Broad strength across the market. Being invested matters more than picking the right sector.",
  late_cycle: "The economy is still growing but showing strain. Companies that make physical things (industrials, materials) tend to hold up, while high-growth tech faces pressure from rising rates.",
  late_expansion: "The economy is still growing but showing strain. Companies that make physical things (industrials, materials) tend to hold up, while high-growth tech faces pressure from rising rates.",
  recession: "The economy is contracting. Defensive businesses — groceries, utilities, healthcare — tend to lose less. The most cyclical sectors get hit hardest.",
  recovery: "The worst is over and markets are starting to recover. The most beaten-down sectors often bounce hardest. Quality companies at discounted prices are the opportunity.",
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
