"use client";

import { useCallback, useEffect, useState } from "react";
import { sectorResearch } from "@/lib/client";
import { useChat } from "@/providers/ChatProvider";
import { CycleBanner } from "./CycleBanner";

type SectorRow = {
  sector: string;
  composite_score: number | null;
  recommendation: string | null;
  macro_fit: number | null;
  cycle_fit: number | null;
  industry_fit: number | null;
  market_implied_view: string | null;
  priced_in_summary: string | null;
  confidence: number | null;
  as_of_date: string | null;
  rotation: { rank: number; median_mom_12m: number | null; pct_positive: number | null; status: string | null } | null;
  valuations: { median_pe: number | null; median_ev_ebitda: number | null; median_div_yield: number | null; avg_mom_12m: number | null; universe_size: number; market_median_pe: number | null; valuation_label: string | null } | null;
  revision_breadth: { pct_up: number; pct_down: number; net: number; sample_size: number } | null;
  portfolio_weight: number | null;
  benchmark_weight: number | null;
  delta: number | null;
  industries: { industry: string; demand_growth_3y: number | null; regulatory_pressure: string | null; confidence: number | null; catalysts: string[]; risks: string[] }[];
};

type Data = {
  ok: boolean;
  regime: { regime: string; recession_prob?: number | null } | null;
  sectors: SectorRow[];
};

function fmtPct(v: number | null | undefined, decimals = 1): string {
  if (v == null) return "—";
  const pct = Math.abs(v) < 1 ? v * 100 : v; // handle both 0.31 and 31
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(decimals)}%`;
}

function fmtScore(v: number | null): string {
  if (v == null) return "—";
  return v >= 0 ? `+${v.toFixed(2)}` : v.toFixed(2);
}

function ScoreBar({ score }: { score: number | null }) {
  if (score == null) return <span style={{ color: "var(--muted)", fontSize: "0.75rem" }}>—</span>;
  const pct = Math.abs(score) * 50; // -1..+1 → 0..50%
  const isPositive = score >= 0;
  return (
    <div className="ssScoreBar">
      <div className="ssScoreBarTrack">
        {isPositive ? (
          <div className="ssScoreBarFill ssScoreBarPos" style={{ width: `${pct}%`, left: "50%" }} />
        ) : (
          <div className="ssScoreBarFill ssScoreBarNeg" style={{ width: `${pct}%`, right: "50%" }} />
        )}
        <div className="ssScoreBarCenter" />
      </div>
    </div>
  );
}

// Plain-English recommendation labels
const REC_LABELS: Record<string, { label: string; sub: string }> = {
  overweight: { label: "Conditions favor this sector", sub: "consider more exposure" },
  neutral: { label: "No strong signal either way", sub: "hold what you have" },
  underweight: { label: "Headwinds ahead", sub: "be cautious adding here" },
};

function portfolioPhrase(pw: number | null, bw: number | null, sector: string): string | null {
  if (pw == null || bw == null || bw === 0) {
    if (pw == null || pw === 0) return `You have no exposure to ${sector}.`;
    return null;
  }
  const ratio = pw / bw;
  const pctStr = (pw * 100).toFixed(0);
  if (ratio > 1.8) return `You have ${pctStr}% here — that's ${ratio.toFixed(1)}× the typical allocation. A concentrated bet.`;
  if (ratio > 1.2) return `You have ${pctStr}% here — slightly above the ${(bw * 100).toFixed(0)}% market standard.`;
  if (ratio < 0.3 && pw > 0) return `You have just ${pctStr}% here — well below the ${(bw * 100).toFixed(0)}% market standard.`;
  if (pw === 0) return `You have no exposure to ${sector}.`;
  return `Your ${pctStr}% allocation is close to the ${(bw * 100).toFixed(0)}% market standard.`;
}

