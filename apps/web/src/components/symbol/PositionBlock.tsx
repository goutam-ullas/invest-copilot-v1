"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/providers/AuthProvider";
import { useFormat } from "@/lib/useFormat";
import UpgradeGate from "@/app/components/UpgradeGate";
import type { UnrealizedGainEntry } from "@/lib/types";
import {
  getEquityGrants, upsertEquityGrant, deleteEquityGrant, type EquityGrant,
} from "@/lib/client";

/**
 * Tax Lots section — Pro-gated, lazy-loaded by SymbolCard via ResearchSection.
 *
 * (The former `PositionBlock` summary-tiles component was removed: its tiles
 * duplicated SymbolHeader's row-3 snapshot, and its Edit/Delete moved to the
 * header top-right via `PositionActions`.)
 */
export function TaxLotsList({
  taxLots, taxLotsLoaded,
}: { taxLots: UnrealizedGainEntry[]; taxLotsLoaded: boolean }) {
  const { planTier } = useAuth();
  const { fmtC } = useFormat();

  return (
    <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
      {!taxLotsLoaded ? (
        <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>
          Loading tax lots...
        </div>
      ) : taxLots.length === 0 ? (
        <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>
          No tax lot data available for this position.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 8 }}>
          {taxLots.slice(0, 10).map((lot: any, i: number) => (
            <div
              key={i}
              style={{
                display: "flex", justifyContent: "space-between",
                padding: "8px 12px",
                background: "var(--bg-inset)",
                borderRadius: 8, border: "1px solid var(--border)", fontSize: "0.78rem",
              }}
            >
              <span>
                {lot.qty} shares @ {fmtC(lot.cost_basis || lot.avg_cost || 0)}
              </span>
              <span style={{ color: lot.term === "long" ? "var(--tone-good)" : "var(--tone-warn)" }}>
                {lot.term === "long" ? "Long-term" : "Short-term"}
                {lot.days_to_lt != null && lot.term !== "long" && ` (${lot.days_to_lt}d to LT)`}
              </span>
              <span style={{
                color: (lot.unrealized_gain ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                fontWeight: 600,
              }}>
                {(lot.unrealized_gain ?? 0) >= 0 ? "+" : ""}{fmtC(lot.unrealized_gain ?? 0)}
              </span>
            </div>
          ))}
        </div>
      )}
    </UpgradeGate>
  );
}


/**
 * Equity grants (RSU / option / ESPP) for this symbol — the tech-worker moat.
 * The broker reports only vested-and-held shares; capturing UNVESTED grants
 * here lets the portfolio review flag the user's TRUE single-name concentration
 * (job + savings in one stock). Free (not Pro-gated) — concentration awareness
 * is core trust value, shown-not-hidden.
 */
