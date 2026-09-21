"use client";

import { useEffect, useState, useMemo } from "react";
import { ipoCalendar, ipoResearch, ipoS1Filings, ipoWatchlist } from "@/lib/client";
import type { IpoCalendarEntry, IpoCalendarResponse, IpoResearch, IpoWatchlistEntry } from "@/lib/types";
import { IpoResearchCard } from "./IpoResearchCard";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";
import { Card } from "@/components/ds/Card";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onAskDawo?: (prompt: string) => void;
};

function fmtDate(d: string | null | undefined): string {
  if (!d) return "TBD";
  try {
    return new Date(d + "T00:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" });
  } catch {
    return d;
  }
}

function fmtMoney(v: number | null | undefined): string {
  if (v == null) return "—";
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}

function statusBadge(s: string): { label: string; color: string } {
  switch (s) {
    case "upcoming": return { label: "Upcoming", color: "#a78bfa" };
    case "priced": return { label: "Priced", color: "var(--tone-good)" };
    case "trading": return { label: "Trading", color: "var(--accent, #1A8FD4)" };
    case "withdrawn": return { label: "Withdrawn", color: "var(--tone-bad)" };
    default: return { label: s, color: "var(--muted)" };
  }
}

function isNoisyIpoEntry(entry: IpoCalendarEntry): boolean {
  const text = `${entry.symbol || ""} ${entry.company_name || ""}`.toLowerCase();
  return /\b(etf|fund|trust|warrant|warrants|right|rights|unit|units|note|notes)\b/.test(text);
}

