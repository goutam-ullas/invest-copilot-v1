"use client";

/**
 * Phase 7.13 — Founder Dashboard.
 *
 * One scroll, six sections. Answers:
 *   1. Is the system healthy right now?
 *   2. Are we launch-ready?
 *   3. Is analysis quality good? (Phase 7.12 surfaces)
 *   4. Are user portfolios well covered?
 *   5. What is it costing us?
 *   6. Did any critical pipeline fail?
 *
 * Replaces /evals + /ops (those redirect here). Debug/operator surfaces
 * are intentionally omitted — they lived on the old pages for months with
 * no founder consumers.
 */

import "@/app/app.css";
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import {
  opsHealth,
  opsDataFreshness,
  opsUserExperience,
  opsListRuns,
  opsEvalHolistic,
  opsEvalPredictiveAccuracy,
  opsLlmCost,
  opsLlmJudgeRecent,
  opsPitBacktestRecent,
  opsForwardPeBacktestRecent,
  opsLatestPipelineCohort,
  opsForwardPredictionAccuracy,
  opsStaleJobs,
  opsCoveredUniverse,
  opsRunScreener,
  opsRunAnalystPipeline,
  opsReanalysisQueue,
  opsApproveReanalysis,
  opsDismissReanalysis,
  type ReanalysisQueueItem,
  opsLlmConfig,
  opsUpdateLlmConfig,
  type LlmConfigResponse,
  type LlmConfigPatch,
  type LlmProvider,
  type LlmTier,
  type ReanalysisApproveOptions,
  opsRunPhase1Sources,
  opsRunMarketDataSync,
  opsRunDocLoader,
} from "@/lib/client";

// ── Types (loose; APIs are dict-heavy) ──────────────────────────────────────
type Tone = "ok" | "warn" | "bad" | "neutral";

// ── Helpers ─────────────────────────────────────────────────────────────────

function Pill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return <span className={`opsPill opsPill-${tone}`}>{label}</span>;
}