function scoreExplain(macro: number | null, cycle: number | null, industry: number | null): string {
  const parts: string[] = [];
  if (macro != null) parts.push(macro > 0.1 ? "the macro environment supports it" : macro < -0.1 ? "macro conditions are a headwind" : "macro is neutral");
  if (cycle != null) parts.push(cycle > 0.1 ? "this cycle phase historically helps" : cycle < -0.1 ? "this cycle phase is unfavorable" : "cycle positioning is mixed");
  if (industry != null) parts.push(industry > 0.1 ? "industry trends are positive" : industry < -0.1 ? "industry trends are weakening" : "industry outlook is balanced");
  return parts.length ? `Score driven by: ${parts.join(", ")}.` : "";
}

function SectorDetail({ row }: { row: SectorRow }) {
  const { sendMessage, toggleChatDrawer } = useChat();
  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    sendMessage(prompt, { screen: "opportunities" });
  }, [sendMessage, toggleChatDrawer]);

  const v = row.valuations;
  const portPhrase = portfolioPhrase(row.portfolio_weight, row.benchmark_weight, row.sector);
  const scoreExp = scoreExplain(row.macro_fit, row.cycle_fit, row.industry_fit);

  return (
    <div className="ssDetail">
      {/* Flowing narrative — no headers, just the insight */}
      {(row.market_implied_view || row.priced_in_summary) && (
        <div className="ssDetailSection">
          <div className="ssDetailText">
            {row.market_implied_view}{row.market_implied_view && row.priced_in_summary ? " " : ""}{row.priced_in_summary}
          </div>
        </div>
      )}

      {/* Valuation context */}
      {v?.median_pe != null && v?.market_median_pe != null && (
        <div className="ssDetailSection">
          <div className="ssDetailText">
            Trades at {v.median_pe}× next year's earnings
            {v.valuation_label === "expensive" ? ` — ${Math.round(((v.median_pe / v.market_median_pe) - 1) * 100)}% above` :
             v.valuation_label === "cheap" ? ` — ${Math.round((1 - (v.median_pe / v.market_median_pe)) * 100)}% below` : " — in line with"}
            {" "}the market average of {v.market_median_pe}×.
            {v.median_ev_ebitda != null && ` EV/EBITDA: ${v.median_ev_ebitda}×.`}
          </div>
        </div>
      )}

      {/* Revision breadth */}
      {row.revision_breadth && row.revision_breadth.sample_size >= 5 && (
        <div className="ssDetailSection">
          <div className="ssDetailMeta">
            Earnings revisions (90 days): {row.revision_breadth.pct_up.toFixed(0)}% raised, {row.revision_breadth.pct_down.toFixed(0)}% lowered
            {row.revision_breadth.net > 10 ? " — analysts are getting more bullish" :
             row.revision_breadth.net < -10 ? " — analysts are getting more cautious" :
             " — mixed signals"}.
          </div>
        </div>
      )}

      {/* Score breakdown */}
      {scoreExp && (
        <div className="ssDetailSection">
          <div className="ssDetailMeta">{scoreExp}</div>
        </div>
      )}

      {/* Portfolio connection */}
      {portPhrase && (
        <div className="ssDetailSection">
          <div className="ssDetailMeta">{portPhrase}</div>
        </div>
      )}

      {/* Industries — as sentences */}
      {row.industries.length > 0 && (
        <div className="ssDetailSection">
          {row.industries.slice(0, 3).map((ind) => (
            <div key={ind.industry} className="ssDetailMeta">
              {ind.industry}
              {ind.demand_growth_3y != null ? ` is growing at ${(ind.demand_growth_3y * 100).toFixed(0)}% per year` : ""}
              {ind.regulatory_pressure && ind.regulatory_pressure !== "low" ? `, with ${ind.regulatory_pressure} regulatory pressure` : ", with minimal regulatory risk"}.
            </div>
          ))}
        </div>
      )}

      <button
        className="ssAskDawo"
        onClick={() => askDawo(`Deep dive on the ${row.sector} sector. What's driving the view, what are the risks, and which stocks should I look at?`)}
      >
        Ask Dawo about {row.sector}
      </button>
    </div>
  );
}

