"use client";

import "@/app/app.css";
import React, { useEffect, useRef, useState } from "react";
import {
  opsHealth,
  opsDataFreshness,
  opsUserExperience,
  opsSummaryService,
  opsListRuns,
  opsRunScreener,
  opsRunDocLoader,
  opsRunAnalystPipeline,
  opsRunPhase1Sources,
  opsRunMarketDataSync,
  opsRetryRun,
  opsRefreshHeld,
  opsRefreshHeldSource,
} from "@/lib/client";

/* ------------------------------------------------------------------ */
/*  Operator-friendly labels                                          */
/* ------------------------------------------------------------------ */

const SOURCE_LABELS: Record<string, string> = {
  consensus: "Analyst Estimates",
  price: "Stock Prices",
  technical: "Technical Signals",
  ratings: "Analyst Ratings",
  sentiment: "Filing Sentiment",
  forensic: "Quality Checks",
  institutional: "Institutional Holdings",
};

const HELD_FRESHNESS_LABELS: Record<string, { label: string; group: string }> = {
  price: { label: "Price", group: "Critical" },
  technical: { label: "Technical", group: "Critical" },
  consensus: { label: "Consensus", group: "Critical" },
  ratings: { label: "Ratings", group: "Critical" },
  sentiment: { label: "Sentiment", group: "Analysis" },
  forensic: { label: "Forensic", group: "Analysis" },
  comps: { label: "Comps", group: "Analysis" },
  forward_model: { label: "Forward Model", group: "Analysis" },
  institutional: { label: "Institutional", group: "Supplementary" },
  insider: { label: "Insider", group: "Supplementary" },
  etf_constituents: { label: "ETF Constituents", group: "Supplementary" },
  etf_analysis: { label: "ETF Analysis", group: "Supplementary" },
};

function fmtHours(h: number | null | undefined): string {
  if (h == null) return "—";
  if (h < 1) return "<1h";
  if (h < 48) return `${Math.round(h)}h`;
  return `${Math.round(h / 24)}d`;
}

function coverageTone(pct: number | null | undefined, okThresh = 90, warnThresh = 70): Tone {
  if (pct == null) return "neutral";
  if (pct >= okThresh) return "ok";
  if (pct >= warnThresh) return "warn";
  return "bad";
}

function toneColor(t: Tone): string {
  if (t === "ok") return "var(--tone-good)";
  if (t === "warn") return "var(--tone-warn)";
  if (t === "bad") return "var(--tone-bad)";
  return "var(--muted)";
}

const JOB_LABELS: Record<string, string> = {
  screener: "Stock Screener",
  doc_loader: "SEC Filings",
  analyst: "Analyst Research",
  phase1_sources_refresh: "Estimates & Ratings",
  price_history_refresh: "Stock Prices",
  consensus_refresh: "Estimates Batch",
  forward_model: "Valuation Models",
  comps_engine: "Peer Comparisons",
  earnings_calendar_refresh: "Earnings Calendar",
  earnings_preview_generation: "Earnings Previews",
  forensic_signals: "Quality Checks",
  insider_refresh: "Insider Transactions",
  filing_sentiment: "Filing Sentiment",
  production_validation: "Data Validation",
  shadow_eval_recommendation: "Live Accuracy (Rec)",
  shadow_eval_calibration: "Live Accuracy (Cal)",
  offline_eval_recommendation: "Backtest (Rec)",
  offline_eval_calibration: "Backtest (Cal)",
  orchestrated_refresh: "Auto-Refresh",
  "broker.auto_sync": "Broker Sync",
  "action.expire_stale": "Action Cleanup",
  "advisor.insights": "Advisor Insights",
  user_rankings_refresh: "User Rankings",
  "user_rankings.refresh": "User Rankings",
  universe_scoring: "Universe Scoring",
  factor_exposure: "Factor Exposure",
  attribution: "Attribution",
  catalyst_extraction: "Catalyst Extraction",
  short_book: "Short Ideas",
  event_monitor: "Event Monitor",
  eval_recs_backfill: "Eval Backfill",
  eval_outcomes_materialize: "Eval Outcomes",
  strategy_eval_snapshot: "Strategy Snapshot",
  reallocator: "Allocator",
};