function ago(ts?: string | number | null): string {
  if (!ts) return "—";
  try {
    const ms = Date.now() - new Date(ts as any).getTime();
    if (ms < 0) return "now";
    const m = Math.floor(ms / 60_000);
    if (m < 1) return "now";
    if (m < 60) return `${m}m ago`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}h ago`;
    const d = Math.floor(h / 24);
    return `${d}d ago`;
  } catch { return "—"; }
}

function scoreTone(score: number | null | undefined): Tone {
  if (score == null) return "neutral";
  if (score >= 80) return "ok";
  if (score >= 60) return "warn";
  return "bad";
}

function pctTone(pct: number | null | undefined, ok = 85, warn = 70): Tone {
  if (pct == null) return "neutral";
  if (pct >= ok) return "ok";
  if (pct >= warn) return "warn";
  return "bad";
}

function fmtUSD(v: number | null | undefined, decimals = 2): string {
  if (v == null) return "—";
  return `$${v.toFixed(decimals)}`;
}

function fmtPct(v: number | null | undefined, decimals = 1): string {
  if (v == null) return "—";
  return `${(v * 100).toFixed(decimals)}%`;
}

// ── Main component ─────────────────────────────────────────────────────────

export default function FounderDashboard() {
  const [health, setHealth] = useState<any>(null);
  const [freshness, setFreshness] = useState<any>(null);
  const [userExp, setUserExp] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [holistic, setHolistic] = useState<any>(null);
  const [predAccuracy, setPredAccuracy] = useState<any>(null);
  const [llmCost, setLlmCost] = useState<any>(null);
  const [llmJudge, setLlmJudge] = useState<any>(null);
  const [pitBacktest, setPitBacktest] = useState<any>(null);
  // Phase Q8d (2026-05-13) — forward-PE accuracy backtest for manual review
  const [forwardPeBacktest, setForwardPeBacktest] = useState<any>(null);
  const [pipelineCohort, setPipelineCohort] = useState<any>(null);
  const [forwardAccuracy, setForwardAccuracy] = useState<any>(null);
  const [staleJobs, setStaleJobs] = useState<any>(null);
  const [staleExpanded, setStaleExpanded] = useState(false);
  const [coveredUniverse, setCoveredUniverse] = useState<any>(null);
  const [universeExpanded, setUniverseExpanded] = useState(false);
  const [running, setRunning] = useState<Record<string, boolean>>({});
  // Reanalysis manual-gate queue (2026-05-24)
  const [reanalysisQueue, setReanalysisQueue] = useState<ReanalysisQueueItem[]>([]);
  const [reanalysisActive, setReanalysisActive] = useState<ReanalysisQueueItem[]>([]);
  const [reanalysisBusy, setReanalysisBusy] = useState<Record<number, boolean>>({});
  const [llmConfig, setLlmConfig] = useState<LlmConfigResponse | null>(null);
  const [llmConfigBusy, setLlmConfigBusy] = useState<Record<string, boolean>>({});

  // Split the pending queue into two views:
  //  1) proactive screening candidates (Sonnet pre-screen / screener / new-eligible)
  //     ranked by Sonnet's own verdict, and
  //  2) reactive event-triggered reanalysis of existing names.
  const SCREENING_SRC = useMemo(() => new Set(["sonnet_prescreen", "new_eligible"]), []);
  const reanalysisScreening = useMemo(() => {
    const vw = (v?: string | null) => (v === "POSITIVE" ? 2 : v === "NEGATIVE" ? 0 : 1);
    return reanalysisQueue
      .filter((i) => SCREENING_SRC.has(i.source))
      .sort((a, b) => {
        // Sonnet's rank: directional view → conviction → upside. Un-screened
        // (no Sonnet verdict yet) sink to the bottom.
        const hasA = a.sonnet_conviction != null ? 1 : 0;
        const hasB = b.sonnet_conviction != null ? 1 : 0;
        if (hasA !== hasB) return hasB - hasA;
        const dv = vw(b.sonnet_view) - vw(a.sonnet_view);
        if (dv !== 0) return dv;
        const dc = (b.sonnet_conviction ?? -1) - (a.sonnet_conviction ?? -1);
        if (dc !== 0) return dc;
        return (b.sonnet_upside_pct ?? -1e9) - (a.sonnet_upside_pct ?? -1e9);
      });
  }, [reanalysisQueue, SCREENING_SRC]);
  const reanalysisEvents = useMemo(
    () => reanalysisQueue.filter((i) => !SCREENING_SRC.has(i.source)),
    [reanalysisQueue, SCREENING_SRC],
  );
  // Phase 7.21: defaults to "G1" (held data freshness) — the gate that
  // previously held the G2 slot. Clicking a different pill swaps; clicking
  // the active pill collapses.
  const [expandedGate, setExpandedGate] = useState<string | null>("G1");

  useEffect(() => {
    opsHealth().then(setHealth).catch(() => {});
    opsDataFreshness().then(setFreshness).catch(() => {});
    opsUserExperience().then(setUserExp).catch(() => {});
    opsListRuns(50).then((r: any) => setRuns(Array.isArray(r?.results) ? r.results : (Array.isArray(r) ? r : []))).catch(() => {});
    // Phase 7.19a: switched from quick=true to full eval. Quick mode
    // skipped 29 of 35 evals and gave them a 75 default — making the
    // launch readiness score look 74 when it's actually ~50s. Full eval
    // takes ~60-120s; the dashboard renders the loading state until it
    // returns. Acceptable trade for honest data.
    opsEvalHolistic(false).then(setHolistic).catch(() => {});
    opsEvalPredictiveAccuracy().then(setPredAccuracy).catch(() => {});
    opsLlmCost(7).then(setLlmCost).catch(() => {});
    opsLlmJudgeRecent(30).then(setLlmJudge).catch(() => {});
    opsPitBacktestRecent().then(setPitBacktest).catch(() => {});
    opsForwardPeBacktestRecent(30).then(setForwardPeBacktest).catch(() => {});
    opsLatestPipelineCohort(7).then(setPipelineCohort).catch(() => {});
    opsForwardPredictionAccuracy("SPY").then(setForwardAccuracy).catch(() => {});
    opsStaleJobs().then(setStaleJobs).catch(() => {});
    opsCoveredUniverse().then(setCoveredUniverse).catch(() => {});
    refreshLlmConfig();
    refreshReanalysisQueue();
  }, []);

  function refreshLlmConfig() {
    opsLlmConfig().then(setLlmConfig).catch(() => {});
  }

  function refreshReanalysisQueue() {
    opsReanalysisQueue("pending").then((r) => setReanalysisQueue(r?.items ?? [])).catch(() => {});
    // "running" + "approved" are in-flight states — surface them so the
    // operator watches pending → running → (clears when done) live.
    Promise.all([opsReanalysisQueue("running"), opsReanalysisQueue("approved")])
      .then(([run, appr]) => setReanalysisActive([...(run?.items ?? []), ...(appr?.items ?? [])]))
      .catch(() => {});
  }

  // Adaptive auto-refresh: poll every 8s while anything is pending or in
  // flight (so the operator sees runs progress without manual refresh),
  // back off to 30s when the queue is idle.
  const reanalysisHasActivity = reanalysisQueue.length > 0 || reanalysisActive.length > 0;
  useEffect(() => {
    const ms = reanalysisHasActivity ? 8000 : 30000;
    const t = setInterval(refreshReanalysisQueue, ms);
    return () => clearInterval(t);
  }, [reanalysisHasActivity]);

  async function reanalysisApprove(id: number, options: ReanalysisApproveOptions) {
    setReanalysisBusy((s) => ({ ...s, [id]: true }));
    try { await opsApproveReanalysis(id, options); } catch {}
    setReanalysisBusy((s) => ({ ...s, [id]: false }));
    refreshReanalysisQueue();
  }

  async function updateLlmUseCase(useCase: string, patch: LlmConfigPatch) {
    setLlmConfigBusy((s) => ({ ...s, [useCase]: true }));
    try {
      const res = await opsUpdateLlmConfig(useCase, patch);
      setLlmConfig((prev) => {
        if (!prev?.items || !res?.item) return prev;
        return {
          ...prev,
          items: prev.items.map((it) => it.use_case === useCase ? res.item : it),
        };
      });
    } catch {}
    setLlmConfigBusy((s) => ({ ...s, [useCase]: false }));
  }

  async function reanalysisDismiss(id: number) {
    setReanalysisBusy((s) => ({ ...s, [id]: true }));
    try { await opsDismissReanalysis(id); } catch {}
    setReanalysisBusy((s) => ({ ...s, [id]: false }));
    refreshReanalysisQueue();
  }

  async function trigger(name: string, fn: () => Promise<any>) {
    setRunning((s) => ({ ...s, [name]: true }));
    try { await fn(); } catch {}
    setRunning((s) => ({ ...s, [name]: false }));
    // Refetch runs so the pipeline tile shows the new status
    opsListRuns(50).then((r: any) => setRuns(Array.isArray(r?.results) ? r.results : (Array.isArray(r) ? r : []))).catch(() => {});
  }

  const apiOk = health?.status === "ok" || health?.ok === true;
  const dataFresh = freshness?.overall_fresh === true;
  // Phase 7.14.1: prod uses `status === "error"` for failed runs, not "failed"
  const failedJobs24h = (runs ?? []).filter((r: any) => {
    const st = r?.status;
    if (st !== "failed" && st !== "error") return false;
    const runTime = r?.run_ts || r?.created_at;
    if (!runTime) return true;
    return (Date.now() - new Date(runTime).getTime()) < 86_400_000;
  }).length;
  const launchReady = holistic?.launch_ready === true;
  const overallScore = typeof holistic?.overall_score === "number" ? holistic.overall_score : null;

  // 7d total cost across all models
  const totalCost7d = llmCost?.by_model
    ? Object.values(llmCost.by_model).reduce((s: number, m: any) => s + (m?.total_cost_usd ?? 0), 0)
    : null;
  const deepCostEntry = Array.isArray(llmCost?.rows)
    ? llmCost.rows.find((r: any) => r?.use_case === "lead_analyst" && r?.tier === "deep")
    : (llmCost?.by_model?.["claude-opus-4-8"] ?? llmCost?.by_model?.["claude-opus-4-7"]);
  const deepCacheHit = deepCostEntry?.mean_cache_hit_rate;

  // Find Phase 7.12 scenario_rigor + valuation backtest per_method blocks
  const scenarioRigor = (holistic?.dimensions ?? []).find((d: any) => d?.name === "scenario_rigor");

  // Phase 7.18 — pull eval_data_freshness + eval_insider_pipeline_health
  // out of the system_health dimension so the new G2 detail block can
  // surface held vs opps fresh pcts, per-source counts, failing symbols.
  const systemHealthDim = (holistic?.dimensions ?? []).find(
    (d: any) => d?.name === "system_health"
  );
  const freshnessEval = ((systemHealthDim?.evals ?? []) as any[]).find(
    (e: any) => e?.name === "eval_data_freshness"
  );
  const insiderHealthEval = ((systemHealthDim?.evals ?? []) as any[]).find(
    (e: any) => e?.name === "eval_insider_pipeline_health"
  );
  // Phase 7.14b — the old valBacktest per_method_accuracy is superseded by
  // the /pit-backtest/recent route feeding the new Section 2a block.

  return (
    <div className="opsRoot" style={{ padding: "20px 24px 60px", maxWidth: 1280, margin: "0 auto" }}>
      {/* ─── Section 0: Status strip ─────────────────────────────────────── */}
      <section
        className="opsPanel"
        style={{
          display: "flex",
          alignItems: "center",
          gap: 20,
          flexWrap: "wrap",
          marginBottom: 20,
          padding: "14px 18px !important" as any,
        }}
      >
        <div style={{ fontWeight: 700, fontSize: "1.15rem", letterSpacing: "-0.02em" }}>
          Dawo founder dashboard
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Pill label={`API ${apiOk ? "ok" : "down"}`} tone={apiOk ? "ok" : "bad"} />
          <Pill label={`Data ${dataFresh ? "fresh" : "stale"}`} tone={dataFresh ? "ok" : "warn"} />
          <Pill
            label={failedJobs24h === 0 ? "0 failed jobs (24h)" : `${failedJobs24h} failed (24h)`}
            tone={failedJobs24h === 0 ? "ok" : failedJobs24h < 3 ? "warn" : "bad"}
          />
          <Pill
            label={
              overallScore == null
                ? "Launch score —"
                : launchReady
                ? `Launch ready · ${overallScore}/100`
                : `Not ready · ${overallScore}/100`
            }
            tone={launchReady ? "ok" : scoreTone(overallScore)}
          />
          <Pill
            label={
              totalCost7d == null
                ? "Cost 7d —"
                : `Cost 7d ${fmtUSD(totalCost7d as number, 2)}${
                    deepCacheHit != null ? ` · Deep ${(deepCacheHit * 100).toFixed(0)}% cache` : ""
                  }`
            }
            tone="neutral"
          />
          {/* Phase 7.16d — covered universe pill */}
          {coveredUniverse && coveredUniverse.ok && (
            (() => {
              const held = coveredUniverse.n_held ?? 0;
              const opps = coveredUniverse.n_opportunities ?? 0;
              const rr = coveredUniverse.n_recently_researched ?? 0;
              const total = (coveredUniverse.all ?? []).length;
              const freshPct = coveredUniverse.held_fresh_pct;
              const failing = coveredUniverse.n_failing_held ?? 0;
              const label =
                freshPct == null
                  ? `Universe: ${held} held + ${opps} opps = ${total}`
                  : `Universe: ${held}h + ${opps}o = ${total} · ${freshPct.toFixed(0)}% fresh`;
              const tone: Tone =
                freshPct == null
                  ? "neutral"
                  : freshPct >= 90
                  ? "ok"
                  : freshPct >= 70
                  ? "warn"
                  : "bad";
              return (
                <button
                  type="button"
                  onClick={() => setUniverseExpanded((x) => !x)}
                  style={{
                    padding: 0,
                    border: "none",
                    background: "transparent",
                    cursor: "pointer",
                  }}
                  title="Click to expand covered-universe detail"
                >
                  <Pill label={label + (failing > 0 ? ` · ${failing} failing` : "")} tone={tone} />
                </button>
              );
            })()
          )}

          {/* Phase 7.15d — stale-crons pill */}
          {staleJobs && (
            (() => {
              const nCrit = staleJobs.n_critical_stale ?? 0;
              const nAll = staleJobs.n_stale ?? 0;
              const label =
                nAll === 0
                  ? "0 stale crons"
                  : nCrit > 0
                  ? `${nCrit} critical crons stale`
                  : `${nAll} stale cron${nAll > 1 ? "s" : ""}`;
              const tone: Tone = nAll === 0 ? "ok" : nCrit > 0 ? "bad" : "warn";
              return (
                <button
                  type="button"
                  onClick={() => setStaleExpanded((x) => !x)}
                  style={{
                    padding: 0,
                    border: "none",
                    background: "transparent",
                    cursor: (nAll > 0) ? "pointer" : "default",
                  }}
                  title={nAll > 0 ? "Click to expand" : "All crons within cadence"}
                >
                  <Pill label={label} tone={tone} />
                </button>
              );
            })()
          )}
        </div>
        {/* Expanded covered-universe detail (Phase 7.16d) */}
        {universeExpanded && coveredUniverse?.ok && (
          <div
            style={{
              marginTop: 12,
              padding: "12px 14px",
              borderRadius: 8,
              border: "1px solid var(--border-soft)",
              background: "color-mix(in srgb, var(--accent) 4%, transparent)",
              fontSize: "0.82rem",
              lineHeight: 1.55,
            }}
          >
            <div style={{ fontWeight: 700, marginBottom: 8 }}>Covered universe</div>
            <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "6px 16px" }}>
              <div style={{ color: "var(--muted)" }}>Held (Pro):</div>
              <div>
                <strong>{coveredUniverse.n_held}</strong>
                <span style={{ color: "var(--muted)", marginLeft: 8 }}>
                  unbounded · refreshed every 15-min cycle
                </span>
              </div>
              <div style={{ color: "var(--muted)" }}>Opportunities:</div>
              <div>
                <strong>{coveredUniverse.n_opportunities}</strong>
                <span style={{ color: "var(--muted)", marginLeft: 8 }}>
                  top-N by universe_scorer · deterministic
                </span>
              </div>
              <div style={{ color: "var(--muted)" }}>Recently researched:</div>
              <div>
                <strong>{coveredUniverse.n_recently_researched}</strong>
                <span style={{ color: "var(--muted)", marginLeft: 8 }}>
                  Pro on-demand clicks · 7-day TTL
                </span>
              </div>
              <div style={{ color: "var(--muted)" }}>Overlap (held ∩ opps):</div>
              <div>
                <strong>{coveredUniverse.n_overlap_held_opps}</strong>
              </div>
              {coveredUniverse.held_fresh_pct != null && (
                <>
                  <div style={{ color: "var(--muted)" }}>Held fresh %:</div>
                  <div>
                    <strong
                      style={{
                        color:
                          coveredUniverse.held_fresh_pct >= 90
                            ? "var(--tone-good)"
                            : coveredUniverse.held_fresh_pct >= 70
                            ? "var(--tone-warn)"
                            : "var(--tone-bad)",
                      }}
                    >
                      {coveredUniverse.held_fresh_pct.toFixed(1)}%
                    </strong>
                    <span style={{ color: "var(--muted)", marginLeft: 8 }}>
                      across {(coveredUniverse.critical_sources || []).join(" · ")}
                    </span>
                  </div>
                </>
              )}
              {coveredUniverse.n_failing_held > 0 && (
                <>
                  <div style={{ color: "var(--muted)" }}>Failing held:</div>
                  <div style={{ color: "var(--tone-bad)" }}>
                    <strong>{coveredUniverse.n_failing_held}</strong>
                    <span style={{ color: "var(--muted)", marginLeft: 8 }}>
                      symbols with ≥5 consecutive refresh failures
                    </span>
                  </div>
                </>
              )}
              {coveredUniverse.run_ts && (
                <>
                  <div style={{ color: "var(--muted)" }}>Scorer run:</div>
                  <div style={{ color: "var(--muted)" }}>{coveredUniverse.run_ts}</div>
                </>
              )}
            </div>
          </div>
        )}

        {/* Expanded stale-cron detail */}
        {staleExpanded && staleJobs?.jobs?.length > 0 && (
          <div
            style={{
              marginTop: 12,
              padding: "10px 12px",
              borderRadius: 8,
              background: "color-mix(in srgb, #ff6b6b 8%, transparent)",
              border: "1px solid color-mix(in srgb, #ff6b6b 30%, var(--border-soft))",
            }}
          >
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
              <thead>
                <tr style={{ color: "var(--muted)", fontSize: "0.7rem", textAlign: "left" }}>
                  <th style={{ padding: "4px 8px", fontWeight: 600 }}>Job</th>
                  <th style={{ padding: "4px 8px", fontWeight: 600 }}>Critical</th>
                  <th style={{ padding: "4px 8px", fontWeight: 600 }}>Last run</th>
                  <th style={{ padding: "4px 8px", fontWeight: 600 }}>Cadence</th>
                  <th style={{ padding: "4px 8px", fontWeight: 600 }}>Description</th>
                </tr>
              </thead>
              <tbody>
                {staleJobs.jobs.map((j: any) => (
                  <tr key={j.job_name} style={{ borderTop: "1px solid var(--border-soft)" }}>
                    <td style={{ padding: "5px 8px", fontWeight: 600, fontFamily: "ui-monospace, monospace" }}>
                      {j.job_name}
                    </td>
                    <td style={{ padding: "5px 8px" }}>
                      {j.is_critical ? (
                        <span style={{ color: "var(--tone-bad)", fontWeight: 700 }}>●</span>
                      ) : (
                        <span style={{ color: "var(--muted)" }}>○</span>
                      )}
                    </td>
                    <td style={{ padding: "5px 8px", color: "var(--muted)" }}>
                      {j.last_run_ts ? ago(j.last_run_ts) : "never"}
                      {j.age_hours != null && ` (${j.age_hours.toFixed(0)}h)`}
                    </td>
                    <td style={{ padding: "5px 8px", color: "var(--muted)" }}>
                      {j.max_age_hours}h
                    </td>
                    <td style={{ padding: "5px 8px", color: "var(--muted)" }}>
                      {j.description || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ─── Section 1: Launch readiness ─────────────────────────────────── */}
      <SectionHeader title="Launch readiness" />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        {holistic ? (
          <>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                gap: 12,
                marginBottom: 14,
              }}
            >
              {(holistic.dimensions ?? []).map((d: any) => (
                <DimensionTile key={d?.name ?? Math.random()} dim={d} />
              ))}
            </div>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
              {Object.entries(holistic.gates ?? {}).map(([gate, info]: [string, any]) => {
                // Phase 7.21e: gates can be tri-state objects
                // `{passed, status, reason}` where status ∈ pass|fail|skipped.
                // Also handle legacy bool shape for backward compat.
                const isObj = typeof info === "object" && info !== null;
                const passed = isObj ? info?.passed : info;
                const status: "pass" | "fail" | "skipped" = isObj
                  ? (info?.status ?? (passed ? "pass" : "fail"))
                  : (passed ? "pass" : "fail");
                const reason: string = isObj ? (info?.reason ?? "") : "";
                const active = expandedGate === gate;
                const meta = GATE_META[gate];
                const title = meta
                  ? `${gate} — ${meta.display} (${meta.threshold})${reason ? ` · ${reason}` : ""}. Click for details.`
                  : "Click for details";
                // Color mapping: pass=green, fail=red, skipped=amber
                const toneColor =
                  status === "pass" ? "var(--tone-good)"
                  : status === "fail" ? "var(--tone-bad)"
                  : "var(--tone-warn)";
                return (
                  <button
                    key={gate}
                    type="button"
                    title={title}
                    aria-expanded={active}
                    onClick={() =>
                      setExpandedGate((prev) => (prev === gate ? null : gate))
                    }
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                      padding: "4px 10px",
                      borderRadius: 999,
                      border: active
                        ? "1px solid var(--accent)"
                        : "1px solid var(--border-soft)",
                      fontSize: "0.74rem",
                      color: toneColor,
                      cursor: "pointer",
                      background: active
                        ? "color-mix(in srgb, var(--accent) 8%, transparent)"
                        : "transparent",
                      fontWeight: active ? 600 : 400,
                      fontFamily: "inherit",
                    }}
                  >
                    <span
                      style={{
                        width: 6,
                        height: 6,
                        borderRadius: "50%",
                        background: toneColor,
                      }}
                    />
                    {gate}
                    {status === "skipped" && (
                      <span style={{ fontSize: "0.62rem", fontStyle: "italic", color: "var(--muted)" }}>
                        skipped
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
            {(holistic.blockers ?? []).length > 0 && (
              <div
                style={{
                  padding: "10px 12px",
                  borderRadius: 8,
                  background: "color-mix(in srgb, #ff6b6b 10%, transparent)",
                  border: "1px solid color-mix(in srgb, #ff6b6b 40%, var(--border-soft))",
                  fontSize: "0.82rem",
                  color: "#f9adad",
                  // Phase 7.18e: structured blockers (e.g. G2 multi-line copy
                  // citing specific failing symbols) embed `\n` in each entry.
                  // Render newlines as line breaks; separate distinct blockers
                  // with a blank line.
                  whiteSpace: "pre-line",
                  fontFamily: "var(--mono, ui-monospace, SFMono-Regular, monospace)",
                }}
              >
                <strong>Blockers:</strong>
                {"\n"}
                {(holistic.blockers ?? []).join("\n\n")}
              </div>
            )}
            {/* Phase 7.20c — per-gate detail panel. Clicking a gate pill
                above routes to the appropriate component here (G2 shows
                the rich freshness block; others show a generic metrics
                view; G4/G6 show a notice with the blocker text). */}
            {expandedGate && (
              <GateDetailPanel
                gate={expandedGate}
                holistic={holistic}
                freshnessEval={freshnessEval}
                insiderHealthEval={insiderHealthEval}
              />
            )}
          </>
        ) : (
          <EmptyState label="Loading holistic eval …" />
        )}
      </section>

      {/* ─── Section 1.5: Latest pipeline cohort ──────────────────────────── */}
      <SectionHeader
        title="Latest pipeline cohort"
        subtitle="Symbols with LA-v2 rows in the last 7 days · pipeline-compliant = all 10 current gates pass"
      />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <PipelineCohortPanel data={pipelineCohort} />
      </section>

      {/* ─── Section 1.6: Pipeline data coverage ──────────────────────────── */}
      <SectionHeader
        title="Pipeline data coverage"
        subtitle="What % of the recent LA-v2 cohort has each upstream signal source populated"
      />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <PipelineCoverageBars data={pipelineCohort} />
      </section>

      {/* ─── Section 1.7: Forward prediction tracker ──────────────────────── */}
      <SectionHeader
        title="Forward prediction tracker"
        subtitle="Directional accuracy of LA-v2 POSITIVE / NEGATIVE calls vs SPY at 30 / 60 / 90 / 180 days"
      />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <ForwardPredictionPanel data={forwardAccuracy} />
      </section>

      {/* ─── Section 2: Analysis quality ─────────────────────────────────── */}
      <SectionHeader title="Analysis quality" subtitle="Predictive accuracy · Scenario rigor · Per-method directional · LLM rubric (Phase 7.12)" />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <PredictiveAccuracyRow data={predAccuracy} />

        <div style={{ marginTop: 22 }}>
          <div style={{ fontWeight: 700, marginBottom: 8, fontSize: "0.95rem" }}>Scenario Rigor breakdown</div>
          {scenarioRigor ? (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                gap: 10,
              }}
            >
              {(scenarioRigor.evals ?? []).map((e: any) => (
                <ScorerTile key={e?.name} evalRow={e} />
              ))}
            </div>
          ) : (
            <EmptyState label="Scenario Rigor dimension not available yet." />
          )}
        </div>

        <div style={{ marginTop: 22 }}>
          <div style={{ fontWeight: 700, marginBottom: 8, fontSize: "0.95rem" }}>
            Valuation method accuracy <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.78rem" }}>· PIT backtest</span>
          </div>
          <PitBacktestBlock data={pitBacktest} />
        </div>

        <div style={{ marginTop: 22 }}>
          <div style={{ fontWeight: 700, marginBottom: 8, fontSize: "0.95rem" }}>
            LLM judge rubric <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.78rem" }}>(0-3 scale · Sonnet)</span>
          </div>
          <LlmJudgeRow data={llmJudge} />
        </div>

        <div style={{ marginTop: 22 }}>
          <div style={{ fontWeight: 700, marginBottom: 8, fontSize: "0.95rem" }}>
            Forward-PE accuracy <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.78rem" }}>· Q8d backtest · Haiku judge</span>
          </div>
          <ForwardPeBacktestBlock data={forwardPeBacktest} />
        </div>
      </section>

      {/* ─── Section 3: User experience ──────────────────────────────────── */}
      <SectionHeader title="User experience" subtitle="Signal coverage on held symbols" />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        {userExp ? (
          <>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                gap: 10,
                marginBottom: 14,
              }}
            >
              {[
                { k: "verdict_coverage", lbl: "Verdict" },
                { k: "consensus_coverage", lbl: "Consensus" },
                { k: "sentiment_coverage", lbl: "Sentiment" },
                { k: "forensic_coverage", lbl: "Forensic" },
                { k: "deep_research_coverage", lbl: "Deep research" },
              ].map(({ k, lbl }) => {
                // Phase 7.14.1: backend nests coverage blocks under `.snapshot`,
                // value field is `pct` not `fresh_pct`. Also support the older
                // top-level shape for backward compat.
                const snap = userExp?.snapshot ?? userExp;
                const pct = snap?.[k]?.pct ?? snap?.[k]?.fresh_pct ?? null;
                return <CoverageTile key={k} label={lbl} pct={pct} />;
              })}
            </div>
            <GapsList gaps={userExp?.gaps ?? []} />
          </>
        ) : (
          <EmptyState label="Loading user experience …" />
        )}
      </section>

      {/* ─── Section 3.4: LLM configuration ─────────────────────────────── */}
      <SectionHeader
        title="LLM configuration"
        subtitle="Ops-controlled provider and auto-selected model tier per agent/use case"
      />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <LlmConfigPanel
          data={llmConfig}
          busy={llmConfigBusy}
          onUpdate={updateLlmUseCase}
          onRefresh={refreshLlmConfig}
        />
      </section>

      {/* ─── Section 3.5a: Screening candidates (Sonnet-ranked) ──────────── */}
      <SectionHeader
        title={`Screening candidates${reanalysisScreening.length ? ` (${reanalysisScreening.length})` : ""}`}
        subtitle="Flagged by the Sonnet pre-screen / screener — ranked by Sonnet's conviction & upside. Approve to run the deep Lead Analyst, or dismiss."
      />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <ReanalysisQueuePanel
          variant="screening"
          items={reanalysisScreening}
          active={reanalysisActive}
          busy={reanalysisBusy}
          onApprove={reanalysisApprove}
          onDismiss={reanalysisDismiss}
          onRefresh={refreshReanalysisQueue}
        />
      </section>

      {/* ─── Section 3.5b: Event-triggered reanalysis ────────────────────── */}
      <SectionHeader
        title={`Event-triggered reanalysis${reanalysisEvents.length ? ` (${reanalysisEvents.length})` : ""}`}
        subtitle="Existing names where something changed (price move, earnings, filing, estimate/rating revision, news). Approve to refresh the verdict."
      />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <ReanalysisQueuePanel
          variant="events"
          items={reanalysisEvents}
          active={[]}
          busy={reanalysisBusy}
          onApprove={reanalysisApprove}
          onDismiss={reanalysisDismiss}
          onRefresh={refreshReanalysisQueue}
        />
      </section>

      {/* ─── Section 4: Cost ─────────────────────────────────────────────── */}
      <SectionHeader title="Cost" subtitle="7-day LLM spend by model (Phase 7.9c)" />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <CostBlock data={llmCost} />
      </section>

      {/* ─── Section 5: Pipelines ────────────────────────────────────────── */}
      <SectionHeader title="Critical pipelines" subtitle="Top 5 only" />
      <section className="opsPanel" style={{ marginBottom: 20 }}>
        <PipelinesList runs={runs} running={running} trigger={trigger} />
      </section>

      <footer style={{ marginTop: 30, color: "var(--muted)", fontSize: "0.78rem", textAlign: "center" }}>
        Phase 7.13 founder dashboard · replaces /evals + /ops · internal benchmarks at{" "}
        <a href="/accuracy" style={{ color: "var(--accent)" }}>/accuracy</a>
      </footer>
    </div>
  );
}

// ── Sub-components ─────────────────────────────────────────────────────────

function ReanalysisQueuePanel({
  items,
  active,
  busy,
  onApprove,
  onDismiss,
  onRefresh,
  variant = "events",
}: {
  items: ReanalysisQueueItem[];
  active: ReanalysisQueueItem[];
  busy: Record<number, boolean>;
  onApprove: (id: number, options: ReanalysisApproveOptions) => void;
  onDismiss: (id: number) => void;
  onRefresh: () => void;
  variant?: "screening" | "events";
}) {
  const viewColor = (v?: string | null) =>
    v === "POSITIVE" ? "opsPill-pos" : v === "NEGATIVE" ? "opsPill-neg" : "opsPill-neutral";
  const btn = (bg: string): CSSProperties => ({
    fontSize: "0.76rem", fontWeight: 600, padding: "5px 10px", borderRadius: 6,
    border: "1px solid var(--border)", background: bg, color: "#fff", cursor: "pointer",
  });

  // In-progress strip — approved/running symbols currently being analyzed.
  // Auto-refresh (polling in the parent) clears each as it finishes, so the
  // operator watches pending → running → done live.
  const activeStrip = active && active.length > 0 ? (
    <div style={{ marginBottom: 12 }}>
      <div style={{ fontSize: "0.74rem", color: "var(--muted)", fontWeight: 600, marginBottom: 6 }}>
        Analyzing now ({active.length})
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {active.map((it) => (
          <span
            key={it.id}
            className="opsPill opsPill-neutral"
            style={{ fontSize: "0.74rem", display: "inline-flex", alignItems: "center", gap: 6 }}
            title={`${it.symbol} — ${it.model_used || "?"} · ${it.status}`}
          >
            <span style={{ width: 7, height: 7, borderRadius: "50%", background: "var(--accent, #1A8FD4)", display: "inline-block" }} />
            {it.symbol}
            <span style={{ color: "var(--muted)", fontWeight: 400 }}>· {it.model_used || "?"}</span>
          </span>
        ))}
      </div>
    </div>
  ) : null;

  if (!items || items.length === 0) {
    return (
      <div>
        {activeStrip}
        <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 8 }}>
          <button className="opsBtn" onClick={onRefresh} style={{ fontSize: "0.78rem" }}>Refresh</button>
        </div>
        <EmptyState label={variant === "screening"
          ? "No screening candidates pending. The Sonnet pre-screen / screener enqueues new ideas here."
          : "No event-triggered names pending. Triggers (price move, earnings, filing, revision, news) enqueue here."} />
      </div>
    );
  }
  return (
    <div>
      {activeStrip}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
        <span style={{ color: "var(--muted)", fontSize: "0.82rem" }}>{items.length} pending</span>
        <button className="opsBtn" onClick={onRefresh} style={{ fontSize: "0.78rem" }}>Refresh</button>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {items.map((it) => {
          const isBusy = !!busy[it.id];
          return (
            <div
              key={it.id}
              style={{
                display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap",
                padding: "10px 12px", borderRadius: 8,
                border: "1px solid var(--border)", background: "var(--bg-inset)",
                opacity: isBusy ? 0.55 : 1,
              }}
            >
              <span style={{ fontWeight: 700, fontSize: "0.95rem", minWidth: 64 }}>{it.symbol}</span>
              {variant === "screening" ? (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", flex: 1, alignItems: "center" }}>
                  {it.sonnet_view ? (
                    <>
                      <span className={`opsPill ${viewColor(it.sonnet_view)}`} style={{ fontSize: "0.68rem" }}>
                        {it.sonnet_view}
                      </span>
                      {typeof it.sonnet_conviction === "number" && (
                        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                          conviction {it.sonnet_conviction}
                        </span>
                      )}
                      {typeof it.sonnet_upside_pct === "number" && (
                        <span style={{ fontSize: "0.72rem", color: it.sonnet_upside_pct >= 0 ? "var(--pos, #16a34a)" : "var(--neg, #dc2626)" }}>
                          {it.sonnet_upside_pct >= 0 ? "+" : ""}{it.sonnet_upside_pct}% upside
                        </span>
                      )}
                    </>
                  ) : (
                    <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                      {it.source === "new_eligible" ? "newly eligible · not yet pre-screened" : "awaiting Sonnet pre-screen"}
                    </span>
                  )}
                </div>
              ) : (
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", flex: 1 }}>
                  {(it.trigger_names.length ? it.trigger_names : [it.source]).map((t) => (
                    <span key={t} className="opsPill opsPill-warn" style={{ fontSize: "0.68rem" }}>
                      {t.replace(/_/g, " ")}
                    </span>
                  ))}
                </div>
              )}
              <span style={{ color: "var(--muted)", fontSize: "0.72rem" }}>{ago(it.detected_at)}</span>
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  disabled={isBusy}
                  onClick={() => onApprove(it.id, { tier: "deep" })}
                  style={btn("var(--accent, #1A8FD4)")}
                  title="Run Lead Analyst using configured provider with the deep tier model"
                >Run · Auto</button>
                <button
                  disabled={isBusy}
                  onClick={() => onApprove(it.id, { provider: "anthropic", tier: "deep" })}
                  style={btn("rgba(74,222,128,0.18)")}
                  title="Run Lead Analyst on Anthropic's deep-tier default"
                >Run · Anthropic</button>
                <button
                  disabled={isBusy}
                  onClick={() => onApprove(it.id, { provider: "openai", tier: "deep" })}
                  style={btn("rgba(59,130,246,0.20)")}
                  title="Run Lead Analyst on OpenAI's deep-tier default"
                >Run · OpenAI</button>
                <button
                  disabled={isBusy}
                  onClick={() => onDismiss(it.id)}
                  style={btn("transparent")}
                  title="Dismiss — do not re-analyze"
                >Dismiss</button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function SectionHeader({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", gap: 12, margin: "18px 0 10px" }}>
      <h2 className="opsSectionTitle" style={{ margin: 0, fontSize: "1.15rem" }}>
        {title}
      </h2>
      {subtitle && <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{subtitle}</span>}
    </div>
  );
}

function EmptyState({ label }: { label: string }) {
  return (
    <div style={{ padding: "14px 0", color: "var(--muted)", fontSize: "0.85rem", textAlign: "center" }}>
      {label}
    </div>
  );
}

const LLM_CONFIG_USE_CASES = [
  "lead_analyst",
  "advisor_chat",
  "advisor_agentic",
  "portfolio_review",
  "market_read",
  "deploy_verification",
  "ipo_analyst",
  "narrative_composer",
  "assumptions_researcher",
  "etf_verdict",
  "research_planner",
  "screenshot_extract",
  "llm_judge",
  "embeddings",
];

function LlmConfigPanel({
  data,
  busy,
  onUpdate,
  onRefresh,
}: {
  data: LlmConfigResponse | null;
  busy: Record<string, boolean>;
  onUpdate: (useCase: string, patch: LlmConfigPatch) => void;
  onRefresh: () => void;
}) {
  const items = useMemo(() => {
    const all = data?.items ?? [];
    const byKey = new Map(all.map((it) => [it.use_case, it]));
    return LLM_CONFIG_USE_CASES.map((k) => byKey.get(k)).filter(Boolean) as NonNullable<LlmConfigResponse["items"]>;
  }, [data]);

  if (!data) {
    return <EmptyState label="Loading LLM config ..." />;
  }

  const selectStyle: CSSProperties = {
    width: "100%",
    minWidth: 108,
    borderRadius: 6,
    border: "1px solid var(--border)",
    background: "var(--bg)",
    color: "var(--fg)",
    padding: "5px 7px",
    fontSize: "0.74rem",
  };

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginBottom: 10, alignItems: "center" }}>
        <div style={{ color: "var(--muted)", fontSize: "0.78rem" }}>
          Auto mode resolves model from provider + tier. Explicit override is optional.
        </div>
        <button className="opsBtn" onClick={onRefresh} style={{ fontSize: "0.78rem" }}>Refresh</button>
      </div>
      <div style={{ border: "1px solid var(--border-soft)", borderRadius: 8, overflow: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.76rem", minWidth: 980 }}>
          <thead>
            <tr style={{ background: "color-mix(in srgb, var(--accent) 5%, transparent)" }}>
              <th style={th}>Use case</th>
              <th style={th}>Provider</th>
              <th style={th}>Tier</th>
              <th style={th}>Effective model</th>
              <th style={th}>Override</th>
              <th style={th}>Fallback</th>
              <th style={th}>Status</th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => {
              const isBusy = !!busy[it.use_case];
              const fallbackValue = it.fallback_provider ?? "";
              return (
                <tr key={it.use_case} style={{ borderTop: "1px solid var(--border-soft)", opacity: isBusy ? 0.55 : 1 }}>
                  <td style={{ ...td, minWidth: 180 }}>
                    <div style={{ fontWeight: 700 }}>{it.label}</div>
                    <div style={{ color: "var(--muted)", fontFamily: "var(--mono, ui-monospace, monospace)", fontSize: "0.68rem" }}>
                      {it.use_case}
                    </div>
                  </td>
                  <td style={td}>
                    <select
                      value={it.provider}
                      disabled={isBusy}
                      onChange={(e) => onUpdate(it.use_case, { provider: e.target.value as LlmProvider })}
                      style={selectStyle}
                    >
                      {(data.providers ?? []).map((p) => <option key={p} value={p}>{p}</option>)}
                    </select>
                  </td>
                  <td style={td}>
                    <select
                      value={it.tier}
                      disabled={isBusy || it.use_case === "embeddings"}
                      onChange={(e) => onUpdate(it.use_case, { tier: e.target.value as LlmTier })}
                      style={selectStyle}
                    >
                      {(data.tiers ?? []).map((t) => <option key={t} value={t}>{t}</option>)}
                    </select>
                  </td>
                  <td style={{ ...td, fontFamily: "var(--mono, ui-monospace, monospace)" }}>
                    {it.model}
                    <div style={{ color: "var(--muted)", fontFamily: "inherit", fontSize: "0.68rem" }}>
                      {it.source}
                    </div>
                  </td>
                  <td style={td}>
                    <input
                      key={`${it.use_case}:${it.model_override ?? ""}`}
                      defaultValue={it.model_override ?? ""}
                      disabled={isBusy}
                      placeholder="Auto"
                      onBlur={(e) => {
                        const next = e.currentTarget.value.trim();
                        if (next !== (it.model_override ?? "")) {
                          onUpdate(it.use_case, { model_override: next || null });
                        }
                      }}
                      style={{
                        ...selectStyle,
                        minWidth: 180,
                        fontFamily: "var(--mono, ui-monospace, monospace)",
                      }}
                    />
                  </td>
                  <td style={td}>
                    <select
                      value={fallbackValue}
                      disabled={isBusy || it.use_case === "embeddings"}
                      onChange={(e) => onUpdate(it.use_case, { fallback_provider: (e.target.value || null) as LlmProvider | null })}
                      style={selectStyle}
                    >
                      <option value="">none</option>
                      {(data.providers ?? []).map((p) => <option key={p} value={p}>{p}</option>)}
                    </select>
                    {it.fallback_model && (
                      <div style={{ color: "var(--muted)", fontFamily: "var(--mono, ui-monospace, monospace)", fontSize: "0.68rem", marginTop: 3 }}>
                        {it.fallback_model}
                      </div>
                    )}
                  </td>
                  <td style={td}>
                    <Pill
                      label={it.key_available ? "key ok" : "key missing"}
                      tone={it.key_available ? "ok" : "warn"}
                    />
                    {it.fallback_provider && (
                      <div style={{ marginTop: 4 }}>
                        <Pill
                          label={`fallback ${it.fallback_key_available ? "ok" : "missing"}`}
                          tone={it.fallback_key_available ? "ok" : "warn"}
                        />
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ─── Phase 7.20c: Gate detail routing ─────────────────────────────────────
//
// Each gate pill (G1-G8) is clickable and expands a per-gate detail panel
// here. G2 reuses the existing rich G2FreshnessDetail; other gates use
// GenericGateDetail (key-metric tile + metrics grid + failures + matching
// blocker text) or GateNoticePanel (fallback for gates whose backing
// compute isn't surfaced in the holistic response).

type GateMetaEntry = {
  display: string;
  threshold: string;
  evalName: string | null; // null for G4 (eval_api_latency — not in any dimension) and G6 (server-side compute_ops_data_freshness)
  keyMetric?: string;
  keyMetricFormat?: "percent" | "decimal" | "duration_s";
};

// Phase 7.21: 13 launch-readiness gates, each tied to a user-visible failure
// mode. Retired: old G1 (conviction vs SPY — legacy BUY/SELL taxonomy),
// old G5 (scheduler stability — observational only now), old G6 (ops data
// freshness — redundant with G1), old G7 (strategy alpha — no product).
const GATE_META: Record<string, GateMetaEntry> = {
  G1: {
    display: "Held data freshness",
    threshold: "held critical ≥95%, overall ≥0.85, insider cron alive",
    evalName: "eval_data_freshness",
  },
  G2: {
    display: "View-direction accuracy",
    threshold: "≥55% hit rate vs SPY (30d)",
    evalName: "eval_view_direction_accuracy",
    keyMetric: "hit_rate",
    keyMetricFormat: "percent",
  },
  G3: {
    display: "Target-price accuracy",
    threshold: "≥55% directional",
    evalName: "eval_valuation_accuracy",
    keyMetric: "directional_accuracy",
    keyMetricFormat: "percent",
  },
  G4: {
    display: "Narrative grounding",
    threshold: "≥80%",
    evalName: "eval_narrative_grounding",
    keyMetric: "grounding_rate",
    keyMetricFormat: "percent",
  },
  G5: {
    display: "API latency (p95)",
    threshold: "<3.0s",
    evalName: "eval_api_latency",
  },
  G6: {
    display: "Research card completeness",
    threshold: "≥95% of covered symbols",
    evalName: "eval_research_card_completeness",
    keyMetric: "completeness_rate",
    keyMetricFormat: "percent",
  },
  G7: {
    display: "Thesis consistency",
    threshold: "≥90% of active theses",
    evalName: "eval_thesis_consistency",
    keyMetric: "consistency_rate",
    keyMetricFormat: "percent",
  },
  G8: {
    display: "Scenario coherence",
    threshold: "≥80% of LA scenarios",
    evalName: "eval_scenario_coherence",
    keyMetric: "pass_rate",
    keyMetricFormat: "percent",
  },
  G9: {
    display: "API error rate",
    threshold: "<1% 5xx over 24h",
    evalName: "eval_api_error_rate",
    keyMetric: "error_rate",
    keyMetricFormat: "percent",
  },
  G10a: {
    display: "LA coverage — held",
    threshold: "≥95% of held refreshed <7d",
    evalName: "eval_la_pipeline_health",
    keyMetric: "held_fresh_rate",
    keyMetricFormat: "percent",
  },
  G10b: {
    display: "LA coverage — opportunities",
    threshold: "≥70% of top-N opps refreshed <7d",
    evalName: "eval_la_pipeline_health",
    keyMetric: "opp_fresh_rate",
    keyMetricFormat: "percent",
  },
  G11: {
    display: "Extreme-claim safety",
    threshold: "0 extreme-claim rows / 7d",
    evalName: "eval_extreme_claim_safety",
    keyMetric: "extreme_count",
    keyMetricFormat: "decimal",
  },
  G12: {
    display: "Cost per symbol",
    threshold: "avg ≤ $3",
    evalName: "eval_la_cost_per_symbol",
    keyMetric: "avg_cost_usd",
    keyMetricFormat: "decimal",
  },
  G13: {
    display: "Auth / session health",
    threshold: "≥99% success / 24h",
    evalName: "eval_auth_session_health",
    keyMetric: "success_rate",
    keyMetricFormat: "percent",
  },
};

function findEval(holistic: any, evalName: string | null): any | null {
  if (!evalName) return null;
  for (const dim of holistic?.dimensions ?? []) {
    for (const e of dim?.evals ?? []) {
      if (e?.name === evalName) return e;
    }
  }
  return null;
}

function findBlockerForGate(holistic: any, gate: string): string | null {
  const blockers: string[] = holistic?.blockers ?? [];
  // Blockers start with "G3 FAIL:" / "G2 FAIL:" etc
  const match = blockers.find((b) => String(b).trim().startsWith(`${gate} FAIL`));
  return match ?? null;
}

function GateDetailPanel({
  gate,
  holistic,
  freshnessEval,
  insiderHealthEval,
}: {
  gate: string;
  holistic: any;
  freshnessEval: any;
  insiderHealthEval: any;
}) {
  // Phase 7.21: G1 is now the held-data-freshness gate (was G2 pre-7.21).
  // G1 uses the rich G2FreshnessDetail component (name kept for historical
  // reasons; component renders a held-vs-opps freshness breakdown).
  if (gate === "G1") {
    if (!freshnessEval?.metrics) {
      return (
        <GateNoticePanel
          gate="G1"
          holistic={holistic}
          note="eval_data_freshness metrics not yet loaded"
        />
      );
    }
    return (
      <G2FreshnessDetail
        fresh={freshnessEval.metrics}
        insider={insiderHealthEval}
      />
    );
  }

  const meta = GATE_META[gate];
  if (!meta) {
    return <GateNoticePanel gate={gate} holistic={holistic} note="Unknown gate." />;
  }
  if (!meta.evalName) {
    return (
      <GateNoticePanel
        gate={gate}
        holistic={holistic}
        note={
          gate === "G4"
            ? "eval_api_latency is not registered in any dimension; its metrics aren't in the holistic response."
            : gate === "G6"
            ? "compute_ops_data_freshness runs server-side only; its raw metrics aren't surfaced in the holistic response."
            : "This gate's backing eval isn't in any dimension."
        }
      />
    );
  }

  const evalRow = findEval(holistic, meta.evalName);
  if (!evalRow) {
    return (
      <GateNoticePanel
        gate={gate}
        holistic={holistic}
        note={`${meta.evalName} not found in any dimension.`}
      />
    );
  }
  return <GenericGateDetail gate={gate} meta={meta} evalRow={evalRow} holistic={holistic} />;
}

function formatKeyMetric(value: number | null, fmt: GateMetaEntry["keyMetricFormat"]): string {
  if (value == null || Number.isNaN(value)) return "—";
  if (fmt === "percent") return `${(value * 100).toFixed(1)}%`;
  if (fmt === "duration_s") return `${value.toFixed(2)}s`;
  return value.toFixed(3);
}

function keyMetricTone(
  gate: string,
  value: number | null,
): "ok" | "warn" | "bad" | "neutral" {
  if (value == null) return "neutral";
  // Phase 7.21 — per-gate thresholds. Keep in sync with _check_launch_gates
  // in services/api/app/evals/eval_runner.py.
  switch (gate) {
    case "G2": // view-direction hit_rate ≥ 0.55
      return value >= 0.55 ? "ok" : value >= 0.5 ? "warn" : "bad";
    case "G3": // directional_accuracy ≥ 0.55
      return value >= 0.55 ? "ok" : value >= 0.5 ? "warn" : "bad";
    case "G4": // grounding_rate ≥ 0.80
      return value >= 0.8 ? "ok" : value >= 0.7 ? "warn" : "bad";
    case "G6": // completeness_rate ≥ 0.95
      return value >= 0.95 ? "ok" : value >= 0.90 ? "warn" : "bad";
    case "G7": // consistency_rate ≥ 0.90
      return value >= 0.9 ? "ok" : value >= 0.8 ? "warn" : "bad";
    case "G8": // scenario pass_rate ≥ 0.80
      return value >= 0.8 ? "ok" : value >= 0.7 ? "warn" : "bad";
    case "G9": // error_rate < 0.01 (LOWER is better)
      return value < 0.01 ? "ok" : value < 0.02 ? "warn" : "bad";
    case "G10a": // held_fresh_rate ≥ 0.95
      return value >= 0.95 ? "ok" : value >= 0.90 ? "warn" : "bad";
    case "G10b": // opp_fresh_rate ≥ 0.70
      return value >= 0.70 ? "ok" : value >= 0.60 ? "warn" : "bad";
    case "G11": // extreme_count == 0 (LOWER is better)
      return value === 0 ? "ok" : value <= 2 ? "warn" : "bad";
    case "G12": // avg_cost_usd ≤ $3 (LOWER is better)
      return value <= 3 ? "ok" : value <= 5 ? "warn" : "bad";
    case "G13": // success_rate ≥ 0.99
      return value >= 0.99 ? "ok" : value >= 0.97 ? "warn" : "bad";
    default:
      return "neutral";
  }
}

function GenericGateDetail({
  gate,
  meta,
  evalRow,
  holistic,
}: {
  gate: string;
  meta: GateMetaEntry;
  evalRow: any;
  holistic: any;
}) {
  const passed = evalRow?.passed ?? false;
  const skipped = evalRow?.skipped === true;
  // Phase 7.21e: read the gate's tri-state status for the badge
  const gateInfo = (holistic?.gates ?? {})[gate];
  const gateStatus: "pass" | "fail" | "skipped" =
    typeof gateInfo === "object" && gateInfo !== null
      ? (gateInfo.status ?? (gateInfo.passed ? "pass" : "fail"))
      : (gateInfo ? "pass" : "fail");
  const m = (evalRow?.metrics ?? {}) as Record<string, any>;
  const failures: string[] = Array.isArray(evalRow?.failures) ? evalRow.failures : [];
  const gateBlocker = findBlockerForGate(holistic, gate);

  // Extract key metric value if the metadata declares one.
  let keyValue: number | null = null;
  if (meta.keyMetric) {
    const raw = m[meta.keyMetric];
    if (typeof raw === "number" && !Number.isNaN(raw)) {
      keyValue = raw;
    } else if (typeof raw === "object" && raw != null && typeof raw.hit_rate === "number") {
      // G1 special case: eval_conviction_calibration.metrics.overall.hit_rate
      keyValue = raw.hit_rate;
    } else if (meta.keyMetric === "hit_rate" && typeof m.overall === "object") {
      // G1 fallback — the hit_rate lives inside .overall
      const oh = m.overall?.hit_rate;
      if (typeof oh === "number") keyValue = oh;
    }
  }

  // Build a compact metrics table — skip nested dicts / arrays.
  const simpleRows: Array<[string, any]> = [];
  for (const [k, v] of Object.entries(m)) {
    if (k === meta.keyMetric) continue;
    if (v == null) continue;
    if (typeof v === "number" || typeof v === "string" || typeof v === "boolean") {
      simpleRows.push([k, v]);
    } else if (Array.isArray(v)) {
      simpleRows.push([k, `[${v.length} items]`]);
    } else if (typeof v === "object") {
      simpleRows.push([k, `{${Object.keys(v).length} keys}`]);
    }
  }

  return (
    <div
      style={{
        marginTop: 14,
        padding: "12px 14px",
        borderRadius: 10,
        border: "1px solid var(--border-soft)",
        background: "color-mix(in srgb, var(--accent) 3%, transparent)",
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginBottom: 10 }}>
        <div style={{ fontWeight: 700, fontSize: "0.86rem" }}>
          {gate} · {meta.display}
        </div>
        <span
          style={{
            fontSize: "0.72rem",
            color:
              gateStatus === "skipped" ? "var(--tone-warn)"
              : gateStatus === "pass" ? "var(--tone-good)"
              : "var(--tone-bad)",
            fontWeight: 600,
          }}
        >
          {gateStatus === "skipped" ? "SKIPPED" : gateStatus === "pass" ? "PASS" : "FAIL"}
        </span>
        <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
          threshold {meta.threshold}
        </span>
      </div>

      {meta.keyMetric && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
            gap: 10,
            marginBottom: 12,
          }}
        >
          <FreshScoreTile
            label={meta.keyMetric.replace(/_/g, " ")}
            sublabel={`gate threshold: ${meta.threshold}`}
            value={formatKeyMetric(keyValue, meta.keyMetricFormat)}
            tone={keyMetricTone(gate, keyValue)}
          />
        </div>
      )}

      {simpleRows.length > 0 && (
        <div
          style={{
            border: "1px solid var(--border-soft)",
            borderRadius: 8,
            overflow: "hidden",
            marginBottom: 10,
          }}
        >
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
            <tbody>
              {simpleRows.map(([k, v]) => (
                <tr key={k} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ ...td, fontWeight: 600, width: "40%", color: "var(--muted)" }}>
                    {k}
                  </td>
                  <td style={{ ...td, fontFamily: "var(--mono, ui-monospace, monospace)" }}>
                    {typeof v === "number" ? v.toString() : String(v)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {failures.length > 0 && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginBottom: 6 }}>
          <strong style={{ color: "var(--tone-bad)" }}>Failures</strong> (top {Math.min(5, failures.length)}):
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {failures.slice(0, 5).map((f, i) => (
              <li key={i} style={{ marginTop: 2 }}>
                {String(f)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {gateBlocker && (
        <div
          style={{
            marginTop: 8,
            padding: "8px 10px",
            borderRadius: 6,
            background: "color-mix(in srgb, #ff6b6b 10%, transparent)",
            border: "1px solid color-mix(in srgb, #ff6b6b 30%, var(--border-soft))",
            fontSize: "0.74rem",
            color: "#f9adad",
            whiteSpace: "pre-line",
            fontFamily: "var(--mono, ui-monospace, SFMono-Regular, monospace)",
          }}
        >
          {gateBlocker}
        </div>
      )}
    </div>
  );
}

function GateNoticePanel({
  gate,
  holistic,
  note,
}: {
  gate: string;
  holistic: any;
  note: string;
}) {
  const meta = GATE_META[gate];
  const gateInfo = (holistic?.gates ?? {})[gate];
  const status: "pass" | "fail" | "skipped" =
    typeof gateInfo === "object" && gateInfo !== null
      ? (gateInfo.status ?? (gateInfo.passed ? "pass" : "fail"))
      : (gateInfo ? "pass" : "fail");
  const blocker = findBlockerForGate(holistic, gate);

  return (
    <div
      style={{
        marginTop: 14,
        padding: "12px 14px",
        borderRadius: 10,
        border: "1px solid var(--border-soft)",
        background: "color-mix(in srgb, var(--accent) 3%, transparent)",
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginBottom: 8 }}>
        <div style={{ fontWeight: 700, fontSize: "0.86rem" }}>
          {gate}
          {meta ? ` · ${meta.display}` : ""}
        </div>
        <span
          style={{
            fontSize: "0.72rem",
            color:
              status === "skipped" ? "var(--tone-warn)"
              : status === "pass" ? "var(--tone-good)"
              : "var(--tone-bad)",
            fontWeight: 600,
          }}
        >
          {status === "skipped" ? "SKIPPED" : status === "pass" ? "PASS" : "FAIL"}
        </span>
        {meta && (
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
            threshold {meta.threshold}
          </span>
        )}
      </div>
      {blocker && (
        <div
          style={{
            padding: "8px 10px",
            borderRadius: 6,
            background: "color-mix(in srgb, #ff6b6b 10%, transparent)",
            border: "1px solid color-mix(in srgb, #ff6b6b 30%, var(--border-soft))",
            fontSize: "0.74rem",
            color: "#f9adad",
            whiteSpace: "pre-line",
            fontFamily: "var(--mono, ui-monospace, SFMono-Regular, monospace)",
            marginBottom: 8,
          }}
        >
          {blocker}
        </div>
      )}
      <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontStyle: "italic" }}>
        {note}
      </div>
    </div>
  );
}

// Phase 7.18 — surface the G2 data-freshness eval's rich metrics on the
// Launch Readiness section. Renders held-vs-opps fresh pcts, per-source
// breakdown, failing symbols, and the insider pipeline alive status.
function G2FreshnessDetail({ fresh, insider }: { fresh: any; insider: any }) {
  const heldCritical = typeof fresh?.held_critical_fresh_pct === "number" ? fresh.held_critical_fresh_pct : null;
  const heldOverall = typeof fresh?.held_overall_score === "number" ? fresh.held_overall_score : null;
  const oppCritical = typeof fresh?.opportunities_critical_fresh_pct === "number" ? fresh.opportunities_critical_fresh_pct : null;
  const nHeld = fresh?.n_held ?? 0;
  const nOpps = fresh?.n_opportunities ?? 0;
  const floorSkipped = fresh?.early_stage_floor_skipped === true;
  const perSource = (fresh?.per_source ?? {}) as Record<string, any>;

  // Collect failing symbols across all sources for both buckets
  const failingHeld = new Set<string>();
  const failingOpp = new Set<string>();
  Object.values(perSource).forEach((s: any) => {
    (s?.held_failing_symbols ?? []).forEach((sym: string) => failingHeld.add(sym));
    (s?.opp_failing_symbols ?? []).forEach((sym: string) => failingOpp.add(sym));
  });

  const insiderAlive = insider?.passed !== false;
  const insiderAge = insider?.metrics?.age_hours;
  const insiderSkipped = insider?.skipped === true;

  const pctTone = (pct: number | null, threshold: number): "ok" | "warn" | "bad" | "neutral" => {
    if (pct == null) return "neutral";
    if (pct >= threshold) return "ok";
    if (pct >= threshold - 0.10) return "warn";
    return "bad";
  };

  const fmtPct = (pct: number | null) =>
    pct == null ? "—" : `${(pct * 100).toFixed(1)}%`;

  return (
    <div
      style={{
        marginTop: 14,
        padding: "12px 14px",
        borderRadius: 10,
        border: "1px solid var(--border-soft)",
        background: "color-mix(in srgb, var(--accent) 3%, transparent)",
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginBottom: 10 }}>
        <div style={{ fontWeight: 700, fontSize: "0.86rem" }}>G2 data freshness</div>
        <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
          {nHeld} held · {nOpps} opportunities
          {floorSkipped && " · early-stage floor (held check skipped)"}
        </span>
      </div>

      {/* Three score tiles: held critical, held overall, opps critical */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 10,
          marginBottom: 12,
        }}
      >
        <FreshScoreTile
          label="Held critical"
          sublabel="price + consensus, ≥95% to pass"
          value={fmtPct(heldCritical)}
          tone={pctTone(heldCritical, 0.95)}
        />
        <FreshScoreTile
          label="Held overall"
          sublabel="0.8·critical + 0.2·soft, ≥0.85"
          value={heldOverall != null ? heldOverall.toFixed(2) : "—"}
          tone={
            heldOverall == null
              ? "neutral"
              : heldOverall >= 0.85
              ? "ok"
              : heldOverall >= 0.75
              ? "warn"
              : "bad"
          }
        />
        <FreshScoreTile
          label="Opportunities critical"
          sublabel="soft-warn only — does not block"
          value={fmtPct(oppCritical)}
          tone={pctTone(oppCritical, 0.80)}
        />
        <FreshScoreTile
          label="Insider pipeline"
          sublabel={
            insiderSkipped
              ? "no data yet"
              : insiderAlive
              ? `alive · last refresh ${insiderAge != null ? `${Math.round(insiderAge)}h ago` : "recent"}`
              : "dead — no run >14d"
          }
          value={insiderSkipped ? "—" : insiderAlive ? "✓" : "✗"}
          tone={insiderSkipped ? "neutral" : insiderAlive ? "ok" : "bad"}
        />
      </div>

      {/* Per-source breakdown table */}
      {Object.keys(perSource).length > 0 && (
        <div
          style={{
            border: "1px solid var(--border-soft)",
            borderRadius: 8,
            overflow: "hidden",
            marginBottom: 10,
          }}
        >
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
            <thead>
              <tr style={{ background: "color-mix(in srgb, var(--accent) 5%, transparent)" }}>
                <th style={th}>Source</th>
                <th style={th}>Held fresh</th>
                <th style={th}>Held stale</th>
                <th style={th}>Held starving</th>
                <th style={th}>Held failing</th>
                <th style={th}>Opp fresh</th>
                <th style={th}>Opp stale</th>
                <th style={th}>Opp starving</th>
                <th style={th}>Opp failing</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(perSource).map(([src, s]: [string, any]) => (
                <tr key={src} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ ...td, fontWeight: 600 }}>{src}</td>
                  <td style={td}>{s?.held_fresh ?? 0}</td>
                  <td style={tdMuted(s?.held_stale)}>{s?.held_stale ?? 0}</td>
                  <td style={tdMuted(s?.held_starving)}>{s?.held_starving ?? 0}</td>
                  <td style={tdBad(s?.held_failing)}>{s?.held_failing ?? 0}</td>
                  <td style={td}>{s?.opp_fresh ?? 0}</td>
                  <td style={tdMuted(s?.opp_stale)}>{s?.opp_stale ?? 0}</td>
                  <td style={tdMuted(s?.opp_starving)}>{s?.opp_starving ?? 0}</td>
                  <td style={tdBad(s?.opp_failing)}>{s?.opp_failing ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Failing symbols (consecutive_failures >= 5) */}
      {(failingHeld.size > 0 || failingOpp.size > 0) && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
          <strong style={{ color: "var(--tone-bad)" }}>
            Symbols actively failing refresh
          </strong>{" "}
          (consecutive_failures ≥ 5):
          {failingHeld.size > 0 && (
            <div style={{ marginTop: 4 }}>
              · held: <code>{Array.from(failingHeld).sort().join(", ")}</code>
            </div>
          )}
          {failingOpp.size > 0 && (
            <div style={{ marginTop: 2 }}>
              · opportunities: <code>{Array.from(failingOpp).sort().slice(0, 10).join(", ")}</code>
              {failingOpp.size > 10 ? ` …+${failingOpp.size - 10} more` : ""}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const th: CSSProperties = {
  padding: "6px 8px",
  textAlign: "left",
  fontWeight: 600,
  color: "var(--muted)",
  fontSize: "0.7rem",
  textTransform: "uppercase",
  letterSpacing: "0.03em",
};
const td: CSSProperties = { padding: "6px 8px", textAlign: "left" };
const tdMuted = (n: number | undefined): CSSProperties => ({
  ...td,
  color: (n ?? 0) > 0 ? "var(--tone-warn)" : "var(--muted)",
});
const tdBad = (n: number | undefined): CSSProperties => ({
  ...td,
  color: (n ?? 0) > 0 ? "var(--tone-bad)" : "var(--muted)",
  fontWeight: (n ?? 0) > 0 ? 600 : 400,
});

function FreshScoreTile({
  label, sublabel, value, tone,
}: {
  label: string;
  sublabel: string;
  value: string;
  tone: "ok" | "warn" | "bad" | "neutral";
}) {
  const color =
    tone === "ok" ? "var(--tone-good)"
    : tone === "warn" ? "var(--tone-warn)"
    : tone === "bad" ? "var(--tone-bad)"
    : "var(--muted)";
  return (
    <div
      style={{
        padding: "10px 12px",
        borderRadius: 8,
        border: "1px solid var(--border-soft)",
        background: "var(--bg)",
      }}
    >
      <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600 }}>{label}</div>
      <div style={{ fontSize: "1.4rem", fontWeight: 800, color, marginTop: 2, letterSpacing: "-0.02em" }}>
        {value}
      </div>
      <div style={{ fontSize: "0.66rem", color: "var(--muted)", marginTop: 3, lineHeight: 1.3 }}>
        {sublabel}
      </div>
    </div>
  );
}

function DimensionTile({ dim }: { dim: any }) {
  const score = typeof dim?.score === "number" ? Math.round(dim.score) : null;
  const weight = typeof dim?.weight === "number" ? Math.round(dim.weight * 100) : null;
  const tone = scoreTone(score);
  const topFailure = (dim?.key_failures ?? [])[0];
  return (
    <div
      style={{
        borderRadius: 10,
        padding: "12px 14px",
        border: "1px solid var(--border-soft)",
        background: "color-mix(in srgb, var(--accent) 4%, transparent)",
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <div style={{ fontWeight: 700, fontSize: "0.86rem" }}>{dim?.display_name || dim?.name}</div>
        <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{weight != null ? `${weight}%` : ""}</span>
      </div>
      <div
        style={{
          fontSize: "1.7rem",
          fontWeight: 800,
          letterSpacing: "-0.03em",
          color:
            tone === "ok" ? "var(--tone-good)" :
            tone === "warn" ? "var(--tone-warn)" :
            tone === "bad" ? "var(--tone-bad)" : "var(--muted)",
          marginTop: 3,
        }}
      >
        {score ?? "—"}
      </div>
      {topFailure && (
        <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", marginTop: 4, lineHeight: 1.35 }}>
          {String(topFailure).slice(0, 100)}
        </div>
      )}
    </div>
  );
}

function ScorerTile({ evalRow }: { evalRow: any }) {
  const name = evalRow?.name || "unknown";
  const displayName = name
    .replace(/^eval_/, "")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c: string) => c.toUpperCase());
  const passed = evalRow?.passed;
  const skipped = evalRow?.skipped;
  const tone: Tone = skipped ? "neutral" : passed ? "ok" : "bad";
  const topMetric = evalRow?.metrics || {};
  const failuresPeek = (evalRow?.failures ?? [])[0];

  // Try to find a meaningful numeric metric: pass_rate, inclusion_rate, mean_base_cv, etc.
  const numericKey = ["pass_rate", "inclusion_rate", "catastrophic_rate", "mean_base_cv"]
    .find((k) => typeof topMetric[k] === "number");
  const numericVal = numericKey != null ? topMetric[numericKey] : null;

  return (
    <div
      style={{
        borderRadius: 8,
        padding: "10px 12px",
        border: "1px solid var(--border-soft)",
        background: "color-mix(in srgb, var(--accent) 3%, transparent)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
        <span style={{ fontWeight: 600, fontSize: "0.78rem" }}>{displayName}</span>
        <Pill label={skipped ? "skip" : passed ? "pass" : "fail"} tone={tone} />
      </div>
      {numericVal != null && (
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 4 }}>
          {numericKey}: {typeof numericVal === "number" ? numericVal.toFixed(3) : String(numericVal)}
        </div>
      )}
      {!passed && failuresPeek && !skipped && (
        <div style={{ fontSize: "0.7rem", color: "var(--tone-bad)", marginTop: 3, lineHeight: 1.35 }}>
          {String(failuresPeek).slice(0, 90)}
        </div>
      )}
    </div>
  );
}

function PredictiveAccuracyRow({ data }: { data: any }) {
  if (!data || data.skipped) {
    return <EmptyState label="Predictive accuracy metrics accumulate 60–90 days of forward returns before publishing." />;
  }
  const metrics = data?.metrics ?? {};
  const tiles = [
    {
      key: "information_coefficient",
      label: "IC (Spearman)",
      fmt: (v: number) => v.toFixed(3),
      tone: (v: number) => (v >= 0.10 ? "ok" : v >= 0.05 ? "warn" : "bad") as Tone,
    },
    {
      key: "hit_rate_90d",
      // Phase 7.14a — auto-promote to 60d when backend reports horizon_days=60
      // (happens before Dawo accrues enough 90d-matured verdicts). The same
      // metric key `hit_rate_90d` is kept so nothing else changes.
      label: "Hit rate",
      fmt: (v: number) => `${(v * 100).toFixed(1)}%`,
      tone: (v: number) => (v >= 0.60 ? "ok" : v >= 0.55 ? "warn" : "bad") as Tone,
    },
    {
      key: "profit_factor",
      label: "Profit factor",
      fmt: (v: number) => v.toFixed(2),
      tone: (v: number) => (v >= 2.0 ? "ok" : v >= 1.5 ? "warn" : "bad") as Tone,
    },
    {
      key: "brier_score",
      label: "Brier score",
      fmt: (v: number) => v.toFixed(3),
      tone: (v: number) => (v <= 0.20 ? "ok" : v <= 0.25 ? "warn" : "bad") as Tone,
    },
  ];
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
        gap: 10,
      }}
    >
      {tiles.map(({ key, label, fmt, tone }) => {
        const m = metrics?.[key];
        const value = m?.value;
        const sampleSize = m?.sample_size;
        const publishable = m?.publishable;
        const horizonDays = m?.horizon_days; // Phase 7.14a
        const t: Tone = typeof value === "number" && publishable ? tone(value) : "neutral";

        // Suffix the horizon into the label when applicable (hit_rate, IC, quintile spread)
        const displayLabel = (() => {
          if (horizonDays == null) return label;
          // Only label-decorate for hit rate + IC + quintile (not profit factor / brier)
          if (key === "hit_rate_90d") return `Hit rate · ${horizonDays}d`;
          if (key === "information_coefficient") return `IC (Spearman · ${horizonDays}d)`;
          return label;
        })();

        // Show "(90d cohort maturing)" caption when we fell back to a shorter horizon
        const horizonSubtitle =
          typeof horizonDays === "number" && horizonDays < 90 && publishable
            ? `${horizonDays}d · 90d cohort maturing`
            : null;

        return (
          <div
            key={key}
            style={{
              borderRadius: 10,
              padding: "10px 12px",
              border: "1px solid var(--border-soft)",
            }}
          >
            <div style={{ fontSize: "0.74rem", color: "var(--muted)", fontWeight: 600 }}>{displayLabel}</div>
            <div
              style={{
                fontSize: "1.4rem",
                fontWeight: 800,
                letterSpacing: "-0.02em",
                color:
                  t === "ok" ? "var(--tone-good)" :
                  t === "warn" ? "var(--tone-warn)" :
                  t === "bad" ? "var(--tone-bad)" : "var(--muted)",
                marginTop: 2,
              }}
            >
              {typeof value === "number" && publishable ? fmt(value) : "—"}
            </div>
            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>
              {sampleSize != null ? `n = ${sampleSize}` : "pending"}
              {horizonSubtitle && (
                <span style={{ color: "var(--tone-warn)", marginLeft: 6 }}>· {horizonSubtitle}</span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ── Phase 7.14b — PIT backtest Section 2a ─────────────────────────────────

const _PIT_METHOD_ORDER = ["dcf", "peer", "forward_pe", "peg", "consensus_pt"];
const _PIT_METHOD_LABELS: Record<string, string> = {
  dcf: "DCF",
  peer: "Peer",
  forward_pe: "Forward P/E",
  peg: "PEG",
  consensus_pt: "Consensus PT",
};

function _fmtAnchor(iso: string): string {
  // "2024-10-01" → "Oct '24"
  const [yr, mo] = iso.split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const mi = parseInt(mo, 10) - 1;
  const yy = yr.slice(-2);
  return `${months[mi] || mo} '${yy}`;
}

