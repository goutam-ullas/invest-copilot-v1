"use client";

/**
 * Phase 7.55-E4 — shared "Test rebalance" toggle.
 *
 * Originally lived inside HistoricalReplayPanel (B2). Extracted here so
 * MonteCarloPanel and StressTestResult can mount the same controls and
 * users see one consistent counterfactual UI across the three tools.
 *
 * Self-contained — does not own the engine call. Parent component owns
 * the state via `enabled / pct / symbol` props and handles re-fetch on
 * change.
 */

type Props = {
  enabled: boolean;
  pct: number;            // 1-99
  symbol: string;         // e.g. "AGG"
  onChange: (next: { enabled: boolean; pct: number; symbol: string }) => void;
};

const DEFAULT_TARGETS = [
  { value: "AGG",  label: "AGG (Bonds)" },
  { value: "SHY",  label: "SHY (Short Treasury)" },
  { value: "VXUS", label: "VXUS (Intl Equity)" },
  { value: "GLD",  label: "GLD (Gold)" },
  { value: "TLT",  label: "TLT (Long Treasury)" },
  { value: "BIL",  label: "BIL (Cash)" },
];

export function RebalanceOverlayControls({ enabled, pct, symbol, onChange }: Props) {
  return (
    <div style={{
      display: "flex",
      gap: 12,
      alignItems: "center",
      flexWrap: "wrap",
      marginBottom: 14,
      fontSize: "0.85rem",
    }}>
      <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", color: "var(--muted)" }}>
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => onChange({ enabled: e.target.checked, pct, symbol })}
        />
        Test rebalance:
      </label>
      <input
        type="number"
        min={1}
        max={99}
        value={pct}
        disabled={!enabled}
        onChange={(e) => onChange({
          enabled,
          pct: Math.max(1, Math.min(99, Number(e.target.value) || 0)),
          symbol,
        })}
        style={{
          width: 60,
          background: "rgba(255,255,255,0.04)",
          border: "1px solid rgba(255,255,255,0.1)",
          color: enabled ? "var(--text)" : "var(--muted)",
          borderRadius: 6,
          padding: "4px 8px",
          fontSize: "0.85rem",
        }}
      />
      <span style={{ color: "var(--muted)" }}>% to</span>
      <select
        value={symbol}
        disabled={!enabled}
        onChange={(e) => onChange({ enabled, pct, symbol: e.target.value })}
        style={{
          background: "rgba(255,255,255,0.04)",
          border: "1px solid rgba(255,255,255,0.1)",
          color: enabled ? "var(--text)" : "var(--muted)",
          borderRadius: 6,
          padding: "4px 8px",
          fontSize: "0.85rem",
        }}
      >
        {DEFAULT_TARGETS.map((t) => (
          <option key={t.value} value={t.value}>{t.label}</option>
        ))}
      </select>
    </div>
  );
}

export const REBALANCE_OVERLAY_DEFAULTS = {
  enabled: false,
  pct: 30,
  symbol: "AGG",
};