export function EquityGrantsSection({ symbol }: { symbol: string }) {
  const sym = (symbol || "").toUpperCase();
  const [grants, setGrants] = useState<EquityGrant[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    grant_type: "rsu", total_shares: "", vested_shares: "", vest_end_date: "",
  });

  const load = async () => {
    try {
      const res = await getEquityGrants();
      setGrants((res?.grants || []).filter((g) => (g.symbol || "").toUpperCase() === sym));
    } catch { /* ignore */ }
    setLoaded(true);
  };
  useEffect(() => { void load(); /* eslint-disable-next-line */ }, [sym]);

  const unvested = grants.reduce(
    (acc, g) => acc + ((g.grant_type || "rsu") === "option"
      ? 0 : Math.max(0, (g.total_shares || 0) - (g.vested_shares || 0))),
    0,
  );

  const submit = async () => {
    const total = parseFloat(form.total_shares);
    if (!Number.isFinite(total) || total <= 0) return;
    setSaving(true);
    try {
      await upsertEquityGrant({
        symbol: sym,
        grant_type: form.grant_type,
        total_shares: total,
        vested_shares: parseFloat(form.vested_shares) || 0,
        vest_end_date: form.vest_end_date || null,
      });
      setForm({ grant_type: "rsu", total_shares: "", vested_shares: "", vest_end_date: "" });
      setAdding(false);
      await load();
    } catch { /* ignore */ }
    setSaving(false);
  };

  const remove = async (id?: number) => {
    if (!id) return;
    await deleteEquityGrant(id).catch(() => {});
    await load();
  };

  const inputStyle: React.CSSProperties = {
    background: "var(--input-bg, var(--bg-inset))", border: "1px solid var(--border)",
    borderRadius: 6, color: "var(--text)", padding: "6px 8px", fontSize: "0.8rem", width: "100%",
  };

  return (
    <div style={{ display: "grid", gap: 10 }}>
      <div style={{ fontSize: "0.8rem", color: "var(--text-2)", lineHeight: 1.5 }}>
        Track unvested {sym} equity (RSUs/ESPP) so Dawo counts your{" "}
        <strong style={{ color: "var(--text)" }}>true</strong> concentration — vested-and-held
        plus what&rsquo;s still to vest. Your broker only shows the former.
      </div>

      {loaded && grants.length > 0 && (
        <div style={{ display: "grid", gap: 6 }}>
          {grants.map((g) => {
            const u = (g.grant_type || "rsu") === "option"
              ? 0 : Math.max(0, (g.total_shares || 0) - (g.vested_shares || 0));
            return (
              <div key={g.id} style={{
                display: "flex", justifyContent: "space-between", alignItems: "center",
                padding: "8px 12px", background: "var(--bg-inset)",
                borderRadius: 8, border: "1px solid var(--border)", fontSize: "0.78rem",
              }}>
                <span style={{ color: "var(--text)" }}>
                  {(g.grant_type || "rsu").toUpperCase()} · {g.total_shares} shares
                  <span style={{ color: "var(--muted)" }}> ({g.vested_shares || 0} vested)</span>
                </span>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
                  {u > 0 && <span style={{ color: "var(--tone-warn)", fontWeight: 600 }}>{u} unvested</span>}
                  <button
                    onClick={() => remove(g.id)}
                    style={{ background: "none", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.9rem" }}
                    aria-label="Delete grant"
                  >✕</button>
                </span>
              </div>
            );
          })}
          {unvested > 0 && (
            <div style={{ fontSize: "0.76rem", color: "var(--muted)" }}>
              {unvested} unvested {sym} shares are counted in your portfolio concentration check.
            </div>
          )}
        </div>
      )}

      {adding ? (
        <div style={{ display: "grid", gap: 8, padding: 12, background: "var(--card2)", borderRadius: 8, border: "1px solid var(--border)" }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <label style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
              Total shares
              <input style={inputStyle} type="number" inputMode="decimal" value={form.total_shares}
                onChange={(e) => setForm({ ...form, total_shares: e.target.value })} placeholder="e.g. 400" />
            </label>
            <label style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
              Vested so far
              <input style={inputStyle} type="number" inputMode="decimal" value={form.vested_shares}
                onChange={(e) => setForm({ ...form, vested_shares: e.target.value })} placeholder="e.g. 100" />
            </label>
            <label style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
              Type
              <select style={inputStyle} value={form.grant_type}
                onChange={(e) => setForm({ ...form, grant_type: e.target.value })}>
                <option value="rsu">RSU</option>
                <option value="espp">ESPP</option>
                <option value="option">Option</option>
              </select>
            </label>
            <label style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
              Fully vested by (optional)
              <input style={inputStyle} type="date" value={form.vest_end_date}
                onChange={(e) => setForm({ ...form, vest_end_date: e.target.value })} />
            </label>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button onClick={submit} disabled={saving}
              style={{ padding: "6px 14px", background: "var(--accent)", color: "#fff", border: "none", borderRadius: 6, fontSize: "0.8rem", fontWeight: 600, cursor: "pointer" }}>
              {saving ? "Saving…" : "Save grant"}
            </button>
            <button onClick={() => setAdding(false)}
              style={{ padding: "6px 14px", background: "none", color: "var(--muted)", border: "1px solid var(--border)", borderRadius: 6, fontSize: "0.8rem", cursor: "pointer" }}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button onClick={() => setAdding(true)}
          style={{ alignSelf: "start", padding: "6px 14px", background: "var(--accent-bg)", color: "var(--accent)", border: "1px solid var(--accent-border)", borderRadius: 6, fontSize: "0.8rem", fontWeight: 600, cursor: "pointer" }}>
          + Add {sym} equity grant
        </button>
      )}
    </div>
  );
}