// ── PipelineCoverageBars — Section 1.6: aggregate coverage by source ──────
//
// Reuses the per-symbol prereq matrix from /eval/latest-pipeline-cohort.
// PipelineCohortPanel above shows symbol-by-symbol; this aggregates the
// SAME data into one row per source, answering "how widely populated is
// each upstream signal across the recently-analyzed universe?". No
// new endpoint — pure frontend rollup.

function PipelineCoverageBars({ data }: { data: any }) {
  if (!data) return <EmptyState label="Loading pipeline coverage …" />;
  if (data.ok === false) return <EmptyState label={`Coverage lookup failed: ${data?.error || "unknown"}`} />;

  const cohort: any[] = Array.isArray(data.cohort) ? data.cohort : [];
  const total = cohort.length;
  if (total === 0) return <EmptyState label="No symbols in the recent cohort window." />;

  const rows = PREREQ_COLS.map(({ key, label, tooltip }) => {
    const populated = cohort.filter((c) => c?.prereqs?.[key] === true).length;
    const pct = total > 0 ? populated / total : 0;
    return { key, label, tooltip, populated, pct };
  }).sort((a, b) => b.pct - a.pct);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
        {total} symbol{total === 1 ? "" : "s"} in the LA-v2 cohort (last 7 days). Sources sorted by coverage.
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {rows.map((r) => {
          const tone: Tone = r.pct >= 0.85 ? "ok" : r.pct >= 0.6 ? "warn" : "bad";
          const barColor =
            tone === "ok"
              ? "var(--tone-good, #4ade80)"
              : tone === "warn"
              ? "var(--tone-warn, #fbbf24)"
              : "var(--tone-bad, #f87171)";
          return (
            <div
              key={r.key}
              title={r.tooltip}
              style={{
                display: "grid",
                gridTemplateColumns: "120px 1fr 100px",
                gap: 10,
                alignItems: "center",
                padding: "5px 0",
              }}
            >
              <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>
                {r.tooltip.split(" — ")[0] || r.label}
              </div>
              <div
                style={{
                  position: "relative",
                  height: 14,
                  background: "var(--border-soft, rgba(255,255,255,0.06))",
                  borderRadius: 4,
                  overflow: "hidden",
                }}
              >
                <div
                  style={{
                    position: "absolute",
                    inset: 0,
                    width: `${r.pct * 100}%`,
                    background: barColor,
                    opacity: 0.85,
                    transition: "width 0.3s ease",
                  }}
                />
              </div>
              <div
                style={{
                  fontSize: "0.78rem",
                  fontVariantNumeric: "tabular-nums",
                  textAlign: "right",
                  fontFamily: "var(--mono, ui-monospace, monospace)",
                  color: tone === "bad" ? "var(--tone-bad, #f87171)" : "var(--text)",
                }}
              >
                {(r.pct * 100).toFixed(0)}% · {r.populated}/{total}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}


// ── ForwardPredictionPanel — Section 1.7: directional accuracy by horizon ──

function ForwardPredictionPanel({ data }: { data: any }) {
  if (!data) return <EmptyState label="Loading forward prediction tracker …" />;
  if (data.ok === false) return <EmptyState label={`Forward accuracy lookup failed: ${data?.error || "unknown"}`} />;

  const horizons = data.horizons || {};
  const summary = data.summary || {};
  const order = ["30d", "60d", "90d", "180d"] as const;
  const benchmark: string = data.benchmark || "SPY";

  const readyCount = summary.ready_horizons ?? 0;
  if (readyCount === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>
          No horizons have enough matured POS / NEG predictions yet to evaluate.
        </div>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
          Each row needs a price ~30 / 60 / 90 / 180 days after the LA ran AND a
          matching SPY price. Will populate as the LA-v2 row history matures.
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* Summary */}
      <div style={{ display: "flex", gap: 16, alignItems: "baseline", flexWrap: "wrap" }}>
        <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
          Benchmark: <strong>{benchmark}</strong>
        </div>
        <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
          Ready horizons: <strong>{readyCount}/4</strong>
        </div>
        {summary.best_horizon && summary.best_hit_rate != null && (
          <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
            Best horizon: <strong>{summary.best_horizon}</strong> at{" "}
            <strong>{(summary.best_hit_rate * 100).toFixed(0)}%</strong>
          </div>
        )}
      </div>

      {/* Per-horizon tiles */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
          gap: 10,
        }}
      >
        {order.map((h) => {
          const row = horizons[h] || {};
          const ready = !!row.ready;
          const hr = row.hit_rate;
          const total = row.total_evaluated;
          const posHit = row.positive_hit_rate;
          const negHit = row.negative_hit_rate;
          const threshold = row.threshold ?? 0.55;
          const tone: Tone = !ready
            ? "neutral"
            : typeof hr === "number" && hr >= threshold
            ? "ok"
            : typeof hr === "number" && hr >= threshold - 0.05
            ? "warn"
            : "bad";
          const toneColor =
            tone === "ok"
              ? "var(--tone-good, #4ade80)"
              : tone === "warn"
              ? "var(--tone-warn, #fbbf24)"
              : tone === "bad"
              ? "var(--tone-bad, #f87171)"
              : "var(--muted)";
          return (
            <div
              key={h}
              style={{
                padding: "12px 14px",
                background: "var(--card, #16181c)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 8,
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                <div style={{ fontSize: "0.84rem", fontWeight: 700, letterSpacing: "0.04em" }}>{h}</div>
                {ready && (
                  <Pill
                    label={typeof hr === "number" && hr >= threshold ? "above target" : "below target"}
                    tone={tone}
                  />
                )}
              </div>
              {ready ? (
                <>
                  <div
                    style={{
                      fontSize: "1.5rem",
                      fontWeight: 800,
                      color: toneColor,
                      fontVariantNumeric: "tabular-nums",
                      lineHeight: 1.1,
                    }}
                  >
                    {typeof hr === "number" ? `${(hr * 100).toFixed(0)}%` : "—"}
                  </div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
                    {row.correct ?? 0}/{total ?? 0} correct vs {benchmark}
                  </div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5 }}>
                    POS{" "}
                    <strong style={{ color: "var(--text)" }}>
                      {typeof posHit === "number" ? `${(posHit * 100).toFixed(0)}%` : "—"}
                    </strong>{" "}
                    ({row.positive_correct ?? 0}/{row.positive_total ?? 0})
                    {" · "}NEG{" "}
                    <strong style={{ color: "var(--text)" }}>
                      {typeof negHit === "number" ? `${(negHit * 100).toFixed(0)}%` : "—"}
                    </strong>{" "}
                    ({row.negative_correct ?? 0}/{row.negative_total ?? 0})
                  </div>
                </>
              ) : (
                <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.4 }}>
                  Not ready · {row.skipped_reason || "insufficient_data"}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5 }}>
        Methodology: for each LA-v2 POSITIVE / NEGATIVE call where (run_ts ≤ now − horizon),
        compare symbol return vs {benchmark} return over the horizon. POSITIVE is correct
        when symbol outperforms {benchmark}; NEGATIVE is correct when symbol underperforms.
        NEUTRAL rows aren't graded. Threshold for "above target" is 55%.
      </div>
    </div>
  );
}


// ── PipelineCohortPanel — Section 1.5: full-data + pipeline-compliant cohort table ──

// Phase GG3 — composite "pipeline_compliant" gate breakdown. The cohort
// endpoint returns a `compliance_breakdown` per row + aggregate
// `gate_counts` in the summary; these maps render labels + tooltips.
const GATE_LABELS: Record<string, string> = {
  f8_forward_pe: "F8 forward_pe",
  f8_peer_multiples: "F8 peer_multiples",
  modeling_frame: "Modeling frame",
  key_opportunities_2plus: "Key opps ≥ 2",
  stress_summary: "Stress summary",
  narrative_sensitivity_4plus: "Narrative drivers ≥ 4",
  caveats_2plus: "Caveats ≥ 2",
  bull_bear_evidence: "Bull/bear evidence",
  primary_risk: "Primary risk",
  narrative_llm_or_canonical: "Composer non-fallback",
};

const GATE_TOOLTIPS: Record<string, string> = {
  f8_forward_pe: "Phase 7.6 F8 — every scenario has forward_pe.{multiple|mode='auto_approved'}",
  f8_peer_multiples: "Phase 7.6 — every scenario has peer_multiples.{ev_ebitda_multiple|mode='auto_approved'}",
  modeling_frame: "Phase 7.5 Stage 1 — modeling_frame.business_model populated",
  key_opportunities_2plus: "Phase GG3 — modeling_frame.key_opportunities_to_model has ≥2 items",
  stress_summary: "Phase GG3 Stage 3.5 — run_scenario_stress called; stress_summary persisted",
  narrative_sensitivity_4plus: "Phase L2 — narrative_sensitivity_drivers has ≥4 items (reconciler-required)",
  caveats_2plus: "Phase GG3 — caveats list has ≥2 testable risks (reconciler-required)",
  bull_bear_evidence: "bull_champion + adversarial_challenge items present (Thesis tab evidence panel)",
  primary_risk: "checklist.primary_risk populated (BullBearEvidence + RisksTab callout)",
  narrative_llm_or_canonical: "Composer used llm_post_reconcile or canonical_template (NOT agent_draft_fallback)",
};

const PREREQ_COLS: { key: string; label: string; tooltip: string }[] = [
  { key: "screen", label: "scr", tooltip: "screen_results — sector + price + market cap (BLOCKING)" },
  { key: "beta", label: "β", tooltip: "symbol_beta — Damodaran-style regression β (audit fix #3)" },
  { key: "risks", label: "rsk", tooltip: "filing_risk_factors — Item 1A Haiku extract" },
  { key: "opps", label: "opp", tooltip: "filing_opportunities — Item 7 MD&A Haiku extract" },
  { key: "transc", label: "trx", tooltip: "earnings_transcript_signals — last 4 quarters" },
  { key: "segm", label: "seg", tooltip: "company_segments — FMP segmentation feed" },
  { key: "assump", label: "asm", tooltip: "symbol_assumptions — calibrator output" },
  { key: "prices", label: "px", tooltip: "market_price_daily — ≥250 rows for clean β regression" },
];

function PipelineCohortPanel({ data }: { data: any }) {
  const [showOnlyFullData, setShowOnlyFullData] = useState(false);
  const [showOnlyFallback, setShowOnlyFallback] = useState(false);

  if (!data) return <EmptyState label="Loading pipeline cohort …" />;
  if (data.ok === false) return <EmptyState label={`Cohort lookup failed: ${data?.error || "unknown"}`} />;

  const summary = data.summary || {};
  const cohort: any[] = Array.isArray(data.cohort) ? data.cohort : [];

  let filtered = cohort;
  if (showOnlyFullData) filtered = filtered.filter((r) => r.prereqs_complete);
  if (showOnlyFallback) filtered = filtered.filter((r) => r.narrative_source === "canonical_template");

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* Summary tiles */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
          gap: 10,
        }}
      >
        <CoverageTile label="Total in cohort" pct={null} valueOverride={String(summary.total_symbols ?? 0)} />
        <CoverageTile
          label="Full data ✓"
          pct={summary.total_symbols ? summary.full_data / summary.total_symbols : null}
          valueOverride={`${summary.full_data ?? 0}/${summary.total_symbols ?? 0}`}
        />
        <CoverageTile
          label="Rich thesis ✓"
          pct={summary.total_symbols ? summary.rich_thesis / summary.total_symbols : null}
          valueOverride={`${summary.rich_thesis ?? 0}/${summary.total_symbols ?? 0}`}
        />
        <CoverageTile
          label="Canonical fallback ✗"
          pct={null}
          valueOverride={String(summary.canonical_fallback ?? 0)}
          tone={summary.canonical_fallback > 0 ? "warn" : "ok"}
        />
        <CoverageTile
          label="Pipeline compliant ✓"
          pct={summary.total_symbols ? summary.pipeline_compliant / summary.total_symbols : null}
          valueOverride={`${summary.pipeline_compliant ?? 0}/${summary.total_symbols ?? 0}`}
        />
      </div>

      {/* Per-gate drilldown — what's blocking compliance? */}
      {summary.gate_counts && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginBottom: 2 }}>
            Compliance gates (passes / total):
          </div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
              gap: 6,
            }}
          >
            {Object.entries(summary.gate_counts).map(([gate, passed]) => {
              const total = summary.total_symbols || 0;
              const pct = total > 0 ? (passed as number) / total : 0;
              const tone: Tone = pct >= 0.9 ? "ok" : pct >= 0.6 ? "warn" : "bad";
              const color =
                tone === "ok"
                  ? "var(--tone-good)"
                  : tone === "warn"
                  ? "var(--tone-warn)"
                  : "var(--tone-bad)";
              return (
                <div
                  key={gate}
                  title={GATE_TOOLTIPS[gate] || gate}
                  style={{
                    fontSize: "0.72rem",
                    padding: "4px 8px",
                    background: "var(--card2, #1a1c20)",
                    border: "1px solid var(--border-soft)",
                    borderRadius: 4,
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                  }}
                >
                  <span style={{ color: "var(--muted)" }}>
                    {GATE_LABELS[gate] || gate}
                  </span>
                  <span style={{ color, fontFamily: "var(--mono, ui-monospace)", fontWeight: 600 }}>
                    {passed}/{total}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Filter chips */}
      <div style={{ display: "flex", gap: 8, alignItems: "center", fontSize: "0.78rem" }}>
        <span style={{ color: "var(--muted)" }}>Filter:</span>
        <button
          type="button"
          onClick={() => setShowOnlyFullData((v) => !v)}
          style={{
            padding: "3px 9px",
            borderRadius: 999,
            border: showOnlyFullData ? "1px solid var(--accent)" : "1px solid var(--border-soft)",
            background: showOnlyFullData ? "color-mix(in srgb, var(--accent) 12%, transparent)" : "transparent",
            color: showOnlyFullData ? "var(--accent)" : "var(--text)",
            cursor: "pointer",
            fontSize: "0.74rem",
            fontFamily: "inherit",
          }}
        >
          full data only
        </button>
        <button
          type="button"
          onClick={() => setShowOnlyFallback((v) => !v)}
          style={{
            padding: "3px 9px",
            borderRadius: 999,
            border: showOnlyFallback ? "1px solid var(--tone-warn)" : "1px solid var(--border-soft)",
            background: showOnlyFallback ? "color-mix(in srgb, var(--tone-warn) 12%, transparent)" : "transparent",
            color: showOnlyFallback ? "var(--tone-warn)" : "var(--text)",
            cursor: "pointer",
            fontSize: "0.74rem",
            fontFamily: "inherit",
          }}
        >
          canonical fallback only
        </button>
        <span style={{ marginLeft: "auto", color: "var(--muted)", fontSize: "0.74rem" }}>
          showing {filtered.length} / {cohort.length}
        </span>
      </div>

      {/* Table */}
      <div
        style={{
          maxHeight: 480,
          overflowY: "auto",
          border: "1px solid var(--border-soft)",
          borderRadius: 6,
          fontSize: "0.78rem",
          fontFamily: "var(--mono, ui-monospace, SFMono-Regular, monospace)",
        }}
      >
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead style={{ position: "sticky", top: 0, background: "var(--card, #16181c)", zIndex: 1 }}>
            <tr style={{ borderBottom: "1px solid var(--border-soft)" }}>
              <Th>Sym</Th>
              <Th>View</Th>
              <Th align="right">Conv</Th>
              <Th title="Narrative source: llm_post_reconcile (rich) vs canonical_template (mechanical fallback)">Thesis</Th>
              <Th title="Phase GG3 pipeline-compliant: 10 gates (forward_pe + peer_multiples + modeling_frame + key_opportunities>=2 + stress_summary + narrative_sensitivity>=4 + caveats>=2 + bull/bear evidence + primary_risk + composer-non-fallback)">Comp</Th>
              <Th align="right" title="narrative_sensitivity drivers (Phase L1 — business-specific tornado on Valuation tab)">NS</Th>
              {PREREQ_COLS.map((c) => (
                <Th key={c.key} title={c.tooltip} align="center">{c.label}</Th>
              ))}
              <Th align="right">Run</Th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((r) => {
              const fb = r.narrative_source === "canonical_template";
              return (
                <tr
                  key={r.symbol}
                  style={{
                    borderBottom: "1px solid var(--border-soft)",
                    background: fb
                      ? "color-mix(in srgb, var(--tone-warn) 6%, transparent)"
                      : "transparent",
                  }}
                >
                  <Td>
                    <a
                      href={`/?symbol=${r.symbol}`}
                      style={{ color: "var(--accent)", textDecoration: "none" }}
                    >
                      {r.symbol}
                    </a>
                  </Td>
                  <Td>
                    <ViewBadge view={r.view} />
                  </Td>
                  <Td align="right">{r.conviction ?? "—"}</Td>
                  <Td>
                    <NarrativeSourceBadge source={r.narrative_source} reason={r.narrative_fallback_reason} />
                  </Td>
                  <Td>
                    {(() => {
                      const cb = r.compliance_breakdown || {};
                      const entries = Object.entries(cb);
                      const total = entries.length || 10;
                      const passed = entries.filter(([, v]) => v).length;
                      const failed = entries.filter(([, v]) => !v).map(([k]) => GATE_LABELS[k] || k);
                      const tone =
                        passed === total
                          ? "var(--tone-good)"
                          : passed >= total - 1
                          ? "var(--tone-warn)"
                          : passed >= total - 3
                          ? "var(--tone-warn)"
                          : "var(--tone-bad)";
                      const tooltip =
                        passed === total
                          ? `All ${total} compliance gates pass`
                          : `${passed}/${total} gates pass · failing:\n  • ${failed.join("\n  • ")}`;
                      return (
                        <span style={{ color: tone, cursor: "help", fontVariantNumeric: "tabular-nums" }} title={tooltip}>
                          {passed}/{total}
                        </span>
                      );
                    })()}
                  </Td>
                  <Td align="right" style={{ color: r.narrative_sensitivity_count > 0 ? "var(--text)" : "var(--muted)" }}>
                    {r.narrative_sensitivity_count}
                  </Td>
                  {PREREQ_COLS.map((c) => (
                    <Td key={c.key} align="center">
                      {r.prereqs?.[c.key] ? (
                        <span style={{ color: "var(--tone-good)" }}>✓</span>
                      ) : (
                        <span style={{ color: "var(--tone-bad)" }}>✗</span>
                      )}
                    </Td>
                  ))}
                  <Td align="right" style={{ color: "var(--muted)", fontSize: "0.72rem" }}>
                    {ago(r.run_ts)}
                  </Td>
                </tr>
              );
            })}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={6 + PREREQ_COLS.length + 1} style={{ padding: 12, color: "var(--muted)", textAlign: "center" }}>
                  No symbols match the current filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
        scr=screen · β=symbol_beta · rsk=risk_factors · opp=opportunities · trx=transcripts · seg=segments · asm=assumptions · px=≥250 daily prices.
        Hover any column header for the underlying table.
      </div>
    </div>
  );
}