type Tone = "ok" | "warn" | "bad" | "neutral";
type RunRow = {
  run_id: string;
  job_name: string;
  status: string;
  attempt_count: number;
  max_attempts: number;
  retryable: boolean;
  last_error?: string | null;
  updated_at?: string | null;
};

/* ------------------------------------------------------------------ */
/*  Helpers                                                           */
/* ------------------------------------------------------------------ */

function friendlyJob(raw: string): string {
  return JOB_LABELS[raw] ?? raw.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function ago(ts?: string | null): string {
  if (!ts) return "—";
  try {
    const ms = Date.now() - new Date(ts).getTime();
    if (ms < 0) return "just now";
    const m = Math.floor(ms / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m}m ago`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}h ago`;
    const d = Math.floor(h / 24);
    return `${d}d ago`;
  } catch {
    return "—";
  }
}

function Pill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return <span className={`opsPill opsPill-${tone}`}>{label}</span>;
}

/* ------------------------------------------------------------------ */
/*  Pipeline configuration                                            */
/* ------------------------------------------------------------------ */

type PipelineJob = {
  label: string;
  jobKey: string;          // matches job_name in runs
  note?: string;           // parenthetical hint
  trigger?: () => Promise<any>;
};

type PipelineGroup = {
  title: string;
  jobs: PipelineJob[];
};

function buildGroups(summary: any): PipelineGroup[] {
  return [
    {
      title: "Data Collection",
      jobs: [
        { label: "Estimates & Ratings", jobKey: "phase1_sources_refresh", trigger: () => opsRunPhase1Sources() },
        { label: "Stock Prices", jobKey: "price_history_refresh", trigger: () => opsRunMarketDataSync() },
        { label: "SEC Filings", jobKey: "doc_loader", trigger: () => opsRunDocLoader() },
        { label: "Insider Transactions", jobKey: "insider_refresh" },
      ],
    },
    {
      title: "Scoring & Signals",
      jobs: [
        { label: "Stock Screener", jobKey: "screener", trigger: () => opsRunScreener() },
        { label: "Quality Checks", jobKey: "forensic_signals", note: "Beneish, Piotroski" },
        { label: "Filing Sentiment", jobKey: "filing_sentiment", note: "NLP on 10-K / 10-Q" },
      ],
    },
    {
      title: "Research & Models",
      jobs: [
        { label: "Analyst Research", jobKey: "analyst", note: "LLM synthesis", trigger: () => opsRunAnalystPipeline({ topN: 500, ideasLimit: 10 }) },
        { label: "Valuation Models", jobKey: "forward_model", note: "DCF scenarios" },
        { label: "Peer Comparisons", jobKey: "comps_engine" },
        { label: "Earnings Previews", jobKey: "earnings_preview_generation" },
      ],
    },
    {
      title: "Quality Assurance",
      jobs: [
        { label: "Data Validation", jobKey: "production_validation" },
        { label: "Live Accuracy Check", jobKey: "shadow_eval_recommendation", note: "shadow eval" },
        { label: "Backtest Accuracy", jobKey: "offline_eval_recommendation", note: "offline eval" },
      ],
    },
    {
      title: "Live Operations",
      jobs: [
        { label: "Auto-Refresh", jobKey: "orchestrated_refresh", note: "every 15 min" },
        { label: "Broker Sync", jobKey: "broker.auto_sync", note: "every 4 hours" },
      ],
    },
  ];
}

/* ------------------------------------------------------------------ */
/*  Main page                                                         */
/* ------------------------------------------------------------------ */

