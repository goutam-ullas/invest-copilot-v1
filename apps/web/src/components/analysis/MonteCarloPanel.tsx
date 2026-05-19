"use client";

import { useCallback, useRef, useState } from "react";
import { portfolioMonteCarlo } from "@/lib/client";
import { MonteCarloResult } from "./MonteCarloResult";
import { RebalanceOverlayControls, REBALANCE_OVERLAY_DEFAULTS } from "./RebalanceOverlayControls";

type DriftMode = "blended" | "historical";

type Props = {
  onAskDawo?: (question: string) => void;
  /**
   * 2026-05-19 — Lets the parent (AnalysisTerminal) close the panel.
   * When provided, a Close button renders on the right of the
   * controls row so the user can dismiss the panel after a sim.
   */
  onClose?: () => void;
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

export function MonteCarloPanel({ onAskDawo, onClose }: Props) {
  const [horizonDays, setHorizonDays] = useState(126);
  const [simulations, setSimulations] = useState(1000);
  const [driftMode, setDriftMode] = useState<DriftMode>("blended");
  const [overlay, setOverlay] = useState(REBALANCE_OVERLAY_DEFAULTS);
  const [data, setData] = useState<any>(null);
  // 2026-05-19 — `loading` starts at false. The user must click
  // `Run simulation` to trigger the fetch. Previously this panel
  // ran a simulation on mount + on every control change, which
  // surprised users opening the panel "to see the controls".
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // AbortController-equivalent: a guard flag on the in-flight request
  // so a later run cancels the previous one in case the user spams.
  const runIdRef = useRef(0);

  const runSimulation = useCallback(() => {
    const runId = ++runIdRef.current;
    setLoading(true);
    setError(null);
    const overlayPayload = overlay.enabled && overlay.symbol && overlay.pct > 0
      ? { swap_pct: overlay.pct / 100, target_symbol: overlay.symbol.toUpperCase() }
      : undefined;
    portfolioMonteCarlo("us", horizonDays, simulations, driftMode, overlayPayload)
      .then((res: any) => {
        if (runId !== runIdRef.current) return;
        if (!res?.ok && res?.error) setError(res.error);
        else setData(res);
      })
      .catch((e: any) => {
        if (runId !== runIdRef.current) return;
        setError(e?.message || "Simulation failed");
      })
      .finally(() => {
        if (runId !== runIdRef.current) return;
        setLoading(false);
      });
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

        {/* 2026-05-19 — explicit Run + Close buttons. Run replaces the
            old auto-run on mount. Close hands control back to the
            parent so the user can dismiss the panel. */}
        <button
          type="button"
          onClick={runSimulation}
          disabled={loading}
          style={{
            marginLeft: "auto",
            background: "var(--accent)",
            color: "#fff",
            border: "none",
            borderRadius: 6,
            padding: "6px 14px",
            fontSize: "0.85rem",
            fontWeight: 600,
            cursor: loading ? "not-allowed" : "pointer",
            opacity: loading ? 0.6 : 1,
          }}
        >
          {loading ? "Running…" : data ? "Re-run" : "Run simulation"}
        </button>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            title="Close Monte Carlo panel"
            style={{
              background: "transparent",
              color: "var(--muted)",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: "6px 12px",
              fontSize: "0.85rem",
              fontWeight: 500,
              cursor: "pointer",
            }}
          >
            Close
          </button>
        )}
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

      {!loading && !error && !data && (
        <div style={{ padding: "24px 0", textAlign: "center", color: "var(--muted)", fontSize: "0.85rem" }}>
          Pick your horizon, simulation count, and drift mode, then{" "}
          <strong style={{ color: "var(--text)" }}>Run simulation</strong>.
        </div>
      )}
    </div>
  );
}