function Th({ children, align, title }: { children: React.ReactNode; align?: "left" | "right" | "center"; title?: string }) {
  return (
    <th
      title={title}
      style={{
        textAlign: align ?? "left",
        padding: "6px 8px",
        fontWeight: 600,
        fontSize: "0.72rem",
        color: "var(--muted)",
        borderBottom: "1px solid var(--border-soft)",
        whiteSpace: "nowrap",
      }}
    >
      {children}
    </th>
  );
}

function Td({ children, align, style }: { children: React.ReactNode; align?: "left" | "right" | "center"; style?: React.CSSProperties }) {
  return (
    <td
      style={{
        textAlign: align ?? "left",
        padding: "5px 8px",
        whiteSpace: "nowrap",
        ...(style || {}),
      }}
    >
      {children}
    </td>
  );
}

function ViewBadge({ view }: { view: string | null | undefined }) {
  const v = (view || "").toUpperCase();
  const tone =
    v === "POSITIVE" ? "var(--tone-good)" :
    v === "NEGATIVE" ? "var(--tone-bad)" :
    v === "NEUTRAL" ? "var(--muted)" : "var(--muted)";
  return (
    <span style={{ color: tone, fontWeight: 600, fontSize: "0.72rem" }}>
      {v || "—"}
    </span>
  );
}

