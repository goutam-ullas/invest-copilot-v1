"use client";

/**
 * MarketReadCard — B2 polish (holistic-agentic build, 2026-06-29).
 *
 * Surfaces the Top-Down Orchestrator's persisted market read atop the
 * Opportunities "Market backdrop" tab: the regime, favored/avoided sectors, a
 * macro-grounded name shortlist, the thesis, where Dawo differs from consensus,
 * and a market bear case. Sits ABOVE the detailed MacroResearchPanel as the
 * synthesized "so what". Research, not advice.
 */

import type { MarketRead } from "@/lib/client";

const MARKET_READ_MAX_AGE_DAYS = 14;

export function marketReadAgeDays(read: Pick<MarketRead, "run_ts">, nowMs = Date.now()): number | null {
  if (!read.run_ts) return null;
  const ts = Date.parse(String(read.run_ts));
  if (!Number.isFinite(ts)) return null;
  return Math.max(0, (nowMs - ts) / 86_400_000);
}

export function isMarketReadFresh(read: Pick<MarketRead, "run_ts">, nowMs = Date.now()): boolean {
  const age = marketReadAgeDays(read, nowMs);
  return age != null && age <= MARKET_READ_MAX_AGE_DAYS;
}

export function MarketReadCard({
  read,
  onAskDawo,
  onOpenSymbol,
}: {
  read: MarketRead;
  onAskDawo?: (prompt: string) => void;
  onOpenSymbol?: (symbol: string) => void;
}) {
  if (!isMarketReadFresh(read)) {
    return <MarketReadRefreshingNotice read={read} />;
  }
  const regime = (read.regime || "").replace(/_/g, " ");
  return (
    <div
      style={{
        border: "1px solid var(--border)",
        background: "var(--card)",
        borderRadius: 12,
        padding: "14px 16px",
        marginBottom: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.66rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", fontWeight: 600 }}>
          Dawo's market read
        </span>
        {regime && (
          <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)", textTransform: "capitalize" }}>
            {regime}
          </span>
        )}
        {read.regime_confidence && (
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>· {read.regime_confidence} confidence</span>
        )}
      </div>

      {read.thesis && (
        <div style={{ marginTop: 8, fontSize: "0.9rem", color: "var(--text)", lineHeight: 1.45 }}>{read.thesis}</div>
      )}

      <div style={{ display: "flex", gap: 18, flexWrap: "wrap", marginTop: 12 }}>
        {read.favored_sectors?.length > 0 && (
          <Group label="Lean into" tone="var(--tone-good)" items={read.favored_sectors} />
        )}
        {read.avoided_sectors?.length > 0 && (
          <Group label="Avoid" tone="var(--tone-bad)" items={read.avoided_sectors} />
        )}
      </div>

      {read.name_shortlist?.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <div style={{ fontSize: "0.68rem", textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)", marginBottom: 4 }}>
            Shortlist
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {read.name_shortlist.map((sym) => (
              <button
                key={sym}
                type="button"
                onClick={() => onOpenSymbol?.(sym)}
                style={{
                  background: "var(--card2, var(--bg-inset))", border: "1px solid var(--border)",
                  color: "var(--text)", borderRadius: 6, padding: "2px 9px", fontSize: "0.8rem",
                  cursor: onOpenSymbol ? "pointer" : "default", fontFamily: "inherit", fontWeight: 600,
                }}
              >
                {sym}
              </button>
            ))}
          </div>
        </div>
      )}

      {read.variant_vs_consensus && (
        <div style={{ marginTop: 12, fontSize: "0.82rem", color: "var(--text-2)" }}>
          <span style={{ color: "var(--accent, #1A8FD4)", fontWeight: 600 }}>Where we differ: </span>
          {read.variant_vs_consensus}
        </div>
      )}

      {read.market_bear_case && (
        <details style={{ marginTop: 10 }}>
          <summary style={{ cursor: "pointer", fontSize: "0.78rem", color: "var(--muted)" }}>
            What could go wrong (market bear case)
          </summary>
          <div style={{ marginTop: 6, fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.4 }}>
            {read.market_bear_case}
          </div>
        </details>
      )}

      <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 12, flexWrap: "wrap" }}>
        {onAskDawo && (
          <button
            type="button"
            onClick={() => onAskDawo(`Walk me through your market read — why ${regime || "this regime"}, and how should it shape what I buy?`)}
            style={{
              background: "transparent", border: "1px solid var(--border)", color: "var(--text-2)",
              borderRadius: 8, padding: "5px 12px", fontSize: "0.8rem", cursor: "pointer",
              fontFamily: "inherit", fontWeight: 600,
            }}
          >
            Ask Dawo about this →
          </button>
        )}
        <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
          Research, not advice. {read.run_ts ? `Read as of ${String(read.run_ts).slice(0, 10)}.` : ""}
        </span>
      </div>
    </div>
  );
}

function MarketReadRefreshingNotice({ read }: { read: MarketRead }) {
  const age = marketReadAgeDays(read);
  const ageText = age == null
    ? "The last synthesized market read has no dated run."
    : `The last synthesized market read is ${Math.round(age)} days old.`;
  return (
    <div
      style={{
        border: "1px solid var(--border)",
        background: "var(--card)",
        borderRadius: 12,
        padding: "12px 14px",
        marginBottom: 12,
        color: "var(--text-2)",
        fontSize: "0.82rem",
        lineHeight: 1.45,
      }}
    >
      <div style={{ fontSize: "0.66rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", fontWeight: 700, marginBottom: 4 }}>
        Dawo's market read is refreshing
      </div>
      {ageText} Live macro indicators below remain available while the synthesized regime read refreshes.
    </div>
  );
}

function Group({ label, tone, items }: { label: string; tone: string; items: string[] }) {
  return (
    <div style={{ flex: "1 1 0", minWidth: 0 }}>
      <div style={{ fontSize: "0.68rem", textTransform: "uppercase", letterSpacing: "0.04em", color: tone, fontWeight: 600, marginBottom: 4 }}>
        {label}
      </div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        {items.map((s) => (
          <span key={s} style={{ fontSize: "0.8rem", color: "var(--text-2)", border: "1px solid var(--border)", borderRadius: 6, padding: "1px 8px" }}>
            {s}
          </span>
        ))}
      </div>
    </div>
  );
}

export default MarketReadCard;