export function IpoPanel({ onOpenResearch, onAskDawo }: Props) {
  const { planTier } = useAuth();
  const isPro = planTier === "pro" || planTier === "investor" || planTier === "advisor";

  const [calData, setCalData] = useState<IpoCalendarResponse | null>(null);
  const [calLoading, setCalLoading] = useState(true);
  const [researchMap, setResearchMap] = useState<Record<string, IpoResearch>>({});
  const [researchLoading, setResearchLoading] = useState(false);
  const [watchlistEntries, setWatchlistEntries] = useState<IpoWatchlistEntry[]>([]);
  const [s1Entries, setS1Entries] = useState<IpoCalendarEntry[]>([]);

  useEffect(() => {
    let cancelled = false;
    setCalLoading(true);
    ipoCalendar(90, 90)
      .then((r) => { if (!cancelled) setCalData(r); })
      .catch(() => { if (!cancelled) setCalData(null); })
      .finally(() => { if (!cancelled) setCalLoading(false); });
    ipoWatchlist()
      .then((r: any) => { if (!cancelled) setWatchlistEntries(Array.isArray(r?.entries) ? r.entries : Array.isArray(r) ? r : []); })
      .catch(() => {});
    ipoS1Filings()
      .then((r: any) => { if (!cancelled) setS1Entries(Array.isArray(r?.filings) ? r.filings : Array.isArray(r) ? r : []); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  // Load research for each symbol in the calendar (Pro only)
  useEffect(() => {
    if (!calData || !isPro) return;
    const allSymbols = [
      ...(calData.upcoming || []),
      ...(calData.recent || []),
    ].filter((entry) => !isNoisyIpoEntry(entry)).map((e) => e.symbol);
    const unique = [...new Set(allSymbols)];
    if (unique.length === 0) return;

    let cancelled = false;
    setResearchLoading(true);

    Promise.allSettled(
      unique.map((sym) =>
        ipoResearch(sym)
          .then((r) => ({ symbol: sym, data: r }))
          .catch(() => null)
      )
    ).then((results) => {
      if (cancelled) return;
      const map: Record<string, IpoResearch> = {};
      for (const r of results) {
        if (r.status === "fulfilled" && r.value?.data) {
          map[r.value.symbol] = r.value.data;
        }
      }
      setResearchMap(map);
      setResearchLoading(false);
    });

    return () => { cancelled = true; };
  }, [calData, isPro]);

  const upcomingRaw = useMemo(() => calData?.upcoming || [], [calData]);
  const recentRaw = useMemo(() => calData?.recent || [], [calData]);
  const upcoming = useMemo(() => upcomingRaw.filter((entry) => !isNoisyIpoEntry(entry)), [upcomingRaw]);
  const recent = useMemo(() => recentRaw.filter((entry) => !isNoisyIpoEntry(entry)), [recentRaw]);
  const s1DisplayEntries = useMemo(() => s1Entries.filter((entry) => !isNoisyIpoEntry(entry)), [s1Entries]);
  const researchedSymbols = useMemo(() => Object.keys(researchMap), [researchMap]);

  // Calendar entry lookup
  const calLookup = useMemo(() => {
    const m: Record<string, IpoCalendarEntry> = {};
    for (const e of [...upcoming, ...recent]) m[e.symbol] = e;
    return m;
  }, [upcoming, recent]);

  const radarEntries = useMemo(() =>
    watchlistEntries.filter(e => e.stage !== "listed"),
  [watchlistEntries]);

  return (
    <div style={{ marginTop: 12 }}>
      {/* Section 0a: Pre-IPO Radar (curated watchlist) */}
      {radarEntries.length > 0 && (
        <div style={{ marginBottom: 24 }}>
          <h3 className="rd-sechead" style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)", margin: "0 0 10px", display: "flex", alignItems: "center", gap: 8 }}>
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: "var(--tone-warn, #f59e0b)", flexShrink: 0 }} />
            Pre-IPO Radar
            <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 500, color: "var(--muted)" }}>
              ({radarEntries.length} tracked)
            </span>
          </h3>
          <div style={{
            display: "flex", gap: 10, overflowX: "auto", paddingBottom: 8,
            scrollSnapType: "x mandatory",
          }}>
            {radarEntries.map((entry) => (
              <WatchlistCard key={entry.company_name} entry={entry} />
            ))}
          </div>
        </div>
      )}

      {/* Section 0b: S-1 Filed (auto-detected) */}
      {s1DisplayEntries.length > 0 && (
        <div style={{ marginBottom: 24 }}>
          <h3 className="rd-sechead" style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)", margin: "0 0 10px", display: "flex", alignItems: "center", gap: 8 }}>
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: "var(--tone-info, #60a5fa)", flexShrink: 0 }} />
            S-1 Filed
            <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 500, color: "var(--muted)" }}>
              ({s1DisplayEntries.length} detected)
            </span>
          </h3>
          <div style={{
            display: "flex", gap: 10, overflowX: "auto", paddingBottom: 8,
            scrollSnapType: "x mandatory",
          }}>
            {s1DisplayEntries.map((ipo) => (
              <CalendarCard
                key={ipo.symbol}
                ipo={ipo}
                hasResearch={!!researchMap[ipo.symbol]}
                onClick={() => onOpenResearch(ipo.symbol)}
              />
            ))}
          </div>
        </div>
      )}

      {/* Section 1: IPO Calendar strip */}
      <div style={{ marginBottom: 24 }}>
        <h3 className="rd-sechead" style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)", margin: "0 0 10px", display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ width: 8, height: 8, borderRadius: "50%", background: "#a78bfa", flexShrink: 0 }} />
          IPO Calendar
          {upcoming.length > 0 && (
            <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 500, color: "var(--muted)" }}>
              ({upcoming.length} upcoming)
            </span>
          )}
        </h3>
        {calLoading ? (
          <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
            Loading IPO calendar...
          </div>
        ) : upcoming.length === 0 ? (
          <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)" }}>
            No upcoming IPOs in the next 90 days.
          </div>
        ) : (
          <div style={{
            display: "flex", gap: 10, overflowX: "auto", paddingBottom: 8,
            scrollSnapType: "x mandatory",
          }}>
            {upcoming.map((ipo) => (
              <CalendarCard
                key={ipo.symbol}
                ipo={ipo}
                hasResearch={!!researchMap[ipo.symbol]}
                onClick={() => onOpenResearch(ipo.symbol)}
              />
            ))}
          </div>
        )}
      </div>

      {/* Section 2: Researched IPOs (Pro-gated) */}
      <div style={{ marginBottom: 24 }}>
        <h3 className="rd-sechead" style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)", margin: "0 0 10px", display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ width: 8, height: 8, borderRadius: "50%", background: "#a78bfa", flexShrink: 0 }} />
          IPO Research
          {researchedSymbols.length > 0 && (
            <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 500, color: "var(--muted)" }}>
              ({researchedSymbols.length} analyzed)
            </span>
          )}
        </h3>
        {!isPro ? (
          <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
            <div style={{ minHeight: 200 }} />
          </UpgradeGate>
        ) : researchLoading ? (
          <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
            Loading IPO research...
          </div>
        ) : researchedSymbols.length === 0 ? (
          <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)" }}>
            No IPO research available yet. Research is generated automatically for upcoming IPOs with S-1 filings.
          </div>
        ) : (
          <div className="researchCardGrid">
            {researchedSymbols.map((sym) => (
              <IpoResearchCard
                key={sym}
                research={researchMap[sym]}
                calendarEntry={calLookup[sym]}
                onOpenResearch={onOpenResearch}
                onAskDawo={onAskDawo}
              />
            ))}
          </div>
        )}
      </div>

      {/* Section 3: Recently IPO'd (tracking window) */}
      {recent.length > 0 && (
        <div>
          <h3 className="rd-sechead" style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)", margin: "0 0 10px", display: "flex", alignItems: "center", gap: 8 }}>
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: "var(--accent, #1A8FD4)", flexShrink: 0 }} />
            Recently IPO'd
            <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 500, color: "var(--muted)" }}>
              (last 90 days)
            </span>
          </h3>
          <div style={{
            display: "flex", gap: 10, overflowX: "auto", paddingBottom: 8,
            scrollSnapType: "x mandatory",
          }}>
            {recent.map((ipo) => (
              <CalendarCard
                key={ipo.symbol}
                ipo={ipo}
                hasResearch={!!researchMap[ipo.symbol]}
                onClick={() => onOpenResearch(ipo.symbol)}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function CalendarCard({ ipo, hasResearch, onClick }: {
  ipo: IpoCalendarEntry;
  hasResearch: boolean;
  onClick: () => void;
}) {
  const st = statusBadge(ipo.status);

  return (
    <div
      onClick={onClick}
      style={{
        minWidth: 180, maxWidth: 220, flexShrink: 0,
        scrollSnapAlign: "start",
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 10,
        padding: "14px 16px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(167,139,250,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 6 }}>
        <span style={{ fontSize: "0.88rem", fontWeight: 700, color: "var(--text)" }}>{ipo.symbol}</span>
        <span className="rd-sechead" style={{ fontSize: "0.55rem", fontWeight: 700, color: st.color, letterSpacing: "0.04em", textTransform: "uppercase" }}>
          {st.label}
        </span>
      </div>
      {ipo.company_name && (
        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 8, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {ipo.company_name}
        </div>
      )}
      <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: "0.68rem" }}>
        <div style={{ display: "flex", justifyContent: "space-between" }}>
          <span style={{ color: "var(--muted)" }}>Date</span>
          <span className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>{fmtDate(ipo.ipo_date)}</span>
        </div>
        {ipo.sector && (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Sector</span>
            <span style={{ color: "var(--text)" }}>{ipo.sector}</span>
          </div>
        )}
        {ipo.offer_price ? (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Offer</span>
            <span className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>${ipo.offer_price.toFixed(2)}</span>
          </div>
        ) : ipo.price_range_low && ipo.price_range_high ? (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Range</span>
            <span className="rd-num" style={{ color: "var(--text)" }}>${ipo.price_range_low}–${ipo.price_range_high}</span>
          </div>
        ) : null}
        {ipo.market_cap_at_ipo && (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Mkt Cap</span>
            <span className="rd-num" style={{ color: "var(--text)" }}>{fmtMoney(ipo.market_cap_at_ipo)}</span>
          </div>
        )}
      </div>
      {hasResearch && (
        <div style={{ marginTop: 8, fontSize: "0.62rem", fontWeight: 700, color: "#a78bfa", letterSpacing: "0.04em" }}>
          Research available &rarr;
        </div>
      )}
    </div>
  );
}

function stageBadge(stage: string): { label: string; color: string } {
  switch (stage) {
    case "s1_filed": return { label: "S-1 Filed", color: "var(--tone-info, #60a5fa)" };
    case "confidential_filing": return { label: "Confidential", color: "var(--tone-warn, #f59e0b)" };
    case "rumored": return { label: "Rumored", color: "var(--muted)" };
    default: return { label: stage, color: "var(--muted)" };
  }
}

function WatchlistCard({ entry }: { entry: IpoWatchlistEntry }) {
  const st = stageBadge(entry.stage);

  return (
    <Card
      gap={0}
      style={{
        minWidth: 200, maxWidth: 240, flexShrink: 0,
        scrollSnapAlign: "start",
        borderRadius: 10,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 6 }}>
        <span style={{ fontSize: "0.88rem", fontWeight: 700, color: "var(--text)" }}>
          {entry.company_name}
        </span>
        <span className="rd-sechead" style={{
          fontSize: "0.55rem", fontWeight: 700, color: st.color,
          letterSpacing: "0.04em", textTransform: "uppercase", flexShrink: 0, marginLeft: 6,
        }}>
          {st.label}
        </span>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: "0.68rem" }}>
        {entry.sector && (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Sector</span>
            <span style={{ color: "var(--text)" }}>{entry.sector}</span>
          </div>
        )}
        {entry.last_private_valuation != null && (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Valuation</span>
            <span className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>{fmtMoney(entry.last_private_valuation)}</span>
          </div>
        )}
        {entry.estimated_timeline && (
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span style={{ color: "var(--muted)" }}>Timeline</span>
            <span style={{ color: "var(--text)" }}>{entry.estimated_timeline}</span>
          </div>
        )}
      </div>
      {entry.notes && (
        <div style={{
          marginTop: 8, fontSize: "0.62rem", color: "var(--muted)",
          lineHeight: 1.4, overflow: "hidden",
          display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical",
        }}>
          {entry.notes}
        </div>
      )}
    </Card>
  );
}