function NarrativeSourceBadge({ source, reason }: { source: string | null | undefined; reason?: string | null }) {
  if (!source) return <span style={{ color: "var(--muted)", fontSize: "0.7rem" }}>—</span>;
  const isRich = source === "llm_post_reconcile";
  const isCanonical = source === "canonical_template";
  const label = isRich ? "rich" : isCanonical ? "canonical" : source;
  const tone = isRich ? "var(--tone-good)" : isCanonical ? "var(--tone-warn)" : "var(--muted)";
  return (
    <span title={reason ? `Fallback reason: ${reason}` : source} style={{ color: tone, fontSize: "0.72rem" }}>
      {label}
    </span>
  );
}

function PitBacktestBlock({ data }: { data: any }) {
  const [horizon, setHorizon] = useState<"90" | "180" | "365">("90");

  if (!data || data.skipped) {
    return (
      <EmptyState
        label={
          data?.reason === "no_anchor_runs_yet"
            ? "No PIT anchor runs yet — kick off via scripts/pit_backtest_batch.py."
            : "PIT backtest data unavailable."
        }
      />
    );
  }

  const anchors: string[] = data.anchors ?? [];
  const methods = data.methods ?? {};
  const lastRunTs = data.last_run_ts;

  return (
    <div>
      {/* Headline row */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          marginBottom: 8,
          flexWrap: "wrap",
        }}
      >
        <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>
          <strong style={{ color: "var(--text)" }}>
            {data.n_observations ?? 0}
          </strong>{" "}
          observations ·{" "}
          <strong style={{ color: "var(--text)" }}>{anchors.length}</strong>{" "}
          anchors · last run {ago(lastRunTs)}
        </div>
        {/* Horizon toggle */}
        <div style={{ display: "flex", gap: 4 }}>
          {(["90", "180", "365"] as const).map((h) => (
            <button
              key={h}
              type="button"
              onClick={() => setHorizon(h)}
              style={{
                padding: "4px 10px",
                fontSize: "0.74rem",
                fontWeight: 600,
                background: horizon === h
                  ? "color-mix(in srgb, var(--accent) 25%, transparent)"
                  : "transparent",
                color: horizon === h ? "var(--text)" : "var(--muted)",
                border: "1px solid var(--border-soft)",
                borderRadius: 999,
                cursor: "pointer",
              }}
            >
              {h}d
            </button>
          ))}
        </div>
      </div>

      {/* Anchor grid labels */}
      <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 10 }}>
        Anchor grid:{" "}
        {anchors.length > 0
          ? anchors.map((a) => _fmtAnchor(a)).join(" · ")
          : "—"}
      </div>

      {/* Method table */}
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem" }}>
        <thead>
          <tr style={{ color: "var(--muted)", fontSize: "0.7rem", textAlign: "left" }}>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Method</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>n</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Hit rate</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Bias</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>MAE</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Anchor trend</th>
          </tr>
        </thead>
        <tbody>
          {_PIT_METHOD_ORDER.map((m) => {
            const label = _PIT_METHOD_LABELS[m] || m;
            const block = methods[m];

            if (!block || block.skipped) {
              return (
                <tr key={m} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td style={{ padding: "8px", fontWeight: 600 }}>{label}</td>
                  <td colSpan={4} style={{ padding: "8px", color: "var(--muted)" }}>—</td>
                  <td style={{ padding: "8px", color: "var(--muted)", fontSize: "0.76rem" }}>
                    ({block?.reason ?? "awaiting history"})
                  </td>
                </tr>
              );
            }

            const hz = block.per_horizon?.[horizon] ?? {};
            const hitRate = hz.hit_rate;
            const bias = hz.bias;
            const mae = hz.mae;
            const n = hz.n ?? 0;

            const biasColor =
              bias == null
                ? "var(--muted)"
                : Math.abs(bias) > 0.15
                ? "var(--tone-bad)"
                : Math.abs(bias) > 0.08
                ? "var(--tone-warn)"
                : "var(--tone-good)";

            // Sparkline from per_anchor hit_rate_90d (always 90d — it's the trend)
            const perAnchor: Array<{ anchor: string; hit_rate_90d: number; n: number }> =
              block.per_anchor ?? [];

            return (
              <tr key={m} style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ padding: "8px", fontWeight: 600 }}>{label}</td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{n}</td>
                <td style={{ padding: "8px" }}>
                  {n < 3 ? (
                    <span style={{ color: "var(--muted)" }}>n&lt;3</span>
                  ) : hitRate != null ? (
                    fmtPct(hitRate, 1)
                  ) : (
                    "—"
                  )}
                </td>
                <td style={{ padding: "8px", color: biasColor }}>
                  {bias != null
                    ? `${bias > 0 ? "+" : ""}${(bias * 100).toFixed(1)}%`
                    : "—"}
                </td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>
                  {mae != null ? fmtPct(mae, 1) : "—"}
                </td>
                <td style={{ padding: "8px" }}>
                  <Sparkline
                    values={anchors.map((a) => {
                      const hit = perAnchor.find((p) => p.anchor === a);
                      return hit ? hit.hit_rate_90d : null;
                    })}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {/* Footer notes */}
      <div style={{ marginTop: 10, fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.5 }}>
        Bias &gt;0 = method over-predicts vs realized. Green &lt;8% · amber &lt;15% · red &gt;15%.
        {" "}PIT replay runs Mon 05:00 UTC; Phase 7.5+ live-matured data joins at 90d.
      </div>
    </div>
  );
}

