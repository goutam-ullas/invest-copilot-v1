"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import {
  analystResearch, stockForensic, stockCatalysts,
  fetchEtfReference, filingSentiment, stockInsider, stockForwardModel,
  fetchPriceSnapshot,
} from "@/lib/client";
import type { ForensicSignalsResponse, CatalystItem, FilingSentimentResponse } from "@/lib/types";
import { InfoTooltip } from "@/components/shared/InfoTooltip";
import { LoadingState } from "@/components/shared/LoadingState";
import { useFormat } from "@/lib/useFormat";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";
import { signalLabel, signalColor, scoreColor, getSignalDisplayLabel, fmtMktCap } from "@/lib/signals";
import { VerdictHero } from "./VerdictHero";
import { ResearchSection } from "./ResearchSection";
import { ResearchNav } from "./ResearchNav";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";

// ── Types ────────────────────────────────────────────────────────────────────

type Props = {
  symbol: string;
  context?: ResearchContext | null;
  onAskDawo?: (prompt: string) => void;
};

type NavItem = { id: string; label: string; proOnly?: boolean };

const NAV_ITEMS: NavItem[] = [
  { id: "verdict", label: "Verdict" },
  { id: "thesis", label: "Thesis" },
  { id: "assessment", label: "Assessment" },
  { id: "signals", label: "Signals" },
  { id: "metrics", label: "Metrics" },
  { id: "evidence", label: "Evidence" },
  { id: "forensic", label: "Forensic", proOnly: true },
  { id: "consensus", label: "Consensus", proOnly: true },
  { id: "sentiment", label: "Sentiment", proOnly: true },
  { id: "catalysts", label: "Catalysts" },
  { id: "monitoring", label: "Monitor" },
];

// ── Component ────────────────────────────────────────────────────────────────

