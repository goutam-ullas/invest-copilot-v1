"use client";

import { useEffect, useState } from "react";
import { portfolioHistoricalReplay, portfolioHistoricalReplayScenarios } from "@/lib/client";
import { HistoricalReplayResult } from "./HistoricalReplayResult";

type Scenario = {
  id: string;
  label: string;
  start: string;
  end: string;
  benchmark_return_pct: number;
};

type Props = {
  onOpenResearch?: (symbol: string) => void;
  initialScenario?: string;
};

const DEFAULT_SCENARIO = "2020_covid";

export function HistoricalReplayPanel({ onOpenResearch, initialScenario }: Props) {
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [selected, setSelected] = useState<string>(initialScenario || DEFAULT_SCENARIO);
  const [mode, setMode] = useState<"named" | "custom">("named");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [overlayEnabled, setOverlayEnabled] = useState(false);
  const [overlayPct, setOverlayPct] = useState(30);
  const [overlaySymbol, setOverlaySymbol] = useState("AGG");
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Load scenario catalog once.
  useEffect(() => {
    let cancelled = false;
    portfolioHistoricalReplayScenarios()
      .then((res) => {
        if (cancelled) return;
        setScenarios(res?.scenarios || []);
      })
      .catch(() => { /* silent — UI still works with hardcoded id */ });
    return () => { cancelled = true; };
  }, []);

  // Fetch replay whenever the selected scenario / window changes.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    const fetch = async () => {
      try {
        let res: any;
        const overlayOpts =
          overlayEnabled && overlaySymbol && overlayPct > 0
            ? { swap_pct: overlayPct / 100, target_symbol: overlaySymbol.toUpperCase() }
            : {};
        if (mode === "custom" && customStart && customEnd) {
          res = await portfolioHistoricalReplay(selected, {
            start: customStart,
            end: customEnd,
            label: `${customStart} to ${customEnd}`,
            ...overlayOpts,
          });
        } else if (mode === "named") {
          res = await portfolioHistoricalReplay(selected, overlayOpts);
        } else {
          setLoading(false);
          return;
        }
        if (cancelled) return;
        if (res?.error) {
          setError(res.error);
        } else {
          setData(res);
        }
      } catch (e: any) {
        if (!cancelled) setError(e?.message || "Failed to run replay");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void fetch();
    return () => { cancelled = true; };
  }, [selected, mode, customStart, customEnd, overlayEnabled, overlayPct, overlaySymbol]);

  return (
    <div className="analysisResultPanel">
      {/* Scenario picker bar */}
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 16 }}>
        <div style={{ display: "flex", gap: 4, padding: 2, background: "rgba(255,255,255,0.04)", borderRadius: 6 }}>
          <button
            type="button"
            onClick={() => setMode("named")}
            style={{
              background: mode === "named" ? "var(--accent)" : "transparent",
              color: mode === "named" ? "#fff" : "var(--muted)",
              border: "none",
              borderRadius: 4,
              padding: "5px 10px",
              fontSize: "0.8rem",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            Named event
          </button>
          <button
            type="button"
            onClick={() => setMode("custom")}
            style={{
              background: mode === "custom" ? "var(--accent)" : "transparent",
              color: mode === "custom" ? "#fff" : "var(--muted)",
              border: "none",
              borderRadius: 4,
              padding: "5px 10px",
              fontSize: "0.8rem",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            Custom range
          </button>
        </div>

        {mode === "named" ? (
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
            disabled={scenarios.length === 0}
            style={{
              background: "rgba(255,255,255,0.04)",
              border: "1px solid rgba(255,255,255,0.1)",
              color: "var(--text)",
              borderRadius: 6,
              padding: "6px 10px",
              fontSize: "0.85rem",
              minWidth: 240,
            }}
          >
            {scenarios.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label} ({s.start.slice(0, 4)})
              </option>
            ))}
            {scenarios.length === 0 && <option value={DEFAULT_SCENARIO}>2020 COVID Crash</option>}
          </select>
        ) : (
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <input
              type="date"
              value={customStart}
              onChange={(e) => setCustomStart(e.target.value)}
              style={{
                background: "rgba(255,255,255,0.04)",
                border: "1px solid rgba(255,255,255,0.1)",
                color: "var(--text)",
                borderRadius: 6,
                padding: "5px 8px",
                fontSize: "0.85rem",
              }}
            />
            <span style={{ color: "var(--muted)", fontSize: "0.85rem" }}>to</span>
            <input
              type="date"
              value={customEnd}
              onChange={(e) => setCustomEnd(e.target.value)}
              style={{
                background: "rgba(255,255,255,0.04)",
                border: "1px solid rgba(255,255,255,0.1)",
                color: "var(--text)",
                borderRadius: 6,
                padding: "5px 8px",
                fontSize: "0.85rem",
              }}
            />
          </div>
        )}
      </div>

      {/* Counterfactual rebalance overlay (Phase B2) */}
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 14, fontSize: "0.85rem" }}>
        <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", color: "var(--muted)" }}>
          <input
            type="checkbox"
            checked={overlayEnabled}
            onChange={(e) => setOverlayEnabled(e.target.checked)}
          />
          Test rebalance:
        </label>
        <input
          type="number"
          min={1}
          max={99}
          value={overlayPct}
          disabled={!overlayEnabled}
          onChange={(e) => setOverlayPct(Math.max(1, Math.min(99, Number(e.target.value) || 0)))}
          style={{
            width: 60,
            background: "rgba(255,255,255,0.04)",
            border: "1px solid rgba(255,255,255,0.1)",
            color: overlayEnabled ? "var(--text)" : "var(--muted)",
            borderRadius: 6,
            padding: "4px 8px",
            fontSize: "0.85rem",
          }}
        />
        <span style={{ color: "var(--muted)" }}>% to</span>
        <select
          value={overlaySymbol}
          disabled={!overlayEnabled}
          onChange={(e) => setOverlaySymbol(e.target.value)}
          style={{
            background: "rgba(255,255,255,0.04)",
            border: "1px solid rgba(255,255,255,0.1)",
            color: overlayEnabled ? "var(--text)" : "var(--muted)",
            borderRadius: 6,
            padding: "4px 8px",
            fontSize: "0.85rem",
          }}
        >
          <option value="AGG">AGG (Bonds)</option>
          <option value="SHY">SHY (Short Treasury)</option>
          <option value="VXUS">VXUS (Intl Equity)</option>
          <option value="GLD">GLD (Gold)</option>
          <option value="TLT">TLT (Long Treasury)</option>
          <option value="BIL">BIL (Cash)</option>
        </select>
      </div>

      {loading && (
        <div style={{ padding: "32px 0", textAlign: "center", color: "var(--muted)", fontSize: "0.9rem" }}>
          Running replay...
        </div>
      )}

      {error && !loading && (
        <div style={{ padding: "16px 0", color: "var(--tone-bad)", fontSize: "0.9rem" }}>
          {error}
        </div>
      )}

      {!loading && !error && data && (
        <HistoricalReplayResult data={data} onOpenResearch={onOpenResearch} />
      )}
    </div>
  );
}