/** Sparkline: mini bars showing hit-rate (0-1) per anchor. Null → faint dash. */
function Sparkline({ values }: { values: (number | null)[] }) {
  if (values.length === 0) return <span style={{ color: "var(--muted)" }}>—</span>;
  const barW = 7;
  const barGap = 2;
  const maxH = 18;
  const baselineH = 2; // minimum visible height for a present-but-zero value
  return (
    <svg
      width={values.length * (barW + barGap) - barGap}
      height={maxH + 2}
      style={{ display: "block" }}
      role="img"
      aria-label="per-anchor hit rate trend"
    >
      {values.map((v, i) => {
        const x = i * (barW + barGap);
        if (v == null) {
          // Missing anchor → faint center line
          return (
            <line
              key={i}
              x1={x}
              x2={x + barW}
              y1={maxH / 2 + 1}
              y2={maxH / 2 + 1}
              stroke="var(--border-soft)"
              strokeWidth={1.5}
            />
          );
        }
        const height = Math.max(baselineH, Math.round(v * maxH));
        const color = v >= 0.60 ? "#22c55e" : v >= 0.50 ? "#eab308" : "#ef4444";
        return (
          <rect
            key={i}
            x={x}
            y={maxH - height + 1}
            width={barW}
            height={height}
            fill={color}
            rx={1}
          />
        );
      })}
    </svg>
  );
}