export default function OpsPage() {
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const [freshness, setFreshness] = useState<any>(null);
  const [summary, setSummary] = useState<any>(null);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [userExp, setUserExp] = useState<any>(null);
  const [gapsExpanded, setGapsExpanded] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [lastRefresh, setLastRefresh] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [opMsg, setOpMsg] = useState<string | null>(null);
  const inflight = useRef(false);

  async function refresh() {
    if (inflight.current) return;
    inflight.current = true;
    setRefreshing(true);
    try {
      const [hRes, fRes, sRes, rRes, ueRes] = await Promise.allSettled([
        opsHealth(),
        opsDataFreshness(),
        opsSummaryService(),
        opsListRuns(15),
        opsUserExperience(),
      ]);
      setApiOk(hRes.status === "fulfilled");
      if (fRes.status === "fulfilled") setFreshness(fRes.value);
      if (sRes.status === "fulfilled") setSummary(sRes.value);
      if (rRes.status === "fulfilled") setRuns((rRes.value?.results || []) as RunRow[]);
      if (ueRes.status === "fulfilled" && ueRes.value?.ok) setUserExp(ueRes.value);
    } finally {
      setLastRefresh(new Date().toISOString());
      setRefreshing(false);
      inflight.current = false;
    }
  }

  async function triggerAction(name: string, fn: () => Promise<any>) {
    setBusy(name);
    setOpMsg(null);
    try {
      const out = await fn();
      const extra = out?.run_id
        ? ` (run ${out.run_id})`
        : out?.refreshed != null
        ? ` — ${out.stale_count} stale symbols, ${out.refreshed} sources refreshed, ${out.analyst_triggered} analyst runs`
        : "";
      setOpMsg(`${name}: done${extra}`);
      await refresh();
    } catch (e: any) {
      setOpMsg(`${name}: failed — ${e?.message || "unknown"}`);
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    refresh();
    const iv = setInterval(refresh, 60_000); // auto-refresh every 60s
    return () => clearInterval(iv);
  }, []);

  /* ---- derived values ---- */
  const failedRuns = runs.filter((r) => r.status === "failed" || r.status === "error");
  const overallFresh = freshness?.overall_fresh ?? null;
  const sources: Record<string, any> = freshness?.sources ?? {};
  const tables = freshness?.tables ?? {};

  // Build a map of jobKey → latest run for pipeline cards
  const latestByJob: Record<string, RunRow> = {};
  for (const r of runs) {
    if (!latestByJob[r.job_name]) latestByJob[r.job_name] = r;
  }

  const groups = buildGroups(summary);

  /* ---- tone helpers ---- */
  function statusTone(ok: boolean | null): Tone {
    if (ok === null) return "neutral";
    return ok ? "ok" : "bad";
  }
  function freshTone(pct: number | null | undefined): Tone {
    if (pct == null) return "neutral";
    if (pct >= 90) return "ok";
    if (pct >= 70) return "warn";
    return "bad";
  }
  function runTone(status: string): Tone {
    if (status === "done" || status === "complete" || status === "success") return "ok";
    if (status === "running" || status === "queued") return "warn";
    if (status === "failed" || status === "error") return "bad";
    return "neutral";
  }

  return (
    <div className="opsRoot">
      {/* ===== HEADER ===== */}
      <div className="opsHeader">
        <h1 style={{ fontSize: "1.4rem", fontWeight: 600, margin: 0 }}>Dawo Ops</h1>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          {lastRefresh && (
            <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}>{ago(lastRefresh)}</span>
          )}
          <button
            className="btnSmall"
            onClick={() => refresh()}
            disabled={refreshing}
            style={{ minWidth: 80 }}
          >
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {/* ===== STATUS BAR ===== */}
      <div className="opsStatusBar">
        <Pill
          label={apiOk === null ? "API: checking…" : apiOk ? "API: Healthy" : "API: Down"}
          tone={statusTone(apiOk)}
        />
        <Pill
          label={overallFresh === null ? "Data: checking…" : overallFresh ? "Data: Fresh" : "Data: Stale"}
          tone={statusTone(overallFresh)}
        />
        <Pill
          label={`Failed jobs: ${failedRuns.length}`}
          tone={failedRuns.length === 0 ? "ok" : "bad"}
        />
      </div>

      {opMsg && (
        <div className="opsBannerInfo" style={{ marginBottom: 12 }}>
          {opMsg}
        </div>
      )}

      {/* ===== USER EXPERIENCE SNAPSHOT ===== */}
      {userExp?.snapshot && (() => {
        const s = userExp.snapshot;
        const cards: { label: string; value: string; tone: Tone }[] = [
          { label: "Active Users", value: String(s.active_users), tone: "neutral" },
          { label: "Held Symbols", value: String(s.held_symbols_count), tone: "neutral" },
          { label: "Verdict Coverage", value: `${s.verdict_coverage.pct}%`, tone: coverageTone(s.verdict_coverage.pct) },
          { label: "Consensus Coverage", value: `${s.consensus_coverage.pct}%`, tone: coverageTone(s.consensus_coverage.pct) },
          { label: "Sentiment Coverage", value: `${s.sentiment_coverage.pct}%`, tone: coverageTone(s.sentiment_coverage.pct, 70, 50) },
          { label: "Forensic Coverage", value: `${s.forensic_coverage.pct}%`, tone: coverageTone(s.forensic_coverage.pct, 70, 50) },
          { label: "Deep Research", value: `${s.deep_research_coverage.pct}%`, tone: coverageTone(s.deep_research_coverage.pct, 70, 50) },
        ];
        return (
          <section className="opsPanel">
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <h2 className="opsSectionTitle" style={{ margin: 0 }}>User Experience Snapshot</h2>
              <button
                className="opsActionBtn"
                disabled={busy !== null}
                onClick={() => triggerAction("Refresh Stale Held", opsRefreshHeld)}
              >
                {busy === "Refresh Stale Held" ? "Refreshing…" : "Refresh Stale"}
              </button>
            </div>
            <p className="opsSectionSubtitle">Data quality as all users combined see it</p>
            <div className="opsFreshnessGrid">
              {cards.map((c) => (
                <div key={c.label} className="opsFreshnessCard">
                  <div className="opsFreshnessLabel">{c.label}</div>
                  <div className="opsFreshnessPct" style={{ color: toneColor(c.tone) }}>{c.value}</div>
                  {c.label.includes("Coverage") || c.label === "Deep Research" ? (() => {
                    const key = c.label === "Deep Research" ? "deep_research_coverage"
                      : c.label.toLowerCase().replace(/ /g, "_");
                    return (
                      <div className="opsFreshnessMeta">
                        {(s as any)[key]?.count ?? "—"} / {s.held_symbols_count}
                      </div>
                    );
                  })() : null}
                </div>
              ))}
            </div>
          </section>
        );
      })()}

      {/* ===== DATA GAPS ===== */}
      {userExp?.gaps && userExp.gaps.length > 0 && (
        <section className="opsPanel">
          <h2 className="opsSectionTitle">Data Gaps</h2>
          <p className="opsSectionSubtitle">{userExp.gaps.length} held symbols missing at least one signal</p>
          <div className="opsGapsGrid">
            <div className="opsGapsHeader">
              <span>Symbol</span><span>Holders</span><span>Verdict</span><span>Consensus</span>
              <span>Sentiment</span><span>Forensic</span><span>Research</span><span>Staleness</span>
            </div>
            {(gapsExpanded ? userExp.gaps : userExp.gaps.slice(0, 10)).map((g: any) => {
              const missing = [g.has_verdict, g.has_consensus, g.has_sentiment, g.has_forensic, g.has_deep_research].filter((x: boolean) => !x).length;
              return (
                <div key={g.symbol} className={`opsGapsRow${missing >= 3 ? " opsGapRowWarn" : ""}`}>
                  <span style={{ fontWeight: 600 }}>{g.symbol}</span>
                  <span>{g.holders}</span>
                  <span className={g.has_verdict ? "opsGapCheck" : "opsGapMiss"}>{g.has_verdict ? "✓" : "✗"}</span>
                  <span className={g.has_consensus ? "opsGapCheck" : "opsGapMiss"}>{g.has_consensus ? "✓" : "✗"}</span>
                  <span className={g.has_sentiment ? "opsGapCheck" : "opsGapMiss"}>{g.has_sentiment ? "✓" : "✗"}</span>
                  <span className={g.has_forensic ? "opsGapCheck" : "opsGapMiss"}>{g.has_forensic ? "✓" : "✗"}</span>
                  <span className={g.has_deep_research ? "opsGapCheck" : "opsGapMiss"}>{g.has_deep_research ? "✓" : "✗"}</span>
                  <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                    {g.price_age_h != null ? `P:${fmtHours(g.price_age_h)}` : ""}
                    {g.analyst_age_h != null ? ` R:${fmtHours(g.analyst_age_h)}` : ""}
                    {g.price_age_h == null && g.analyst_age_h == null ? "—" : ""}
                  </span>
                </div>
              );
            })}
          </div>
          {userExp.gaps.length > 10 && (
            <button className="opsExpandBtn" onClick={() => setGapsExpanded(!gapsExpanded)}>
              {gapsExpanded ? "Show less" : `Show all ${userExp.gaps.length} gaps`}
            </button>
          )}
        </section>
      )}

      {/* ===== COVERAGE & QUOTAS ===== */}
      {(userExp?.coverage_capacity || userExp?.user_quotas) && (
        <section className="opsPanel">
          <h2 className="opsSectionTitle">Coverage & Quotas</h2>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}>
            {/* Coverage Slots */}
            {userExp.coverage_capacity && (() => {
              const cap = userExp.coverage_capacity;
              const pct = cap.total_max_slots > 0 ? Math.round(100 * cap.total_active_slots / cap.total_max_slots) : 0;
              return (
                <div>
                  <h3 style={{ fontSize: "0.9rem", margin: "0 0 8px", color: "var(--text)" }}>Coverage Slots</h3>
                  <div className="opsCapacityBar">
                    <div className="opsCapacityFill" style={{ width: `${Math.min(pct, 100)}%`, background: pct >= 90 ? "var(--tone-bad)" : pct >= 70 ? "var(--tone-warn)" : "var(--tone-good)" }} />
                  </div>
                  <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 4 }}>
                    {cap.total_active_slots} / {cap.total_max_slots} slots ({pct}%)
                  </div>
                  <div style={{ display: "flex", gap: 12, marginTop: 8 }}>
                    {Object.entries(cap.by_tier || {}).map(([tier, data]: [string, any]) => (
                      <div key={tier} className="opsFreshnessCard" style={{ flex: 1, padding: "8px 12px" }}>
                        <div style={{ fontSize: "0.78rem", textTransform: "uppercase", color: "var(--muted)" }}>{tier}</div>
                        <div style={{ fontWeight: 600 }}>{data.users} users</div>
                        <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>{data.slots_used} / {data.users * data.max_per_user} slots</div>
                      </div>
                    ))}
                  </div>
                  {cap.near_capacity?.length > 0 && (
                    <div className="opsBannerWarn" style={{ marginTop: 8 }}>
                      {cap.near_capacity.length} user(s) at 90%+ capacity
                    </div>
                  )}
                </div>
              );
            })()}

            {/* Daily Quotas */}
            {userExp.user_quotas && userExp.user_quotas.length > 0 && (
              <div>
                <h3 style={{ fontSize: "0.9rem", margin: "0 0 8px", color: "var(--text)" }}>Daily Quotas (Today)</h3>
                <div style={{ fontSize: "0.78rem", display: "grid", gridTemplateColumns: "1fr auto auto auto auto", gap: "4px 8px" }}>
                  <span style={{ color: "var(--muted)" }}>User</span>
                  <span style={{ color: "var(--muted)" }}>Tier</span>
                  <span style={{ color: "var(--muted)" }}>Chat</span>
                  <span style={{ color: "var(--muted)" }}>Research</span>
                  <span />
                  {userExp.user_quotas.map((q: any) => {
                    const chatAt = q.chat_limit > 0 && q.chat_used >= q.chat_limit;
                    const resAt = q.research_limit > 0 && q.research_used >= q.research_limit;
                    return (
                      <React.Fragment key={q.user_id}>
                        <span style={{ fontFamily: "monospace" }}>{q.user_id}</span>
                        <span style={{ textTransform: "uppercase" }}>{q.tier}</span>
                        <span style={{ color: chatAt ? "var(--tone-bad)" : "inherit" }}>
                          {q.chat_used}/{q.chat_limit < 0 ? "∞" : q.chat_limit}
                        </span>
                        <span style={{ color: resAt ? "var(--tone-bad)" : "inherit" }}>
                          {q.research_used}/{q.research_limit < 0 ? "∞" : q.research_limit}
                        </span>
                        <span />
                      </React.Fragment>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {/* ===== HELD SYMBOL FRESHNESS ===== */}
      {userExp?.held_freshness && Object.keys(userExp.held_freshness).length > 0 && (
        <section className="opsPanel">
          <h2 className="opsSectionTitle">Held Symbol Freshness</h2>
          <p className="opsSectionSubtitle">Filtered to user holdings ({userExp.snapshot?.held_symbols_count ?? 0} symbols)</p>
          {["Critical", "Analysis", "Supplementary"].map((group) => {
            const entries = Object.entries(HELD_FRESHNESS_LABELS).filter(([, v]) => v.group === group);
            return (
              <div key={group} style={{ marginBottom: 16 }}>
                <div style={{ fontSize: "0.78rem", textTransform: "uppercase", color: "var(--muted)", marginBottom: 6, letterSpacing: "0.05em" }}>{group}</div>
                <div className="opsFreshnessGrid">
                  {entries.map(([key, meta]) => {
                    const d = userExp.held_freshness[key];
                    if (!d) return null;
                    const pct = d.fresh_pct;
                    return (
                      <div key={key} className="opsFreshnessCard">
                        <div className="opsFreshnessLabel">{meta.label}</div>
                        <div className="opsFreshnessPct" style={{ color: toneColor(coverageTone(pct)) }}>
                          {pct != null ? `${pct}%` : "—"}
                        </div>
                        <div className="opsFreshnessMeta">
                          {d.oldest_h != null ? `oldest: ${fmtHours(d.oldest_h)}` : "no data"}
                          {d.stale > 0 && ` · ${d.stale}/${d.total} stale`}
                        </div>
                        <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>threshold: {fmtHours(d.max_age_h)}</div>
                        {(pct == null || pct < 100) && (
                          <button
                            className="btnSmall"
                            style={{ marginTop: 6 }}
                            disabled={busy !== null}
                            onClick={() => triggerAction(`Refresh ${meta.label}`, () => opsRefreshHeldSource(key))}
                          >
                            {busy === `Refresh ${meta.label}` ? "Refreshing…" : "↻ Refresh"}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </section>
      )}

      {/* ===== DATA FRESHNESS (ALL SYMBOLS) ===== */}
      <section className="opsPanel">
        <h2 className="opsSectionTitle">Data Freshness (All Symbols)</h2>
        <div className="opsFreshnessGrid">
          {Object.entries(SOURCE_LABELS).map(([key, label]) => {
            const s = sources[key];
            const pct = s?.fresh_pct;
            const oldest = s?.oldest_h;
            const stale = s?.stale ?? 0;
            const total = s?.total ?? 0;
            return (
              <div key={key} className="opsFreshnessCard">
                <div className="opsFreshnessLabel">{label}</div>
                <div className="opsFreshnessPct" style={{ color: `var(--tone-${freshTone(pct) === "ok" ? "good" : freshTone(pct) === "warn" ? "warn" : freshTone(pct) === "bad" ? "bad" : "good"})` }}>
                  {pct != null ? `${pct}%` : "—"}
                </div>
                <div className="opsFreshnessMeta">
                  {oldest != null ? `oldest: ${oldest < 1 ? "<1h" : `${Math.round(oldest)}h`}` : "no data"}
                  {stale > 0 && ` · ${stale}/${total} stale`}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* ===== PIPELINES ===== */}
      <section className="opsPanel">
        <h2 className="opsSectionTitle">Pipelines</h2>
        <div className="opsPipelineGroups">
          {groups.map((g) => (
            <div key={g.title} className="opsPipelineGroup">
              <div className="opsPipelineGroupTitle">{g.title}</div>
              {g.jobs.map((job) => {
                const run = latestByJob[job.jobKey];
                const tone = run ? runTone(run.status) : "neutral";
                return (
                  <div key={job.jobKey} className="opsPipelineRow">
                    <span className="opsPipelineJobName">
                      {job.label}
                      {job.note && <span className="opsPipelineNote"> ({job.note})</span>}
                    </span>
                    <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <Pill label={run ? run.status : "no runs"} tone={tone} />
                      <span className="opsPipelineAgo">{ago(run?.updated_at)}</span>
                      {job.trigger && (
                        <button
                          className="btnSmall"
                          disabled={busy !== null}
                          onClick={() => triggerAction(job.label, job.trigger!)}
                        >
                          {busy === job.label ? "…" : "Run"}
                        </button>
                      )}
                    </span>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </section>

      {/* ===== RECENT RUNS ===== */}
      <section className="opsPanel">
        <h2 className="opsSectionTitle">Recent Runs</h2>
        <div className="opsRunTable">
          <div className="opsRunHeader">
            <span>Job</span>
            <span>Status</span>
            <span>Time</span>
            <span>Error</span>
            <span></span>
          </div>
          {runs.length === 0 && (
            <div style={{ padding: "12px 0", color: "var(--muted)", textAlign: "center" }}>
              No recent runs
            </div>
          )}
          {runs.map((r) => (
            <div key={r.run_id} className="opsRunRow">
              <span className="opsRunJob">{friendlyJob(r.job_name)}</span>
              <span><Pill label={r.status} tone={runTone(r.status)} /></span>
              <span className="opsRunAgo">{ago(r.updated_at)}</span>
              <span className="opsRunError" title={r.last_error || ""}>
                {r.last_error ? (r.last_error.length > 60 ? r.last_error.slice(0, 60) + "…" : r.last_error) : "—"}
              </span>
              <span>
                {r.retryable && (r.status === "failed" || r.status === "error") && (
                  <button
                    className="btnSmall"
                    disabled={busy !== null}
                    onClick={() => triggerAction(`Retry ${friendlyJob(r.job_name)}`, () => opsRetryRun(r.run_id))}
                  >
                    Retry
                  </button>
                )}
              </span>
            </div>
          ))}
        </div>
      </section>

      {/* ===== KEY METRICS ===== */}
      <section className="opsPanel">
        <h2 className="opsSectionTitle">Key Metrics</h2>
        <div className="opsMetricsRow">
          <div className="opsMetricItem">
            <div className="opsMetricValue">
              {Object.values(sources).reduce((a: number, s: any) => Math.max(a, s?.total ?? 0), 0)}
            </div>
            <div className="opsMetricLabel">Symbols Tracked</div>
          </div>
          <div className="opsMetricItem">
            <div className="opsMetricValue">
              <Pill
                label={tables?.analyst_rankings_fresh ? "Fresh" : tables?.analyst_rankings_age_hours != null ? "Stale" : "—"}
                tone={tables?.analyst_rankings_fresh ? "ok" : tables?.analyst_rankings_age_hours != null ? "bad" : "neutral"}
              />
            </div>
            <div className="opsMetricLabel">
              Rankings {tables?.analyst_rankings_age_hours != null ? `(${Math.round(tables.analyst_rankings_age_hours)}h)` : ""}
            </div>
          </div>
          <div className="opsMetricItem">
            <div className="opsMetricValue">
              <Pill
                label={tables?.screener_fresh ? "Fresh" : tables?.screener_age_hours != null ? "Stale" : "—"}
                tone={tables?.screener_fresh ? "ok" : tables?.screener_age_hours != null ? "bad" : "neutral"}
              />
            </div>
            <div className="opsMetricLabel">
              Screener {tables?.screener_age_hours != null ? `(${Math.round(tables.screener_age_hours)}h)` : ""}
            </div>
          </div>
          <div className="opsMetricItem">
            <div className="opsMetricValue">
              <Pill
                label={tables?.earnings_events_fresh ? "Fresh" : tables?.earnings_events_age_hours != null ? "Stale" : "—"}
                tone={tables?.earnings_events_fresh ? "ok" : tables?.earnings_events_age_hours != null ? "bad" : "neutral"}
              />
            </div>
            <div className="opsMetricLabel">
              Earnings {tables?.earnings_events_age_hours != null ? `(${Math.round(tables.earnings_events_age_hours)}h)` : ""}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
