"use client";

/**
 * CompareScreen — the head-to-head compare overlay (the `#compare/NVDA,AMD`
 * route). CONTROLLED: AppLayout owns the ticker set (single source of truth +
 * sole hash writer) and passes it as `symbols`; add/remove call `onSymsChange`.
 * Once ≥2 tickers are present it fetches the compare matrix from
 * /engines/compare (the existing compare_symbols tool, no chat turn) and renders
 * CompareResultCard. Mirrors SymbolDetailScreen's chrome: own back bar + Esc.
 */
import { useEffect, useState } from "react";
import { compareSymbols } from "@/lib/client";
import { CompareResultCard, type CompareResult } from "@/components/chat/CompareResultCard";
import { LoadingState } from "@/components/shared/LoadingState";

type Props = {
  symbols: string[];
  onSymsChange: (symbols: string[]) => void;
  onBack: () => void;
  onOpenSymbol?: (symbol: string) => void;
};

export function CompareScreen({ symbols, onSymsChange, onBack, onOpenSymbol }: Props) {
  const [draft, setDraft] = useState("");
  const [data, setData] = useState<CompareResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const key = symbols.join(",");

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onBack(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onBack]);

  useEffect(() => {
    if (symbols.length < 2) { setData(null); setError(null); return; }
    let alive = true;
    setData(null);
    setError(null);
    compareSymbols(symbols)
      .then((res) => { if (alive) setData(res); })
      .catch((e) => { if (alive) setError(e?.message || "Compare failed"); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const addDraft = () => {
    const s = draft.trim().toUpperCase();
    setDraft("");
    if (s && !symbols.includes(s) && symbols.length < 8) onSymsChange([...symbols, s]);
  };
  const removeSym = (s: string) => onSymsChange(symbols.filter((x) => x !== s));

  const chip: React.CSSProperties = {
    display: "inline-flex", alignItems: "center", gap: 6,
    padding: "3px 8px", borderRadius: 6, fontSize: "0.8rem", fontWeight: 600,
    background: "var(--accent-bg)", color: "var(--accent)", border: "1px solid var(--accent-border)",
  };

  return (
    <div className="symbolDetailScreen">
      <div style={{
        position: "sticky", top: 0, zIndex: 5,
        display: "flex", alignItems: "center", gap: 10,
        padding: "8px 16px", background: "var(--bg)",
        borderBottom: "1px solid var(--border-soft)",
      }}>
        <button
          onClick={onBack}
          style={{
            display: "inline-flex", alignItems: "center", gap: 6,
            background: "none", border: "none", color: "var(--text-2)",
            cursor: "pointer", fontSize: "0.85rem", fontFamily: "inherit", padding: 0,
          }}
          aria-label="Back"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="15 18 9 12 15 6" /></svg>
          Back
        </button>
        <span style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text)" }}>Compare</span>
      </div>

      <div style={{ padding: "16px", display: "flex", flexDirection: "column", gap: 14 }}>
        {/* Ticker set — add/remove up to 8 (AppLayout-owned). */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {symbols.map((s) => (
            <span key={s} style={chip}>
              {s}
              <button onClick={() => removeSym(s)} aria-label={`Remove ${s}`}
                style={{ background: "none", border: "none", color: "inherit", cursor: "pointer", fontSize: "0.9rem", padding: 0, lineHeight: 1 }}>×</button>
            </span>
          ))}
          {symbols.length < 8 && (
            <input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") addDraft(); }}
              onBlur={addDraft}
              placeholder="+ ticker"
              maxLength={6}
              style={{
                width: 90, padding: "4px 8px", fontSize: "0.8rem", textTransform: "uppercase",
                background: "var(--input-bg, var(--bg-inset))", border: "1px solid var(--border)",
                borderRadius: 6, color: "var(--text)",
              }}
            />
          )}
        </div>

        {error ? (
          <div style={{ fontSize: "0.85rem", color: "var(--tone-bad)" }}>
            Couldn&apos;t load the comparison{error ? `: ${error}` : ""}.
          </div>
        ) : symbols.length < 2 ? (
          <div style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
            Add at least one more ticker to compare {symbols[0] ? `with ${symbols[0]}` : "head-to-head"}.
          </div>
        ) : !data ? (
          <LoadingState message={`Comparing ${symbols.join(", ")}…`} variant="card" showProgress />
        ) : (
          <CompareResultCard data={data} onOpenResearch={onOpenSymbol} />
        )}
      </div>
    </div>
  );
}