function LlmJudgeRow({ data }: { data: any }) {
  if (!data || data.skipped) {
    return <EmptyState label="LLM judge scores accumulate as the nightly cron samples Phase 7.5+ verdicts." />;
  }
  const avg7 = data?.averages_7d ?? {};
  const avg30 = data?.averages_30d ?? {};
  const dims = [
    { key: "catalyst_specificity", lbl: "Catalyst specificity" },
    { key: "variant_perception_depth", lbl: "Variant perception" },
    { key: "thesis_catalyst_chain", lbl: "Thesis catalyst chain" },
    { key: "archetype_fit", lbl: "Archetype fit" },
  ];
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
        gap: 10,
      }}
    >
      {dims.map(({ key, lbl }) => {
        const v7 = avg7?.[key];
        const v30 = avg30?.[key];
        const delta = typeof v7 === "number" && typeof v30 === "number" ? v7 - v30 : null;
        const tone: Tone = typeof v7 === "number" ? (v7 >= 2.5 ? "ok" : v7 >= 2.0 ? "warn" : "bad") : "neutral";
        return (
          <div
            key={key}
            style={{
              borderRadius: 10,
              padding: "10px 12px",
              border: "1px solid var(--border-soft)",
            }}
          >
            <div style={{ fontSize: "0.74rem", color: "var(--muted)", fontWeight: 600 }}>{lbl}</div>
            <div
              style={{
                fontSize: "1.4rem",
                fontWeight: 800,
                color:
                  tone === "ok" ? "var(--tone-good)" :
                  tone === "warn" ? "var(--tone-warn)" :
                  tone === "bad" ? "var(--tone-bad)" : "var(--muted)",
                marginTop: 2,
              }}
            >
              {typeof v7 === "number" ? v7.toFixed(2) : "—"}
            </div>
            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>
              7d avg{" "}
              {delta != null && (
                <span
                  style={{
                    color:
                      delta > 0 ? "var(--tone-good)" : delta < 0 ? "var(--tone-bad)" : "var(--muted)",
                    marginLeft: 4,
                  }}
                >
                  ({delta > 0 ? "+" : ""}
                  {delta.toFixed(2)} vs 30d)
                </span>
              )}
            </div>
          </div>
        );
      })}
      {data?.top_movers?.length > 0 && (
        <div
          style={{
            gridColumn: "1 / -1",
            fontSize: "0.76rem",
            color: "var(--muted)",
            marginTop: 4,
          }}
        >
          <strong style={{ color: "var(--text)" }}>Top movers:</strong>{" "}
          {data.top_movers.slice(0, 3).map((m: any, i: number) => (
            <span key={i} style={{ marginRight: 12 }}>
              {m.symbol} {m.dimension.replace(/_/g, " ")}{" "}
              <span style={{ color: m.delta > 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                {m.delta > 0 ? "+" : ""}{m.delta}
              </span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── Phase Q8d — Forward-PE accuracy backtest panel ────────────────────────
function ForwardPeBacktestBlock({ data }: { data: any }) {
  if (!data) {
    return <EmptyState label="Loading Forward-PE accuracy backtest…" />;
  }
  if (data.skipped || !data.n_scored) {
    return (
      <EmptyState
        label={
          data.reason === "no_rows_in_window"
            ? "No scored rows in the last 30 days. Backfill via scripts/backfill_forward_pe_scores.py or wait for the daily cron at 04:30 UTC."
            : `Forward-PE backtest empty (${data.reason ?? "table missing"}).`
        }
      />
    );
  }
  const meanErr = typeof data.mean_abs_error === "number" ? data.mean_abs_error : null;
  const meanJudge = typeof data.mean_judge_score === "number" ? data.mean_judge_score : null;
  const missRate = typeof data.miss_rate === "number" ? data.miss_rate : null;
  const tiles: { label: string; value: string; tone: Tone; sub?: string }[] = [
    {
      label: "Mean abs error",
      value: meanErr != null ? `${(meanErr * 100).toFixed(1)}%` : "—",
      tone: meanErr == null ? "neutral" : meanErr < 0.15 ? "ok" : meanErr < 0.30 ? "warn" : "bad",
      sub: `${data.n_scored} scored rows`,
    },
    {
      label: "Mean judge score",
      value: meanJudge != null ? meanJudge.toFixed(2) : "—",
      tone: meanJudge == null ? "neutral" : meanJudge >= 3.5 ? "ok" : meanJudge >= 2.5 ? "warn" : "bad",
      sub: `${data.n_judged ?? 0} judged · 1-5 scale`,
    },
    {
      label: "Miss rate",
      value: missRate != null ? `${(missRate * 100).toFixed(0)}%` : "—",
      tone: missRate == null ? "neutral" : missRate < 0.20 ? "ok" : missRate < 0.40 ? "warn" : "bad",
      sub: "rows with |err| > 30%",
    },
  ];
  const buckets = data.error_buckets ?? {};
  const totalBuckets = Object.values(buckets).reduce(
    (s: number, n: any) => s + (Number(n) || 0), 0,
  );
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
          gap: 10,
        }}
      >
        {tiles.map((t) => (
          <div
            key={t.label}
            style={{
              borderRadius: 10,
              padding: "10px 12px",
              border: "1px solid var(--border-soft)",
            }}
          >
            <div style={{ fontSize: "0.74rem", color: "var(--muted)", fontWeight: 600 }}>{t.label}</div>
            <div
              style={{
                fontSize: "1.4rem",
                fontWeight: 800,
                color:
                  t.tone === "ok" ? "var(--tone-good)" :
                  t.tone === "warn" ? "var(--tone-warn)" :
                  t.tone === "bad" ? "var(--tone-bad)" : "var(--muted)",
                marginTop: 2,
              }}
            >
              {t.value}
            </div>
            {t.sub && (
              <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>
                {t.sub}
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Error distribution histogram */}
      {totalBuckets > 0 && (
        <div>
          <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 6 }}>
            Error distribution
          </div>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 4, height: 60 }}>
            {(["<10%", "10-20%", "20-30%", "30-50%", ">50%"] as const).map((bk) => {
              const count = Number(buckets[bk] || 0);
              const pct = totalBuckets > 0 ? count / totalBuckets : 0;
              const tone =
                bk === "<10%" ? "var(--tone-good)" :
                bk === "10-20%" ? "var(--tone-good)" :
                bk === "20-30%" ? "var(--tone-warn)" :
                "var(--tone-bad)";
              return (
                <div key={bk} style={{ flex: 1, textAlign: "center" }}>
                  <div
                    title={`${count} rows (${(pct * 100).toFixed(0)}%)`}
                    style={{
                      height: Math.max(4, pct * 56),
                      background: tone,
                      borderRadius: 2,
                      marginBottom: 4,
                    }}
                  />
                  <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{bk}</div>
                  <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{count}</div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Worst offenders table */}
      {data.worst_offenders?.length > 0 && (
        <div>
          <div style={{ fontSize: "0.78rem", color: "var(--text)", fontWeight: 700, marginBottom: 6 }}>
            Worst offenders (top {Math.min(10, data.worst_offenders.length)})
          </div>
          <div
            style={{
              border: "1px solid var(--border-soft)",
              borderRadius: 8,
              overflow: "hidden",
              fontSize: "0.76rem",
            }}
          >
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "70px 60px 60px 60px 70px 50px 1fr",
                gap: 8,
                padding: "6px 10px",
                background: "var(--bg-soft)",
                color: "var(--muted)",
                fontWeight: 600,
                fontSize: "0.7rem",
                textTransform: "uppercase",
                letterSpacing: "0.04em",
              }}
            >
              <div>Symbol</div>
              <div>Scen</div>
              <div>Agent</div>
              <div>Realized</div>
              <div>Err</div>
              <div>Judge</div>
              <div>Rationale</div>
            </div>
            {data.worst_offenders.map((r: any, i: number) => (
              <div
                key={`${r.symbol}-${r.scenario}-${i}`}
                style={{
                  display: "grid",
                  gridTemplateColumns: "70px 60px 60px 60px 70px 50px 1fr",
                  gap: 8,
                  padding: "6px 10px",
                  borderTop: "1px solid var(--border-soft)",
                  alignItems: "center",
                }}
              >
                <div style={{ fontWeight: 700 }}>
                  <a
                    href={`/#symbol/${r.symbol}`}
                    style={{ color: "var(--accent)", textDecoration: "none" }}
                  >
                    {r.symbol}
                  </a>
                </div>
                <div style={{ color: "var(--muted)" }}>{r.scenario}</div>
                <div>{r.agent_multiple?.toFixed(1)}×</div>
                <div>{r.realized_multiple?.toFixed(1)}×</div>
                <div
                  style={{
                    color:
                      r.relative_error >= 0.5 ? "var(--tone-bad)" :
                      r.relative_error >= 0.3 ? "var(--tone-warn)" :
                      "var(--muted)",
                    fontWeight: 700,
                  }}
                >
                  {(r.relative_error * 100).toFixed(0)}%
                </div>
                <div style={{ fontWeight: 700 }}>
                  {r.judge_score != null ? r.judge_score : "—"}
                </div>
                <div
                  style={{
                    color: "var(--muted)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                  title={r.judge_rationale ?? ""}
                >
                  {r.judge_rationale ?? "(no judge rationale)"}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* By-window coverage hint */}
      {data.by_window && Object.keys(data.by_window).length > 0 && (
        <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
          Coverage: {Object.entries(data.by_window).map(
            ([w, n]) => `${w}d: ${n}`,
          ).join(" · ")}
        </div>
      )}
    </div>
  );
}

function CoverageTile({
  label,
  pct,
  valueOverride,
  tone: toneOverride,
}: {
  label: string;
  pct: number | null;
  /** Phase 7.34 — when set, displays this string in the tile's value slot
   *  instead of the percentage. Used by PipelineCohortPanel to surface
   *  raw counts ("13/27", "3") without invented percentages. */
  valueOverride?: string;
  tone?: Tone;
}) {
  // pct may come through as 0-1 or 0-100; normalize to 0-100
  let normalized: number | null = null;
  if (typeof pct === "number") normalized = pct <= 1 ? pct * 100 : pct;
  const tone = toneOverride ?? pctTone(normalized);
  return (
    <div
      style={{
        borderRadius: 10,
        padding: "10px 12px",
        border: "1px solid var(--border-soft)",
      }}
    >
      <div style={{ fontSize: "0.74rem", color: "var(--muted)", fontWeight: 600 }}>{label}</div>
      <div
        style={{
          fontSize: "1.4rem",
          fontWeight: 800,
          color:
            tone === "ok" ? "var(--tone-good)" :
            tone === "warn" ? "var(--tone-warn)" :
            tone === "bad" ? "var(--tone-bad)" : "var(--muted)",
          marginTop: 2,
        }}
      >
        {valueOverride ?? (normalized != null ? `${normalized.toFixed(0)}%` : "—")}
      </div>
    </div>
  );
}

function GapsList({ gaps }: { gaps: any[] }) {
  if (!gaps || gaps.length === 0) {
    return <EmptyState label="No held symbols missing signals. ✓" />;
  }
  const top = gaps.slice(0, 5);
  return (
    <div>
      <div style={{ fontSize: "0.82rem", fontWeight: 700, marginBottom: 6 }}>
        Top gaps <span style={{ color: "var(--muted)", fontWeight: 400 }}>({gaps.length} held symbols missing ≥1 signal)</span>
      </div>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem" }}>
        <thead>
          <tr style={{ color: "var(--muted)", fontSize: "0.7rem", textAlign: "left" }}>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Symbol</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Holders</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Missing</th>
          </tr>
        </thead>
        <tbody>
          {top.map((g, i) => {
            // Phase 7.14.1: gap payload uses `has_*` prefix.
            const missing = [
              (g?.has_verdict === false || g?.verdict === false) ? "verdict" : null,
              (g?.has_consensus === false || g?.consensus === false) ? "consensus" : null,
              (g?.has_sentiment === false || g?.sentiment === false) ? "sentiment" : null,
              (g?.has_forensic === false || g?.forensic === false) ? "forensic" : null,
              (g?.has_deep_research === false || g?.deep_research === false || g?.research === false) ? "deep research" : null,
            ].filter(Boolean);
            return (
              <tr key={`${g?.symbol}-${i}`} style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ padding: "8px", fontWeight: 600 }}>
                  <a href={`/symbol/${g?.symbol}`} style={{ color: "var(--accent)" }}>
                    {g?.symbol}
                  </a>
                </td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{g?.holders ?? g?.holder_count ?? "—"}</td>
                <td style={{ padding: "8px", color: "var(--tone-warn)" }}>
                  {missing.length > 0 ? missing.join(", ") : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function CostBlock({ data }: { data: any }) {
  if (!data || (data?.by_model && Object.keys(data.by_model).length === 0)) {
    return <EmptyState label="No LLM usage recorded yet (Phase 7.8b telemetry accumulates nightly)." />;
  }
  const models = data?.by_model ?? {};
  const totalCost = Object.values(models).reduce((s: number, m: any) => s + (m?.total_cost_usd ?? 0), 0);
  const groupedRows = Array.isArray(data?.rows) ? data.rows : null;
  const rows = Object.entries(models).sort(
    ([, a]: any, [, b]: any) => (b?.total_cost_usd ?? 0) - (a?.total_cost_usd ?? 0),
  );
  return (
    <div>
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginBottom: 12 }}>
        <div style={{ fontSize: "1.6rem", fontWeight: 800, letterSpacing: "-0.02em" }}>
          {fmtUSD(totalCost, 2)}
        </div>
        <div style={{ color: "var(--muted)", fontSize: "0.82rem" }}>
          last {data?.days ?? 7}d · {data?.n_total ?? 0} runs
        </div>
      </div>
      {groupedRows ? (
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem" }}>
          <thead>
            <tr style={{ color: "var(--muted)", fontSize: "0.7rem", textAlign: "left" }}>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Provider</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Use case</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Tier</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Model</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Symbols</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Total $</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Mean $</th>
              <th style={{ padding: "6px 8px", fontWeight: 600 }}>Cache hit</th>
            </tr>
          </thead>
          <tbody>
            {groupedRows.map((m: any) => (
              <tr key={`${m.provider}:${m.use_case}:${m.model}:${m.tier ?? ""}`} style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ padding: "8px", fontWeight: 600 }}>{m.provider || "unknown"}</td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{m.use_case || "unknown"}</td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{m.tier || "—"}</td>
                <td style={{ padding: "8px", fontFamily: "var(--mono, ui-monospace, monospace)" }}>{m.model}</td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{m?.n_symbols ?? 0}</td>
                <td style={{ padding: "8px" }}>{fmtUSD(m?.total_cost_usd, 2)}</td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{fmtUSD(m?.mean_cost_usd, 3)}</td>
                <td style={{ padding: "8px", color: "var(--muted)" }}>{fmtPct(m?.mean_cache_hit_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem" }}>
        <thead>
          <tr style={{ color: "var(--muted)", fontSize: "0.7rem", textAlign: "left" }}>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Model</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Symbols</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Total $</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Mean $</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>p95 $</th>
            <th style={{ padding: "6px 8px", fontWeight: 600 }}>Cache hit</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([mdl, m]: any) => (
            <tr key={mdl} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ padding: "8px", fontWeight: 600 }}>{mdl}</td>
              <td style={{ padding: "8px", color: "var(--muted)" }}>{m?.n_symbols ?? 0}</td>
              <td style={{ padding: "8px" }}>{fmtUSD(m?.total_cost_usd, 2)}</td>
              <td style={{ padding: "8px", color: "var(--muted)" }}>{fmtUSD(m?.mean_cost_usd, 3)}</td>
              <td style={{ padding: "8px", color: "var(--muted)" }}>{fmtUSD(m?.p95_cost_usd, 2)}</td>
              <td style={{ padding: "8px", color: "var(--muted)" }}>{fmtPct(m?.mean_cache_hit_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      )}
    </div>
  );
}

// Phase 7.14.1: prod job_name uses dotted namespacing (e.g. `analyst.batched`,
// `docloader.scheduled`, `phase1.sources.refresh`). Each entry's `matches`
// values are substring patterns checked against the real job_name — prefix-
// and separator-agnostic.
const CRITICAL_JOBS: Array<{
  label: string;
  matches: string[];
  trigger?: () => Promise<any>;
  note?: string;
}> = [
  { label: "Stock screener", matches: ["screener"], trigger: () => opsRunScreener() },
  { label: "Analyst research", matches: ["analyst.batched", "analyst.pipeline", "analyst_pipeline"], note: "LLM synthesis", trigger: () => opsRunAnalystPipeline({ topN: 500, ideasLimit: 10 }) },
  { label: "Consensus / ratings", matches: ["phase1.sources", "phase1_sources", "consensus"], trigger: () => opsRunPhase1Sources() },
  { label: "Market data", matches: ["orchestrated_refresh", "market_data", "marketdata", "price_history", "price.history"], trigger: () => opsRunMarketDataSync() },
  { label: "SEC filings", matches: ["docloader", "doc_loader"], trigger: () => opsRunDocLoader() },
];

function PipelinesList({
  runs,
  running,
  trigger,
}: {
  runs: any[];
  running: Record<string, boolean>;
  trigger: (name: string, fn: () => Promise<any>) => void;
}) {
  // Build latest-run-per-job-name list (runs is DESC by created_at).
  // Phase 7.14.1: switch from exact-key lookup to substring match so
  // dotted job names (e.g. `analyst.batched`) resolve correctly.
  const runsList = Array.isArray(runs) ? runs : [];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {CRITICAL_JOBS.map(({ label, matches, trigger: t, note }) => {
        // Phase 7.17d: show LATEST row by default — but if it's `queued` or
        // `running`, prefer the most recent TERMINAL row (success/error/skipped)
        // for the tile color so a 15-min cron like orchestrated_refresh doesn't
        // make the tile flicker yellow every cycle. The "in flight" badge
        // stays visible via the separate `live` indicator below.
        const matchingRuns = runsList.filter((r: any) => {
          const name = String(r?.job_name ?? r?.name ?? "").toLowerCase();
          return matches.some((m) => name.includes(m.toLowerCase()));
        });
        const latest = matchingRuns[0];
        const latestTerminal = matchingRuns.find((r: any) => {
          const s = String(r?.status ?? "").toLowerCase();
          return s === "success" || s === "succeeded" || s === "ok" || s === "error" || s === "failed" || s === "skipped";
        });
        const live = latest && (latest.status === "running" || latest.status === "queued");
        const match = live && latestTerminal ? latestTerminal : latest;
        const status = match?.status ?? "unknown";
        const tone: Tone =
          status === "succeeded" || status === "success" || status === "ok"
            ? "ok"
            : status === "failed" || status === "error"
            ? "bad"
            : status === "running"
            ? "warn"
            // Phase 7.17c: `skipped` = cron fired but was toggle-disabled. Amber,
            // not green (pipeline isn't actually producing data) and not red
            // (it's deliberate, not a failure).
            : status === "skipped"
            ? "warn"
            : "neutral";
        const last = match?.run_ts ?? match?.ended_at ?? match?.created_at;
        return (
          <div
            key={label}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "10px 12px",
              borderRadius: 8,
              border: "1px solid var(--border-soft)",
            }}
          >
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>
                {label}
                {note && <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: "0.74rem", marginLeft: 8 }}>({note})</span>}
              </div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>
                {status !== "unknown" ? status : "no runs recorded"} · {ago(last)}
                {live && (
                  <span style={{ marginLeft: 8, color: "var(--tone-warn)", fontWeight: 500 }}>
                    · cycle {latest?.status === "queued" ? "queued" : "in progress"}
                  </span>
                )}
              </div>
            </div>
            <Pill label={status} tone={tone} />
            {t && (
              <button
                type="button"
                disabled={running[label]}
                onClick={() => trigger(label, t)}
                style={{
                  padding: "6px 12px",
                  fontSize: "0.78rem",
                  fontWeight: 600,
                  color: "var(--text)",
                  background: "transparent",
                  border: "1px solid var(--border-soft)",
                  borderRadius: 6,
                  cursor: running[label] ? "wait" : "pointer",
                }}
              >
                {running[label] ? "Running…" : "Run"}
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
