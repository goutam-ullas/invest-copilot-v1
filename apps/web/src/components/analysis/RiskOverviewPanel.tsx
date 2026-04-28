"use client";

import { useEffect, useState } from "react";
import { portfolioRiskOverview } from "@/lib/client";
import { useFormat } from "@/lib/useFormat";
import { InfoTooltip, MethodologyCard, Interpretation } from "./RiskGlossary";

/**
 * Phase 7.55-E2 — unified Risk Overview panel.
 *
 * Closes the "three separate calculators" gap. One landing surface
 * shows the three lenses (stress / Monte Carlo / historical replay)
 * side-by-side with a synthesized headline + narrative + per-lens
 * "Open full" link to the dedicated panel.
 */

type Props = {
  onSwitchModule?: (id: string) => void;
};

type Lenses = {
  stress: any;
  mc: any;
  replay: any;
  summary: { headline: string; narrative: string; narrative_lines: string[] };
};

export function RiskOverviewPanel({ onSwitchModule }: Props) {
  const { fmtC } = useFormat();
  const fc = (v: number) => fmtC(v, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 });
  const [data, setData] = useState<Lenses | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    portfolioRiskOverview({ horizonDays: 126, historicalScenario: "2020_covid" })
      .then((res: any) => {
        if (cancelled) return;
        if (!res?.ok) {
          setError(res?.error || "Risk overview failed.");
          return;
        }
        setData(res);
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || "Risk overview failed.");
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (loading) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Risk Overview</h3>
        <div style={{ padding: "32px 0", textAlign: "center", color: "var(--muted)", fontSize: "0.9rem" }}>
          Running stress test, Monte Carlo, and historical replay in parallel...
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Risk Overview</h3>
        <div style={{ color: "var(--tone-bad)", fontSize: "0.9rem" }}>{error}</div>
      </div>
    );
  }

  const stress = data?.stress;
  const mc = data?.mc;
  const replay = data?.replay;
  const summary = data?.summary;

  const probLossPct = mc?.prob_loss != null ? Math.round((mc.prob_loss as number) * 100) : null;

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle">Risk Overview</h3>
      {summary?.headline && (
        <p className="analysisResultDesc" style={{ fontSize: "0.95rem", marginBottom: 4 }}>
          <strong>{summary.headline}</strong>
        </p>
      )}
      {summary?.narrative && (
        <p className="analysisResultDesc" style={{ marginBottom: 12 }}>
          {summary.narrative}
        </p>
      )}

      <MethodologyCard>
        Three lenses run in parallel: <InfoTooltip term="stress_test" /> (worst-case scenario shock),
        <InfoTooltip term="monte_carlo" /> (probabilistic 6-month range), and{" "}
        <InfoTooltip term="historical_replay" /> (your CURRENT holdings replayed through a real past
        crisis). Each "Open full" link drops you into the dedicated panel for deeper analysis.
      </MethodologyCard>

      <div style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))",
        gap: 12,
        marginBottom: 16,
      }}>
        {/* Stress lens */}
        <div style={{
          padding: 14,
          background: "rgba(255,255,255,0.03)",
          border: "1px solid rgba(255,255,255,0.08)",
          borderRadius: 8,
        }}>
          <div style={{ fontSize: "0.7rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", marginBottom: 6 }}>
            Stress test
          </div>
          {stress?.worst_loss_pct != null ? (
            <>
              <div style={{ fontSize: "1.5rem", fontWeight: 700, color: "var(--tone-bad)" }}>
                {(stress.worst_loss_pct as number).toFixed(1)}%
              </div>
              <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>
                {stress.worst_scenario_label || "worst scenario"}
              </div>
              <Interpretation>Worst across all stress scenarios</Interpretation>
            </>
          ) : (
            <div style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Unavailable</div>
          )}
          {onSwitchModule && (
            <button
              type="button"
              onClick={() => onSwitchModule("stress_test")}
              style={{
                marginTop: 8,
                background: "none",
                border: "none",
                color: "var(--accent)",
                cursor: "pointer",
                padding: 0,
                fontSize: "0.78rem",
              }}
            >
              Open full stress test →
            </button>
          )}
        </div>

        {/* MC lens */}
        <div style={{
          padding: 14,
          background: "rgba(255,255,255,0.03)",
          border: "1px solid rgba(255,255,255,0.08)",
          borderRadius: 8,
        }}>
          <div style={{ fontSize: "0.7rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", marginBottom: 6 }}>
            Monte Carlo (6mo)
          </div>
          {mc && probLossPct != null ? (
            <>
              <div style={{ fontSize: "1.5rem", fontWeight: 700, color: probLossPct > 40 ? "var(--tone-bad)" : "var(--tone-warn)" }}>
                {probLossPct}%
              </div>
              <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>
                <InfoTooltip term="prob_loss" label="probability of loss" />
              </div>
              <Interpretation>
                Worst 5%: {(mc.p5_return_pct as number)?.toFixed(0) ?? "—"}% · Median:{" "}
                {(mc.median_return_pct as number) >= 0 ? "+" : ""}{(mc.median_return_pct as number)?.toFixed(0) ?? "—"}%
              </Interpretation>
            </>
          ) : (
            <div style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Unavailable</div>
          )}
          {onSwitchModule && (
            <button
              type="button"
              onClick={() => onSwitchModule("monte_carlo")}
              style={{
                marginTop: 8,
                background: "none",
                border: "none",
                color: "var(--accent)",
                cursor: "pointer",
                padding: 0,
                fontSize: "0.78rem",
              }}
            >
              Open full Monte Carlo →
            </button>
          )}
        </div>

        {/* Replay lens */}
        <div style={{
          padding: 14,
          background: "rgba(255,255,255,0.03)",
          border: "1px solid rgba(255,255,255,0.08)",
          borderRadius: 8,
        }}>
          <div style={{ fontSize: "0.7rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", marginBottom: 6 }}>
            Historical replay
          </div>
          {replay?.portfolio_return_pct != null ? (
            <>
              <div style={{
                fontSize: "1.5rem",
                fontWeight: 700,
                color: (replay.portfolio_return_pct as number) >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
              }}>
                {(replay.portfolio_return_pct as number) >= 0 ? "+" : ""}
                {(replay.portfolio_return_pct as number).toFixed(1)}%
              </div>
              <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>
                {replay.scenario || "historical scenario"}
              </div>
              <Interpretation>
                {replay.max_drawdown_pct != null && (
                  <>Max DD: {(replay.max_drawdown_pct as number).toFixed(0)}%</>
                )}
                {replay.time_to_recover_days != null && (
                  <> · ~{Math.round((replay.time_to_recover_days as number) / 21)} months to recover</>
                )}
              </Interpretation>
            </>
          ) : (
            <div style={{ color: "var(--muted)", fontSize: "0.85rem" }}>Unavailable</div>
          )}
          {onSwitchModule && (
            <button
              type="button"
              onClick={() => onSwitchModule("historical_replay")}
              style={{
                marginTop: 8,
                background: "none",
                border: "none",
                color: "var(--accent)",
                cursor: "pointer",
                padding: 0,
                fontSize: "0.78rem",
              }}
            >
              Open full Historical Replay →
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