export function SectorScorecard({ onSelectSector }: { onSelectSector?: (sector: string) => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<"score" | "rotation" | "delta">("score");

  useEffect(() => {
    sectorResearch()
      .then((d) => setData(d as Data))
      .catch(() => setData({ ok: false, regime: null, sectors: [] }))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <div style={{ padding: 24, color: "var(--muted)", fontSize: "0.82rem" }}>Loading sector research...</div>;
  if (!data?.ok || !data.sectors.length) return <div style={{ padding: 24, color: "var(--muted)", fontSize: "0.82rem" }}>Sector research data not available yet. Run the sector strategy engine to populate.</div>;

  const sorted = [...data.sectors].sort((a, b) => {
    if (sortBy === "rotation") {
      return (a.rotation?.rank ?? 99) - (b.rotation?.rank ?? 99);
    }
    if (sortBy === "delta") {
      return Math.abs(b.delta ?? 0) - Math.abs(a.delta ?? 0);
    }
    return (b.composite_score ?? -999) - (a.composite_score ?? -999);
  });

  return (
    <div className="sectorScorecard">
      <CycleBanner regime={data.regime} />

      <div className="ssHeader">
        <button className={`ssSort${sortBy === "score" ? " ssSortActive" : ""}`} onClick={() => setSortBy("score")}>By strength</button>
        <button className={`ssSort${sortBy === "rotation" ? " ssSortActive" : ""}`} onClick={() => setSortBy("rotation")}>By momentum</button>
        <button className={`ssSort${sortBy === "delta" ? " ssSortActive" : ""}`} onClick={() => setSortBy("delta")}>By portfolio gap</button>
      </div>

      <div className="ssTable">
        <div className="ssTableHeader">
          <div className="ssColSector">Sector</div>
          <div className="ssColView">View</div>
          <div className="ssColScore">Score</div>
          <div className="ssColVal">Valuation</div>
          <div className="ssColRotation">Rotation</div>
          <div className="ssColWeight">Your weight</div>
        </div>
        {sorted.map((row) => (
          <div key={row.sector}>
            <div
              className={`ssRow${expanded === row.sector ? " ssRowExpanded" : ""}`}
              onClick={() => onSelectSector ? onSelectSector(row.sector) : setExpanded(expanded === row.sector ? null : row.sector)}
            >
              <div className="ssColSector">
                <span className="ssSectorName">{row.sector}</span>
              </div>
              <div className="ssColView">
                <span className={`ssRec ssRec-${row.recommendation || "neutral"}`}>
                  {REC_LABELS[row.recommendation || "neutral"]?.label || "Neutral"}
                </span>
              </div>
              <div className="ssColScore">
                <ScoreBar score={row.composite_score} />
              </div>
              <div className="ssColVal">
                {row.valuations?.median_pe != null ? (
                  <span className="ssVal rd-num">
                    {row.valuations.median_pe.toFixed(0)}×
                    {row.valuations.valuation_label === "cheap" ? " cheap" : row.valuations.valuation_label === "expensive" ? " rich" : ""}
                  </span>
                ) : (
                  <span className="ssValNone">—</span>
                )}
              </div>
              <div className="ssColRotation">
                {row.rotation?.status === "leading" && <span className="ssRotation">Leading</span>}
                {row.rotation?.status === "lagging" && <span className="ssRotation ssRotationLag">Lagging</span>}
              </div>
              <div className="ssColWeight">
                {row.portfolio_weight != null ? (
                  <span className="ssWeight rd-num">
                    {(row.portfolio_weight * 100).toFixed(1)}%
                    {row.delta != null && (
                      <span className="ssDelta rd-num">{fmtPct(row.delta)}</span>
                    )}
                  </span>
                ) : (
                  <span className="ssWeightNone">—</span>
                )}
              </div>
            </div>
            {expanded === row.sector && <SectorDetail row={row} />}
          </div>
        ))}
      </div>

      {/* Portfolio gaps callout */}
      {data.sectors.some((s) => s.recommendation === "overweight" && !s.portfolio_weight) && (
        <div className="ssGaps">
          <div className="ssGapsLabel rd-sechead">Portfolio gaps</div>
          {data.sectors
            .filter((s) => s.recommendation === "overweight" && !s.portfolio_weight)
            .map((s) => (
              <span key={s.sector} className="ssGapChip">{s.sector}</span>
            ))}
        </div>
      )}
    </div>
  );
}
