"use client";

import { useEffect, useState } from "react";
import { portfolioMonteCarlo } from "@/lib/client";
import { MonteCarloResult } from "./MonteCarloResult";
import { RebalanceOverlayControls, REBALANCE_OVERLAY_DEFAULTS } from "./RebalanceOverlayControls";

type DriftMode = "blended" | "historical";

type Props = {
  onAskDawo?: (question: string) => void;
};

const HORIZON_OPTIONS: { label: string; days: number }[] = [
  { label: "1mo", days: 21 },
  { label: "3mo", days: 63 },
  { label: "6mo", days: 126 },
  { label: "1y", days: 252 },
  { label: "2y", days: 504 },
];

const SIM_OPTIONS: { label: string; n: number }[] = [
  { label: "Fast (1k)", n: 1000 },
  { label: "Standard (5k)", n: 5000 },
];

export function MonteCarloPanel({ onAskDawo }: Props) {
  const [horizonDays, setHorizonDays] = useState(126);
  const [simulations, setSimulations] = useState(1000);
  const [driftMode, setDriftMode] = useState<DriftMode>("blended");
  const [overlay, setOverlay] = useState(REBALANCE_OVERLAY_DEFAULTS);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    const overlayPayload = overlay.enabled && overlay.symbol && overlay.pct > 0
      ? { swap_pct: overlay.pct / 100, target_symbol: overlay.symbol.toUpperCase() }
      : undefined;
    portfolioMonteCarlo("us", horizonDays, simulations, driftMode, overlayPayload)
      .then((res: any) => {
        if (cancelled) return;
        if (!res?.ok && res?.error) {
          setError(res.error);
        } else {
          setData(res);
        }
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || "Simulation failed");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => { cancelled = true; };
  }, [horizonDays, simulations, driftMode, overlay.enabled, overlay.pct, overlay.symbol]);

  return (
    <div className="analysisResultPanel">
      {/* Controls */}
      <div style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", marginBottom: 16 }}>
        <div style={{ display: "flex", gap: 4, padding: 2, background: "rgba(255,255,255,0.04)", borderRadius: 6 }}>
          {HORIZON_OPTIONS.map((opt) => (
            <button
              key={opt.days}
              type="button"
              onClick={() => setHorizonDays(opt.days)}
              style={{
                background: horizonDays === opt.days ? "var(--accent)" : "transparent",
                color: horizonDays === opt.days ? "#fff" : "var(--muted)",
                border: "none",
                borderRadius: 4,
                padding: "5px 10px",
                fontSize: "0.8rem",
                cursor: "pointer",
                fontWeight: 500,
              }}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 4, padding: 2, background: "rgba(255,255,255,0.04)", borderRadius: 6 }}>
          {SIM_OPTIONS.map((opt) => (
            <button
              key={opt.n}
              type="button"
              onClick={() => setSimulations(opt.n)}
              style={{
                background: simulations === opt.n ? "var(--accent)" : "transparent",
                color: simulations === opt.n ? "#fff" : "var(--muted)",
                border: "none",
                borderRadius: 4,
                padding: "5px 10px",
                fontSize: "0.8rem",
                cursor: "pointer",
                fontWeight: 500,
              }}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 4, padding: 2, background: "rgba(255,255,255,0.04)", borderRadius: 6 }}>
          <button
            type="button"
            onClick={() => setDriftMode("blended")}
            title="Blends Dawo's research expected returns with historical means (70/30)"
            style={{
              background: driftMode === "blended" ? "var(--accent)" : "transparent",
              color: driftMode === "blended" ? "#fff" : "var(--muted)",
              border: "none",
              borderRadius: 4,
              padding: "5px 10px",
              fontSize: "0.8rem",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            Research blend
          </button>
          <button
            type="button"
            onClick={() => setDriftMode("historical")}
            title="Pure historical mean drift, no forward-looking research signal"
            style={{
              background: driftMode === "historical" ? "var(--accent)" : "transparent",
              color: driftMode === "historical" ? "#fff" : "var(--muted)",
              border: "none",
              borderRadius: 4,
              padding: "5px 10px",
              fontSize: "0.8rem",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            Historical only
          </button>
        </div>
      </div>

      <RebalanceOverlayControls
        enabled={overlay.enabled}
        pct={overlay.pct}
        symbol={overlay.symbol}
        onChange={setOverlay}
      />

      {loading && (
        <div style={{ padding: "32px 0", textAlign: "center", color: "var(--muted)", fontSize: "0.9rem" }}>
          Running {simulations.toLocaleString()} simulations...
        </div>
      )}

      {error && !loading && (
        <div style={{ padding: "16px 0", color: "var(--tone-bad)", fontSize: "0.9rem" }}>
          {error}
        </div>
      )}

      {!loading && !error && data && (
        <MonteCarloResult data={data} onAskDawo={onAskDawo} />
      )}
    </div>
  );
}
