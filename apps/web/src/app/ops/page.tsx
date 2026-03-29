"use client";

import { useEffect, useRef, useState } from "react";
import {
  opsHealth,
  opsDataFreshness,
  opsSummaryService,
  opsListRuns,
  opsRunScreener,
  opsRunDocLoader,
  opsRunAnalystPipeline,
  opsRunPhase1Sources,
  opsRunMarketDataSync,
  opsRetryRun,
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
      const [hRes, fRes, sRes, rRes] = await Promise.allSettled([
        opsHealth(),
        opsDataFreshness(),
        opsSummaryService(),
        opsListRuns(15),
      ]);
      setApiOk(hRes.status === "fulfilled");
      if (fRes.status === "fulfilled") setFreshness(fRes.value);
      if (sRes.status === "fulfilled") setSummary(sRes.value);
      if (rRes.status === "fulfilled") setRuns((rRes.value?.results || []) as RunRow[]);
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
      setOpMsg(`${name}: started${out?.run_id ? ` (run ${out.run_id})` : ""}`);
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

      {/* ===== DATA FRESHNESS ===== */}
      <section className="opsPanel">
        <h2 className="opsSectionTitle">Data Freshness</h2>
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