export function StockResearchCardV2({ symbol, context, onAskDawo }: Props) {
  const { fmtC } = useFormat();
  const { planTier } = useAuth();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [activeNav, setActiveNav] = useState("verdict");

  // Lazy-loaded secondary data
  const [forensic, setForensic] = useState<ForensicSignalsResponse | null>(null);
  const [catalysts, setCatalysts] = useState<CatalystItem[]>([]);
  const [sentiment, setSentiment] = useState<FilingSentimentResponse | null>(null);
  const [insider, setInsider] = useState<any>(null);
  const [forwardModel, setForwardModel] = useState<any>(null);
  const [isEtf, setIsEtf] = useState(false);

  // Track which secondary fetches have been triggered
  const fetched = useRef<Set<string>>(new Set());

  // Phase 2: Primary fetch
  useEffect(() => {
    setLoading(true);
    fetched.current.clear();

    Promise.allSettled([
      analystResearch(symbol),
      fetchEtfReference(symbol),
    ]).then(([r, e]) => {
      setData(r.status === "fulfilled" ? r.value : null);
      setIsEtf(!!(e.status === "fulfilled" && e.value));
      setLoading(false);

      // Fallback price snapshot
      const resData = r.status === "fulfilled" ? (r.value as any) : null;
      const ps = resData?.price_snapshot || resData?.research?.price_snapshot || {};
      if (resData?.research && ps.beta == null && ps["52w_high"] == null) {
        fetchPriceSnapshot(symbol).then((snap) => {
          if (snap?.ok && snap.price_snapshot) {
            setData((prev: any) => prev ? { ...prev, price_snapshot: { ...ps, ...snap.price_snapshot } } : prev);
          }
        }).catch(() => {});
      }
    });
  }, [symbol]);

  // Phase 3: Lazy loaders
  const lazyLoad = useCallback((section: string) => {
    if (fetched.current.has(section)) return;
    fetched.current.add(section);

    switch (section) {
      case "forensic":
        stockForensic(symbol).then(setForensic).catch(() => {});
        break;
      case "catalysts":
        stockCatalysts(symbol).then((c) => setCatalysts(Array.isArray(c) ? c : [])).catch(() => {});
        break;
      case "sentiment":
        filingSentiment(symbol).then(setSentiment).catch(() => {});
        break;
      case "insider":
        stockInsider(symbol).then(setInsider).catch(() => {});
        break;
      case "forward":
        stockForwardModel(symbol).then(setForwardModel).catch(() => {});
        break;
    }
  }, [symbol]);

  // Intersection observer callback for nav
  const handleIntersect = useCallback((id: string, isIntersecting: boolean) => {
    if (isIntersecting) setActiveNav(id);
  }, []);

  // Loading state
  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }

  if (!data?.research) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No research available</div>
        <div style={{ fontSize: "0.88rem" }}>Analysis for {symbol} hasn&apos;t been generated yet. Ask Dawo to analyze it.</div>
      </div>
    );
  }

  // Extract data
  const research = data.research;
  const narrative = data.narrative || {};
  const ck = research.checklist_json || {};
  const price = data.price_snapshot?.price || research.price_snapshot?.price || data.price_snapshot?.close;
  const dayChange = data.price_snapshot?.change_pct_1d ?? null;
  const target = data.target_range || research.target_range;
  const upside = data.upside_pct ?? research.upside_pct;
  const conviction = research.conviction ?? null;
  const scorecard = data.scorecard || {};
  const thesisText = narrative.thesis || research.thesis || "";
  const whyNow = data.why_now || research.why_now || context?.why_now || "";
  const debate = data.debate;
  const scenarios = data.scenarios || ck.scenarios;
  const bullCases = narrative.bull_cases || debate?.adjudication?.bull_cases || [];
  const bearCases = narrative.bear_cases || debate?.adjudication?.bear_cases || [];
  const probabilityBull = debate?.adjudication?.probability_bull ?? null;
  const primaryRisk = debate?.adjudication?.primary_risk ?? narrative.risks ?? ck?.primary_risk ?? null;
  const keyDisagreements: string[] = debate?.adjudication?.key_disagreements ?? [];
  const quotes = narrative.quotes || [];
  const signals = data.signals || ck.signals_merged || {};
  const monitoring = data.monitoring || ck.monitoring;
  const forensicData = data.forensic || (forensic ? { beneish_m: forensic.beneish_m, beneish_flag: forensic.beneish_flag, piotroski_f: forensic.piotroski_f } : null);

  // Valuation metrics
  const vm: Record<string, any> = {};
  const sources = [data.valuation || {}, data.price_snapshot || {}, ck];
  for (const src of sources) {
    for (const [k, v] of Object.entries(src)) {
      if (v != null && vm[k] == null) vm[k] = v;
    }
  }

  const hasScenarios = scenarios && (scenarios.bear || scenarios.base || scenarios.bull);

  // Filter nav items based on available data
  const visibleNav = NAV_ITEMS.filter((item) => {
    if (item.id === "evidence" && quotes.length === 0) return false;
    if (item.id === "consensus" && ck?.sell_side_pt == null) return false;
    if (item.id === "monitoring" && !monitoring) return false;
    return true;
  });

  return (
    <div>
      {/* Sticky navigation */}
      <ResearchNav items={visibleNav} activeId={activeNav} onNavigate={setActiveNav} />

      {/* Section 1: Verdict Hero */}
      <div id="verdict">
        <VerdictHero
          symbol={symbol}
          name={research.name}
          sector={research.sector}
          industry={research.industry}
          price={price ? Number(price) : null}
          dayChangePct={dayChange}
          view={research.view}
          conviction={conviction}
          upsidePct={upside}
          targetBase={target?.base ?? target?.mid}
          scorecard={scorecard}
          isEtf={isEtf}
          context={context}
        />
      </div>

      {/* Section 2: Thesis */}
      {thesisText && (
        <ResearchSection id="thesis" title="Investment Thesis" onIntersect={handleIntersect}>
          {thesisText.split("\n").map((line: string, i: number) => (
            <p key={i} style={{ fontSize: "0.88rem", lineHeight: 1.7, color: "var(--text)", margin: "0 0 10px" }}>
              {line}
            </p>
          ))}
          {whyNow && (
            <div style={{ padding: "12px 16px", background: "rgba(26,143,212,0.06)", borderRadius: 8, border: "1px solid rgba(26,143,212,0.15)", marginTop: 12 }}>
              <div style={{ fontSize: "0.68rem", color: "var(--accent, #1A8FD4)", fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 5 }}>Why Now</div>
              <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.6 }}>{whyNow}</div>
            </div>
          )}
        </ResearchSection>
      )}

      {/* Section 3: Analyst Assessment */}
      {(hasScenarios || bullCases.length > 0 || bearCases.length > 0 || probabilityBull != null || primaryRisk) && (
        <ResearchSection id="assessment" title="Analyst Assessment" onIntersect={handleIntersect}>
          {/* Probability gauge */}
          {probabilityBull != null && (() => {
            const pct = Math.round(probabilityBull * 100);
            return (
              <div style={{ marginBottom: 20 }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                  <span style={{ fontSize: "0.72rem", color: "#4ade80", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Bull {pct}%</span>
                  <span style={{ fontSize: "0.72rem", color: "#f87171", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Bear {100 - pct}%</span>
                </div>
                <div style={{ display: "flex", height: 8, borderRadius: 4, overflow: "hidden", background: "rgba(248,113,113,0.25)" }}>
                  <div style={{ width: `${pct}%`, background: "linear-gradient(90deg, rgba(74,222,128,0.7), rgba(74,222,128,0.3))", borderRadius: "4px 0 0 4px" }} />
                </div>
              </div>
            );
          })()}

          {/* Scenarios */}
          {hasScenarios && (
            <div style={{ marginBottom: 20 }}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
                {[
                  { key: "bull", label: "Bull", color: "var(--tone-good)", scenario: scenarios.bull },
                  { key: "base", label: "Base", color: "var(--accent)", scenario: scenarios.base },
                  { key: "bear", label: "Bear", color: "var(--tone-bad)", scenario: scenarios.bear },
                ].map(({ key, label, color, scenario }) => scenario && (
                  <div key={key} style={{ background: `${color}0a`, border: `1px solid ${color}22`, borderRadius: 10, padding: "14px 12px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.66rem", color, fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 8 }}>{label}</div>
                    {scenario.price != null && (
                      <div style={{ fontSize: "1.2rem", fontWeight: 700, color, marginBottom: 4, letterSpacing: "-0.02em" }}>
                        {fmtC(Number(scenario.price), undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
                      </div>
                    )}
                    {scenario.weight != null && (
                      <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 8 }}>
                        Prob: <span style={{ color, fontWeight: 600 }}>{Math.round(scenario.weight * 100)}%</span>
                      </div>
                    )}
                    {scenario.trigger && (
                      <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5, borderTop: "1px solid rgba(255,255,255,0.06)", paddingTop: 8 }}>{scenario.trigger}</div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Bull vs Bear cases */}
          {(bullCases.length > 0 || bearCases.length > 0) && (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 20, marginBottom: keyDisagreements.length > 0 || primaryRisk ? 20 : 0 }}>
              {bullCases.length > 0 && (
                <div>
                  <div style={{ fontSize: "0.72rem", color: "var(--tone-good)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 12 }}>Bull cases</div>
                  {bullCases.map((c: any, i: number) => (
                    <div key={i} style={{ marginBottom: 14, display: "flex", gap: 6, alignItems: "flex-start" }}>
                      <span style={{ color: "var(--tone-good)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25B2"}</span>
                      <div>
                        {c.title && <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}>{c.title}</div>}
                        {c.body && <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {bearCases.length > 0 && (
                <div>
                  <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 12 }}>Bear cases</div>
                  {bearCases.map((c: any, i: number) => (
                    <div key={i} style={{ marginBottom: 14, display: "flex", gap: 6, alignItems: "flex-start" }}>
                      <span style={{ color: "var(--tone-bad)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25BC"}</span>
                      <div>
                        {c.title && <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}>{c.title}</div>}
                        {c.body && <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Key disagreements */}
          {keyDisagreements.length > 0 && (
            <div style={{ marginBottom: primaryRisk ? 16 : 0 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, marginBottom: 8 }}>Key disagreements</div>
              {keyDisagreements.map((d, i) => (
                <div key={i} style={{ display: "flex", gap: 6, marginBottom: 6 }}>
                  <span style={{ color: "var(--tone-warn)", fontSize: "0.72rem", marginTop: 1 }}>{"\u25C6"}</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>{d}</span>
                </div>
              ))}
            </div>
          )}

          {/* Primary risk */}
          {primaryRisk && typeof primaryRisk === "string" && (
            <div style={{ padding: "10px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8 }}>
              <span style={{ fontSize: "0.68rem", color: "var(--tone-bad)", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Primary Risk </span>
              <span style={{ fontSize: "0.82rem", color: "rgba(248,113,113,0.85)", lineHeight: 1.5 }}>{primaryRisk}</span>
            </div>
          )}
        </ResearchSection>
      )}

      {/* Section 4: Financial Signals */}
      {Object.keys(signals).length > 0 && (
        <ResearchSection id="signals" title="Financial Signals" onIntersect={handleIntersect}>
          {Object.entries(signals).slice(0, 6).map(([key, val]) => {
            const s = signalLabel(val);
            const color = s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--tone-warn)";
            return (
              <div key={key} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
                <div style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{getSignalDisplayLabel(key)}</div>
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                  <span style={{ fontSize: "0.85rem", fontWeight: 600, color }}>{s.text}</span>
                  <span style={{ fontSize: "0.65rem", color }}>{"\u25CF"}</span>
                </div>
              </div>
            );
          })}
        </ResearchSection>
      )}

      {/* Section 5: Key Metrics */}
      <ResearchSection id="metrics" title="Key Metrics" onIntersect={handleIntersect}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 10 }}>
          {[
            { label: "Fwd P/E", value: vm.pe_forward ?? vm.pe_fwd ?? vm.pe_ratio },
            { label: "EV/EBITDA", value: vm.ev_to_ebitda ?? vm.evEbitda },
            { label: "FCF Yield", value: vm.fcf_yield, pct: true },
            { label: "Mkt Cap", value: vm.market_cap, fmt: "cap" },
            { label: "Beta", value: vm.beta },
            { label: "52w High", value: vm["52w_high"] ?? vm.high_52w, fmt: "price" },
            { label: "52w Low", value: vm["52w_low"] ?? vm.low_52w, fmt: "price" },
            { label: "Div Yield", value: vm.dividend_yield ?? vm.div_yield, pct: true },
          ].map(({ label, value, pct, fmt }) => {
            let display = "\u2014";
            if (value != null) {
              if (fmt === "cap") display = fmtMktCap(value);
              else if (fmt === "price") display = `$${Number(value).toFixed(0)}`;
              else if (pct) display = `${(Number(value) * (Number(value) < 1 ? 100 : 1)).toFixed(1)}%`;
              else display = Number(value).toFixed(1);
            }
            return (
              <div key={label} style={{ background: "rgba(255,255,255,0.04)", borderRadius: 8, padding: "12px 14px", textAlign: "center" }}>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>{label}</div>
                <div style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>{display}</div>
              </div>
            );
          })}
        </div>
      </ResearchSection>

      {/* Section 6: Evidence (collapsed by default) */}
      {quotes.length > 0 && (
        <ResearchSection id="evidence" title="Supporting Evidence" defaultCollapsed onIntersect={handleIntersect}>
          {quotes.slice(0, 3).map((q: any, i: number) => (
            <div key={i} style={{ marginBottom: 14, padding: "12px 16px", background: "rgba(255,255,255,0.03)", borderLeft: "3px solid var(--accent)", borderRadius: "0 8px 8px 0" }}>
              {q.quote && <blockquote style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.6, margin: 0, fontStyle: "italic" }}>&ldquo;{q.quote}&rdquo;</blockquote>}
              {q.why_it_matters && (
                <div style={{ display: "flex", gap: 8, alignItems: "flex-start", marginTop: 8 }}>
                  <span style={{ color: "var(--accent)", fontSize: "0.68rem", fontWeight: 700 }}>INSIGHT</span>
                  <span style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>{q.why_it_matters}</span>
                </div>
              )}
            </div>
          ))}
        </ResearchSection>
      )}

      {/* Section 7: Forensic Health (Pro, lazy-loaded) */}
      <ResearchSection id="forensic" title="Forensic Health Check" proOnly defaultCollapsed onVisible={() => lazyLoad("forensic")} onIntersect={handleIntersect}>
        <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
          {forensicData && (forensicData.beneish_m != null || forensicData.piotroski_f != null) ? (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
              <div style={{ padding: "14px 16px", background: forensicData.beneish_flag ? "rgba(248,113,113,0.06)" : "rgba(74,222,128,0.06)", border: `1px solid ${forensicData.beneish_flag ? "rgba(248,113,113,0.2)" : "rgba(74,222,128,0.2)"}`, borderRadius: 8 }}>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Beneish M-Score<InfoTooltip text="Detects potential earnings manipulation. Score > -2.22 flags higher risk." /></div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginTop: 8 }}>
                  <div style={{ fontSize: "1.8rem", fontWeight: 700, color: forensicData.beneish_flag ? "var(--tone-bad)" : "var(--tone-good)" }}>
                    {forensicData.beneish_m?.toFixed(2) ?? "\u2014"}
                  </div>
                  <div style={{ fontSize: "0.88rem", fontWeight: 600, color: forensicData.beneish_flag ? "var(--tone-bad)" : "var(--tone-good)" }}>
                    {forensicData.beneish_flag ? "Flag" : "Clean"}
                  </div>
                </div>
              </div>
              {(() => {
                const pf = forensicData.piotroski_f ?? 0;
                const pColor = pf >= 7 ? "var(--tone-good)" : pf >= 4 ? "var(--tone-warn)" : "var(--tone-bad)";
                return (
                  <div style={{ padding: "14px 16px", background: `${pColor}08`, border: `1px solid ${pColor}25`, borderRadius: 8 }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Piotroski F-Score<InfoTooltip text="Financial strength score (0-9). Score 7+ = Strong." /></div>
                    <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginTop: 8 }}>
                      <div style={{ fontSize: "1.8rem", fontWeight: 700, color: pColor }}>{pf}/9</div>
                      <div style={{ fontSize: "0.88rem", fontWeight: 600, color: pColor }}>{pf >= 7 ? "Strong" : pf >= 4 ? "Moderate" : "Weak"}</div>
                    </div>
                  </div>
                );
              })()}
            </div>
          ) : (
            <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>Loading forensic data...</div>
          )}
        </UpgradeGate>
      </ResearchSection>

      {/* Section 8: Sell-Side Consensus (Pro) */}
      {ck?.sell_side_pt != null && (
        <ResearchSection id="consensus" title="Sell-Side Consensus" proOnly onIntersect={handleIntersect}>
          <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 14 }}>
              {[
                { label: "Low", v: ck.sell_side_pt_low, color: "var(--tone-bad)" },
                { label: "Consensus", v: ck.sell_side_pt, color: "var(--accent)" },
                { label: "High", v: ck.sell_side_pt_high, color: "var(--tone-good)" },
              ].map(({ label, v, color }) => (
                <div key={label} style={{ padding: "14px 16px", background: "rgba(255,255,255,0.03)", border: "1px solid var(--border)", borderRadius: 8, textAlign: "center" }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>{label}</div>
                  <div style={{ fontSize: "1.1rem", fontWeight: 700, color }}>{v != null ? fmtC(Number(v), undefined, { maximumFractionDigits: 0 }) : "\u2014"}</div>
                </div>
              ))}
            </div>
            {ck.sell_side_count != null && (
              <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 10, textAlign: "center" }}>
                {ck.sell_side_count} analysts &middot; {ck.sell_side_buy_pct != null ? `${Math.round(ck.sell_side_buy_pct)}% Buy` : ""}
              </div>
            )}
          </UpgradeGate>
        </ResearchSection>
      )}

      {/* Section 9: Management Sentiment (Pro, lazy-loaded) */}
      <ResearchSection id="sentiment" title="Management Sentiment" proOnly defaultCollapsed onVisible={() => lazyLoad("sentiment")} onIntersect={handleIntersect}>
        <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
          {sentiment && sentiment.management_tone ? (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
                <div style={{ padding: "14px 16px", background: "rgba(255,255,255,0.03)", border: "1px solid var(--border)", borderRadius: 8 }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>Tone</div>
                  <div style={{ fontSize: "1.05rem", fontWeight: 700, color: sentiment.management_tone === "confident" ? "var(--tone-good)" : sentiment.management_tone === "defensive" ? "var(--tone-bad)" : "var(--tone-warn)", textTransform: "capitalize" }}>
                    {sentiment.management_tone}
                  </div>
                </div>
                <div style={{ padding: "14px 16px", background: "rgba(255,255,255,0.03)", border: "1px solid var(--border)", borderRadius: 8 }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>Guidance</div>
                  <div style={{ fontSize: "1.05rem", fontWeight: 700, color: sentiment.guidance_direction === "raised" ? "var(--tone-good)" : sentiment.guidance_direction === "lowered" ? "var(--tone-bad)" : "var(--tone-warn)", textTransform: "capitalize" }}>
                    {sentiment.guidance_direction === "raised" ? "Raised \u2191" : sentiment.guidance_direction === "lowered" ? "Lowered \u2193" : "Maintained \u2192"}
                  </div>
                </div>
              </div>
              {sentiment.key_themes?.length > 0 && (
                <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {sentiment.key_themes.map((t: string, i: number) => (
                    <span key={i} style={{ padding: "4px 12px", borderRadius: 16, background: "rgba(26,143,212,0.1)", border: "1px solid rgba(26,143,212,0.2)", color: "var(--accent, #1A8FD4)", fontSize: "0.75rem" }}>{t}</span>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>No filing sentiment data available.</div>
          )}
        </UpgradeGate>
      </ResearchSection>

      {/* Section 10: Catalysts (collapsed, lazy-loaded) */}
      <ResearchSection id="catalysts" title="Upcoming Catalysts" defaultCollapsed onVisible={() => lazyLoad("catalysts")} onIntersect={handleIntersect}>
        {catalysts.length > 0 ? (
          catalysts.slice(0, 5).map((c, i) => (
            <div key={i} style={{ display: "flex", gap: 10, padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
              <div style={{ width: 6, height: 6, borderRadius: "50%", background: "var(--accent, #1A8FD4)", marginTop: 6, flexShrink: 0 }} />
              <div>
                <div style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{c.description || c.event_type || "Upcoming event"}</div>
                {c.expected_date && <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>{c.expected_date}</div>}
              </div>
            </div>
          ))
        ) : (
          <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>Loading catalysts...</div>
        )}
      </ResearchSection>

      {/* Section 11: Thesis Monitoring (collapsed) */}
      {monitoring && (
        <ResearchSection id="monitoring" title="Thesis Monitoring" defaultCollapsed onIntersect={handleIntersect}>
          {monitoring.falsifier && (
            <div style={{ padding: "10px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8, marginBottom: 12 }}>
              <span style={{ fontSize: "0.68rem", color: "var(--tone-bad)", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Thesis falsifier </span>
              <span style={{ fontSize: "0.82rem", color: "rgba(248,113,113,0.85)", lineHeight: 1.5 }}>{monitoring.falsifier}</span>
            </div>
          )}
          {monitoring.watch_triggers?.length > 0 && (
            <div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, marginBottom: 8 }}>Watch triggers</div>
              {monitoring.watch_triggers.map((t: string, i: number) => (
                <div key={i} style={{ display: "flex", gap: 6, marginBottom: 5 }}>
                  <span style={{ color: "var(--tone-warn)", fontSize: "0.72rem" }}>{"\u2299"}</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>{t}</span>
                </div>
              ))}
            </div>
          )}
        </ResearchSection>
      )}

      {/* Ask Dawo floating button */}
      {onAskDawo && (
        <div style={{ position: "sticky", bottom: 16, display: "flex", justifyContent: "flex-end", pointerEvents: "none", padding: "0 4px" }}>
          <button
            onClick={() => {
              const prompt = context?.source === "holding"
                ? `What should I do with my ${symbol} position?`
                : `Tell me more about ${symbol}`;
              onAskDawo(prompt);
            }}
            style={{
              pointerEvents: "auto",
              display: "flex",
              alignItems: "center",
              gap: 6,
              padding: "8px 16px",
              borderRadius: 20,
              background: "var(--accent, #1A8FD4)",
              color: "#fff",
              border: "none",
              fontSize: "0.78rem",
              fontWeight: 600,
              cursor: "pointer",
              boxShadow: "0 4px 16px rgba(0,0,0,0.4)",
            }}
          >
            {"\uD83D\uDCAC"} Ask Dawo about {symbol}
          </button>
        </div>
      )}

      {/* Starter upgrade CTA */}
      {planTier === "starter" && (
        <div style={{ marginTop: 24, padding: "20px 24px", background: "rgba(34,197,94,0.06)", border: "1px solid rgba(34,197,94,0.15)", borderRadius: 12, textAlign: "center" }}>
          <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)", marginBottom: 6 }}>Unlock full research depth</div>
          <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 12 }}>Forensic analysis, management sentiment, insider activity, forward models, and more.</div>
          <a href="#upgrade" style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--tone-good)" }}>Start 14-day free trial &rarr;</a>
        </div>
      )}
    </div>
  );
}
