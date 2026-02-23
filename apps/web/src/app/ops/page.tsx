"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  opsListRuns,
  opsSummaryService,
  opsHealth,
  opsRunDiscovery,
  opsRunDocLoader,
  opsRunScreener,
  opsRunAnalystPipeline,
  opsBackfillEmbeddings,
  opsGetConfig,
  opsUpdateConfig,
  opsRetryRun,
  opsGetDocLoaderConfig,
  opsUpdateDocLoaderConfig,
  opsScreenerLatestMeta,
  opsCreateAnalystAgentSession,
  opsGetAnalystAgentSession,
  opsPostAnalystAgentMessage,
  opsGenerateAnalystAgentArtifact,
  opsListAnalystAgentArtifacts,
  opsRunAnalystAgent,
} from "@/lib/client";

type Tone = "ok" | "warn" | "bad" | "neutral";
const OPS_TEXT = "var(--text)";
const OPS_MUTED = "var(--muted)";
const OPS_SUBTLE = "color-mix(in srgb, var(--muted) 90%, #b9c8db)";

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

function fmtTs(ts?: string | null) {
  if (!ts) return "-";
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return String(ts);
  }
}

function friendlyCheckName(raw?: string | null) {
  const key = String(raw || "").trim();
  if (!key) return "-";
  const map: Record<string, string> = {
    phase1_source_freshness: "Phase-1 source freshness",
    tenant_columns_present: "Tenant isolation columns",
    recommendation_gate_integrity: "Recommendation gate integrity",
    eval_gate_thresholds: "Evaluation gate thresholds",
  };
  if (map[key]) return map[key];
  return key.replaceAll("_", " ");
}

function friendlySourceStatus(raw?: string | null) {
  const key = String(raw || "").trim().toLowerCase();
  if (!key) return "Unknown";
  if (key === "ok_internal") return "Healthy (internal data available)";
  if (key === "error") return "Error (refresh failed)";
  if (key === "no_internal_data") return "No internal data yet";
  return key.replaceAll("_", " ");
}

function formatSourceList(items: any, maxItems = 6) {
  const arr = Array.isArray(items) ? items : [];
  if (!arr.length) return "-";
  const ids = arr
    .map((x) => {
      if (typeof x === "string") return x.trim();
      if (x && typeof x === "object") {
        return String(x.source_id || x.id || x.source || "").trim();
      }
      return "";
    })
    .filter((x) => x.length > 0);
  const uniq = Array.from(new Set(ids));
  if (!uniq.length) return "-";
  const head = uniq.slice(0, maxItems);
  const more = uniq.length - head.length;
  return more > 0 ? `${head.join(", ")} (+${more} more)` : head.join(", ");
}

function Pill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return <span className={`opsPill opsPill-${tone}`}>{label}</span>;
}

function LabeledInput(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  width?: number | string;
}) {
  return (
    <label className="opsField">
      <span className="opsFieldLabel">{props.label}</span>
      <input
        className="opsInput"
        value={props.value}
        onChange={(e) => props.onChange(e.target.value)}
        placeholder={props.placeholder}
        style={{
          width: props.width,
        }}
      />
    </label>
  );
}

function StageCard(props: {
  title: string;
  subtitle: string;
  statusLabel: string;
  tone: Tone;
  lastRun?: string | null;
  actions?: ReactNode;
  details?: ReactNode;
}) {
  return (
    <div className="opsStageCard">
      <div className="opsStageTop">
        <div>
          <div className="opsStageTitle">{props.title}</div>
          <div className="opsStageSubtitle">{props.subtitle}</div>
        </div>
        <Pill label={props.statusLabel} tone={props.tone} />
      </div>
      <div className="opsStageMeta">
        Last run: <span className="mono">{fmtTs(props.lastRun)}</span>
      </div>
      {props.details ? <div className="opsStageDetails">{props.details}</div> : null}
      {props.actions ? <div className="opsStageActions">{props.actions}</div> : null}
    </div>
  );
}

function buildFallbackFactoryMetrics(summary: any) {
  const screener = summary?.screener_meta || {};
  const doc = summary?.docloader_meta || {};
  const quality = summary?.quality_checks || {};
  const pipeline = summary?.pipeline || {};
  const latestQualityEval = quality?.latest_quality_eval || {};
  const prod = quality?.latest_production_validation || {};
  const prodSummary = prod?.summary_json || {};
  const prodPassed = typeof prodSummary?.passed === "boolean" ? prodSummary.passed : String(pipeline?.production_validation || "") === "complete";
  const screened = Number(screener?.rows_written);
  const docsSymbols = Number(doc?.coverage_docs?.symbols_with_docs);
  const factsSymbols = Number(doc?.coverage_facts?.symbols_with_facts);
  return {
    health: {
      status: prodPassed ? "healthy" : "warning",
      production_validation_passed: prodPassed,
      validation_blockers: prodSummary?.blockers ?? null,
      validation_warnings: prodSummary?.warnings ?? null,
      recent_failed_runs: quality?.failed_runs_recent ?? null,
      phase1_source_freshness: {
        missing_sources: null,
        stale_sources: null,
        errored_sources: null,
      },
      sources_latest_count: null,
      source_freshness_score_avg: null,
      source_status_counts: {},
      sources_older_than_7d: null,
    },
    coverage: {
      screening: {
        screened_total: Number.isFinite(screened) ? screened : null,
        eligible_total: null,
        eligible_pct: null,
      },
      analysis: {
        research_total: null,
        ready_total: null,
        ready_pct: null,
        ranked_total: null,
        ranked_pct_of_research: null,
        not_ready_reasons_top: [],
      },
    },
    quality: {
      availability: {
        price_available_pct: null,
        target_range_available_pct: null,
        revenue_points_pct: null,
        profit_points_pct: null,
        fcf_points_pct: null,
        provider_error_rows_pct: null,
        stale_price_rows_48h_pct: null,
      },
      data_quality: {
        score_avg: quality?.analyst_data_quality?.score ?? null,
        score_p50: null,
      },
      fallback_doc_symbols: Number.isFinite(docsSymbols) ? docsSymbols : null,
      fallback_fact_symbols: Number.isFinite(factsSymbols) ? factsSymbols : null,
    },
    evals: {
      cards_total: latestQualityEval ? 1 : 0,
      cards_passed: latestQualityEval ? 1 : 0,
      overall_pass_pct: latestQualityEval ? 100 : null,
      recommendation_offline: null,
      recommendation_shadow: null,
      calibration_offline: null,
      calibration_shadow: null,
      detailed_runs: [],
      diagnostics: {
        confidence_model_mix_30d: [],
        confidence_model_mix_30d_rows_total: null,
        confidence_model_mix_latest_run: [],
        confidence_model_mix_latest_run_rows_total: null,
        latest_recommendation_run_id: null,
        dominant_model_30d: null,
        dominant_model_30d_pct: null,
        legacy_model_30d_pct: null,
        dominant_model_latest_run: null,
        dominant_model_latest_run_pct: null,
        segment_balance: {
          recommendation_shadow: null,
          calibration_shadow: null,
        },
      },
    },
    trends: {
      screening_eligible_pct: [],
      analysis_readiness_pct: [],
      eval_pass_rate: { recommendation: [], calibration: [] },
    },
  };
}

function Sparkline(props: {
  title: string;
  points: any[];
  valueKey: string;
  lineColor?: string;
  suffix?: string;
}) {
  const rawValues = (props.points || []).map((p) => Number((p || {})[props.valueKey])).filter((v) => Number.isFinite(v));
  const values = rawValues.length ? rawValues : [];
  const width = 220;
  const height = 56;
  const pad = 6;
  const min = values.length ? Math.min(...values) : 0;
  const max = values.length ? Math.max(...values) : 0;
  const span = max - min || 1;
  const pts = values
    .map((v, idx) => {
      const x = pad + ((width - pad * 2) * idx) / Math.max(1, values.length - 1);
      const y = height - pad - ((v - min) / span) * (height - pad * 2);
      return `${x},${y}`;
    })
    .join(" ");
  const latest = values.length ? values[values.length - 1] : null;
  const latestLabel = latest == null ? "-" : `${latest.toFixed(1)}${props.suffix || ""}`;

  return (
    <div className="opsSparkline">
      <div className="opsSparklineHead">
        <div className="opsSparklineTitle">{props.title}</div>
        <div className="opsSparklineValue">{latestLabel}</div>
      </div>
      <div className="opsSparklineChartWrap">
        <svg width={width} height={height} role="img" aria-label={props.title}>
          <rect x={0} y={0} width={width} height={height} fill="rgba(255,255,255,0.04)" rx={8} ry={8} />
          {pts ? (
            <polyline
              fill="none"
              stroke={props.lineColor || "#2563eb"}
              strokeWidth={2}
              points={pts}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ) : null}
        </svg>
      </div>
      <div className="opsSparklineMeta">
        {values.length ? `${values.length} points · min ${min.toFixed(1)} · max ${max.toFixed(1)}` : "No trend points yet"}
      </div>
    </div>
  );
}

export default function OpsPage() {
  const [summary, setSummary] = useState<any>(null);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [apiHealth, setApiHealth] = useState<"ok" | "down" | "unknown">("unknown");
  const [docIngestEnabled, setDocIngestEnabled] = useState<boolean>(true);
  const [region, setRegion] = useState<"us" | "india">("us");
  const [err, setErr] = useState<string | null>(null);
  const [opMsg, setOpMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);
  const [opsCfg, setOpsCfg] = useState<any>(null);
  const [screenerMode, setScreenerMode] = useState<string>("");
  const [docLimit, setDocLimit] = useState<string>("");
  const [docLoaderMode, setDocLoaderMode] = useState<"all" | "missing_only">("all");
  const [analystTopN, setAnalystTopN] = useState<string>("500");
  const [analystIdeasLimit, setAnalystIdeasLimit] = useState<string>("10");
  const [analystDocLimit, setAnalystDocLimit] = useState<string>("");
  const [backfillBatch, setBackfillBatch] = useState<string>("20");
  const [backfillTargetRunTs, setBackfillTargetRunTs] = useState<string>("");

  const [staleScreenerMins, setStaleScreenerMins] = useState<string>("90");
  const [staleDocloaderMins, setStaleDocloaderMins] = useState<string>("180");
  const [globalTimeoutMins, setGlobalTimeoutMins] = useState<string>("");
  const [docloaderTimeoutMins, setDocloaderTimeoutMins] = useState<string>("");
  const [analystTimeoutMins, setAnalystTimeoutMins] = useState<string>("");

  const [agentObjective, setAgentObjective] = useState<string>("");
  const [agentStrategyNote, setAgentStrategyNote] = useState<string>("");
  const [agentRiskProfile, setAgentRiskProfile] = useState<string>("moderate");
  const [agentSessionId, setAgentSessionId] = useState<string>("");
  const [agentMessage, setAgentMessage] = useState<string>("");
  const [agentArtifactId, setAgentArtifactId] = useState<string>("");
  const [agentUseLlm, setAgentUseLlm] = useState<boolean>(true);
  const [agentSession, setAgentSession] = useState<any>(null);
  const [agentArtifact, setAgentArtifact] = useState<any>(null);
  const [agentArtifacts, setAgentArtifacts] = useState<any[]>([]);
  const [focusedRunId, setFocusedRunId] = useState<string | null>(null);
  const refreshInFlight = useRef(false);
  const runQueueRef = useRef<HTMLDivElement | null>(null);

  function jumpToRun(runId?: string | null) {
    const id = String(runId || "").trim();
    if (!id) return;
    setFocusedRunId(id);
    const rowEl = document.getElementById(`ops-run-${id}`);
    if (rowEl) {
      rowEl.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (runQueueRef.current) {
      runQueueRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    window.setTimeout(() => {
      setFocusedRunId((prev) => (prev === id ? null : prev));
    }, 5000);
  }

  async function refresh(force = false) {
    if (refreshInFlight.current && !force) return;
    refreshInFlight.current = true;
    setErr(null);
    setRefreshing(true);
    try {
      const [sRes, rRes, cfgRes, ocRes, hRes] = await Promise.allSettled([
        opsSummaryService(region),
        opsListRuns(25),
        opsGetDocLoaderConfig(),
        opsGetConfig(),
        opsHealth(),
      ]);

      if (sRes.status === "fulfilled") {
        setSummary(sRes.value);
      } else {
        setErr(`ops/summary failed: ${sRes.reason?.message || "unknown error"}`);
      }

      if (rRes.status === "fulfilled") {
        setRuns((rRes.value?.results || []) as RunRow[]);
      }

      if (cfgRes.status === "fulfilled") {
        setDocIngestEnabled(!!cfgRes.value?.enabled);
      }

      if (ocRes.status === "fulfilled") {
        setOpsCfg(ocRes.value?.config || null);
        const cfgRow = ocRes.value?.config || {};
        setStaleScreenerMins(String(cfgRow?.stale_screener_minutes ?? 90));
        setStaleDocloaderMins(String(cfgRow?.stale_docloader_minutes ?? 180));
        setGlobalTimeoutMins(cfgRow?.durable_global_timeout_minutes == null ? "" : String(cfgRow.durable_global_timeout_minutes));
        setDocloaderTimeoutMins(cfgRow?.durable_docloader_timeout_minutes == null ? "" : String(cfgRow.durable_docloader_timeout_minutes));
        setAnalystTimeoutMins(cfgRow?.durable_analyst_pipeline_timeout_minutes == null ? "" : String(cfgRow.durable_analyst_pipeline_timeout_minutes));
      }

      setApiHealth(hRes.status === "fulfilled" ? "ok" : "down");
    } catch (e: any) {
      setErr(`refresh failed: ${e?.message || "unknown error"}`);
    } finally {
      setLastRefreshedAt(new Date().toISOString());
      setRefreshing(false);
      refreshInFlight.current = false;
    }
  }

  function parseMaybeInt(v: string): number | null {
    const s = String(v ?? "").trim();
    if (!s) return null;
    const n = Number(s);
    if (!Number.isFinite(n)) return null;
    return Math.trunc(n);
  }

  async function runAction(name: string, fn: () => Promise<any>) {
    setBusy(name);
    setOpMsg(null);
    try {
      const out = await fn();
      setOpMsg(`${name}: started${out?.run_id ? ` (run_id ${out.run_id})` : ""}`);
      await refresh(true);
    } catch (e: any) {
      setOpMsg(`${name}: failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function toggleDocIngestion(next: boolean) {
    setBusy("doc-toggle");
    setOpMsg(null);
    try {
      await opsUpdateDocLoaderConfig(next);
      setDocIngestEnabled(next);
      setOpMsg(`Filings ingestion ${next ? "enabled" : "disabled"}`);
      await refresh(true);
    } catch (e: any) {
      setOpMsg(`Toggle failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function saveOpsConfig() {
    setBusy("ops-config");
    setOpMsg(null);
    try {
      const patch = {
        stale_screener_minutes: parseMaybeInt(staleScreenerMins),
        stale_docloader_minutes: parseMaybeInt(staleDocloaderMins),
        durable_global_timeout_minutes: parseMaybeInt(globalTimeoutMins),
        durable_docloader_timeout_minutes: parseMaybeInt(docloaderTimeoutMins),
        durable_analyst_pipeline_timeout_minutes: parseMaybeInt(analystTimeoutMins),
      };
      await opsUpdateConfig(patch);
      setOpMsg("Ops runtime controls saved.");
      await refresh(true);
    } catch (e: any) {
      setOpMsg(`Saving ops controls failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function loadAgentSession(sessionId: string) {
    const sid = String(sessionId || "").trim();
    if (!sid) {
      setOpMsg("Agent session id is required.");
      return;
    }
    setBusy("agent-load");
    setOpMsg(null);
    try {
      const [sRes, aRes] = await Promise.all([
        opsGetAnalystAgentSession(sid),
        opsListAnalystAgentArtifacts(sid, 20),
      ]);
      const session = sRes?.session || null;
      const artifacts = aRes?.results || [];
      setAgentSessionId(sid);
      setAgentSession(session);
      setAgentArtifacts(artifacts);
      const active = artifacts[0] || null;
      setAgentArtifact(active);
      setAgentArtifactId(active?.artifact_id || "");
      setOpMsg(`Loaded analyst-agent session ${sid}.`);
    } catch (e: any) {
      setOpMsg(`Load session failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function createAgentSession() {
    if (!String(agentObjective || "").trim()) {
      setOpMsg("Agent objective is required.");
      return;
    }
    setBusy("agent-create");
    setOpMsg(null);
    try {
      const out = await opsCreateAnalystAgentSession({
        objective: agentObjective.trim(),
        strategyNote: agentStrategyNote.trim() || null,
        riskProfile: agentRiskProfile.trim() || null,
        region,
      });
      const session = out?.session || null;
      const artifact = out?.artifact || null;
      const sid = String(session?.session_id || "");
      setAgentSession(session);
      setAgentArtifact(artifact);
      setAgentSessionId(sid);
      setAgentArtifactId(String(artifact?.artifact_id || ""));
      if (sid) {
        const list = await opsListAnalystAgentArtifacts(sid, 20);
        setAgentArtifacts(list?.results || []);
      }
      setOpMsg(`Analyst-agent session created${sid ? ` (${sid})` : ""}.`);
      await refresh(true);
    } catch (e: any) {
      setOpMsg(`Create session failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function sendAgentMessage() {
    const sid = String(agentSessionId || "").trim();
    if (!sid) {
      setOpMsg("Set a session id first.");
      return;
    }
    if (!String(agentMessage || "").trim()) {
      setOpMsg("Message is required.");
      return;
    }
    setBusy("agent-message");
    setOpMsg(null);
    try {
      const out = await opsPostAnalystAgentMessage(sid, agentMessage.trim());
      setAgentSession(out?.session || null);
      setAgentMessage("");
      setOpMsg(`Message appended to session ${sid}.`);
    } catch (e: any) {
      setOpMsg(`Send message failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function regenerateAgentArtifact() {
    const sid = String(agentSessionId || "").trim();
    if (!sid) {
      setOpMsg("Set a session id first.");
      return;
    }
    setBusy("agent-artifact");
    setOpMsg(null);
    try {
      const out = await opsGenerateAnalystAgentArtifact(sid, { forceNewVersion: true, useLlm: agentUseLlm });
      const artifact = out?.artifact || null;
      setAgentArtifact(artifact);
      setAgentArtifactId(String(artifact?.artifact_id || ""));
      const list = await opsListAnalystAgentArtifacts(sid, 20);
      setAgentArtifacts(list?.results || []);
      setOpMsg(`Artifact generated${artifact?.artifact_id ? ` (${artifact.artifact_id})` : ""}.`);
    } catch (e: any) {
      setOpMsg(`Generate artifact failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function runAgent() {
    const sid = String(agentSessionId || "").trim();
    if (!sid) {
      setOpMsg("Set a session id first.");
      return;
    }
    setBusy("agent-run");
    setOpMsg(null);
    try {
      const out = await opsRunAnalystAgent(sid, {
        artifactId: String(agentArtifactId || "").trim() || null,
        region,
      });
      setOpMsg(`Analyst-agent run started (run_id ${out?.run_id || "n/a"}).`);
      await refresh(true);
    } catch (e: any) {
      setOpMsg(`Run analyst-agent failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  async function runOrderedPipeline500() {
    setBusy("ordered");
    setOpMsg("Ordered pipeline: starting Screen...");
    try {
      await opsRunScreener(null, region);

      let srt: string | null = null;
      for (let i = 0; i < 60; i++) {
        const meta = await opsScreenerLatestMeta(region);
        const m = (meta as any)?.meta || {};
        if (m?.status === "complete" && m?.run_ts) {
          srt = m.run_ts;
          break;
        }
        setOpMsg(`Ordered pipeline: waiting for Screen completion (${i + 1}/60)...`);
        await new Promise((r) => setTimeout(r, 10000));
      }

      if (!srt) throw new Error("Screener did not complete in wait window");

        if (docIngestEnabled) {
          setOpMsg(`Ordered pipeline: running Filings for screener ${srt}...`);
          await opsRunDocLoader(null, region, srt, docLoaderMode);
        } else {
          setOpMsg("Ordered pipeline: filings ingestion disabled; skipping Filings step...");
        }

      setOpMsg("Ordered pipeline: starting Analyse(500)...");
      const out: any = await opsRunAnalystPipeline({ topN: 500, ideasLimit: 10, docLimit: null, targetRunTs: srt }, region);
      setOpMsg(`Ordered pipeline started. analyst run_id: ${out?.run_id || "n/a"}`);
      await refresh(true);
    } catch (e: any) {
      setOpMsg(`Ordered pipeline failed - ${e?.message || "unknown error"}`);
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    void refresh(true);
    const id = setInterval(() => void refresh(), 30000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [region]);

  const running = runs.filter((r) => r.status === "running").length;
  const failed = runs.filter((r) => r.status === "error").length;
  const retryable = runs.filter((r) => r.retryable).length;
  const latestFailure = runs.find((r) => r.status === "error") || null;

  const screenerMeta = summary?.screener_meta || {};
  const docMeta = summary?.docloader_meta || {};
  const analystMeta = summary?.analyst_meta || {};
  const discoveryMeta = summary?.discovery_meta || {};
  const discoveryTs = discoveryMeta?.run_ts || screenerMeta?.universe_run_ts || screenerMeta?.discovery_run_ts || null;
  const pipeline = summary?.pipeline || {};
  const factoryMetrics = useMemo(() => {
    const fm = summary?.factory_metrics;
    if (fm && typeof fm === "object" && Object.keys(fm).length > 0) return fm;
    return buildFallbackFactoryMetrics(summary);
  }, [summary]);
  const healthMetrics = factoryMetrics?.health || {};
  const coverageMetrics = factoryMetrics?.coverage || {};
  const qualityMetrics = factoryMetrics?.quality || {};
  const evalMetrics = factoryMetrics?.evals || {};
  const evalDiagnostics = evalMetrics?.diagnostics || {};
  const screeningCoverage = coverageMetrics?.screening || {};
  const analysisCoverage = coverageMetrics?.analysis || {};
  const funnelMetrics = coverageMetrics?.funnel || {};
  const funnelScope = coverageMetrics?.scope || {};
  const funnelRowsRaw = Array.isArray(funnelMetrics?.rows) ? funnelMetrics.rows : [];
  const fallbackUniverse = Number(discoveryMeta?.symbols);
  const inferredUniverse = Number.isFinite(fallbackUniverse) && fallbackUniverse > 0 ? fallbackUniverse : Number(screeningCoverage?.screened_total);
  const funnelRows = funnelRowsRaw.length
    ? funnelRowsRaw
    : [
        { label: "Universe size", symbols: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? inferredUniverse : null, pct_universe: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? 100 : null },
        { label: "Eligible stocks", symbols: screeningCoverage?.eligible_total ?? null, pct_universe: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? (100 * Number(screeningCoverage?.eligible_total || 0)) / Number(inferredUniverse) : null },
        { label: "Screened stocks", symbols: screeningCoverage?.screened_total ?? null, pct_universe: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? (100 * Number(screeningCoverage?.screened_total || 0)) / Number(inferredUniverse) : null },
        { label: "Analysed stocks", symbols: analysisCoverage?.research_total ?? null, pct_universe: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? (100 * Number(analysisCoverage?.research_total || 0)) / Number(inferredUniverse) : null },
        { label: "Ready", symbols: analysisCoverage?.ready_total ?? null, pct_universe: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? (100 * Number(analysisCoverage?.ready_total || 0)) / Number(inferredUniverse) : null },
        { label: "Ranked", symbols: analysisCoverage?.ranked_total ?? null, pct_universe: Number.isFinite(inferredUniverse) && inferredUniverse > 0 ? (100 * Number(analysisCoverage?.ranked_total || 0)) / Number(inferredUniverse) : null },
      ];
  const availabilityMetrics = qualityMetrics?.availability || {};
  const dqMetrics = qualityMetrics?.data_quality || {};
  const trendMetrics = factoryMetrics?.trends || {};
  const screeningTrend = trendMetrics?.screening_eligible_pct || [];
  const readinessTrend = trendMetrics?.analysis_readiness_pct || [];
  const evalTrendRec = trendMetrics?.eval_pass_rate?.recommendation || [];
  const evalTrendCal = trendMetrics?.eval_pass_rate?.calibration || [];
  const evalDetailedRuns = Array.isArray(evalMetrics?.detailed_runs) ? evalMetrics.detailed_runs : [];
  const modelMix30d = Array.isArray(evalDiagnostics?.confidence_model_mix_30d) ? evalDiagnostics.confidence_model_mix_30d : [];
  const modelMixLatestRun = Array.isArray(evalDiagnostics?.confidence_model_mix_latest_run) ? evalDiagnostics.confidence_model_mix_latest_run : [];
  const segmentBalance = evalDiagnostics?.segment_balance || {};
  const recSegmentDiag = segmentBalance?.recommendation_shadow || null;
  const calSegmentDiag = segmentBalance?.calibration_shadow || null;
  const recFailingSegments = Array.isArray(recSegmentDiag?.failing_active_segments) ? recSegmentDiag.failing_active_segments : [];
  const calFailingSegments = Array.isArray(calSegmentDiag?.failing_active_segments) ? calSegmentDiag.failing_active_segments : [];
  const qualityChecks = summary?.quality_checks || {};
  const latestProdValidation = qualityChecks?.latest_production_validation || {};
  const blockerChecks = Array.isArray(healthMetrics?.blocker_checks) ? healthMetrics.blocker_checks : [];
  const blockerChecksLabel = blockerChecks.length ? blockerChecks.map((x: any) => friendlyCheckName(String(x || ""))).join(", ") : "None";
  const blockerRows = Array.isArray(latestProdValidation?.blockers_json) ? latestProdValidation.blockers_json : [];
  const phase1Blocker = blockerRows.find((x: any) => String(x?.check_name || "") === "phase1_source_freshness") || null;
  const phase1Details = phase1Blocker?.details || {};
  const phase1ErroredSourcesLabel = formatSourceList(phase1Details?.errored_sources);
  const phase1MissingSourcesLabel = formatSourceList(phase1Details?.missing_sources);
  const phase1StaleSourcesLabel = formatSourceList(phase1Details?.stale_sources);
  const failedRunsSorted = [...runs]
    .filter((r) => String(r?.status || "").toLowerCase() === "error")
    .sort((a: any, b: any) => {
      const ta = new Date(a?.updated_at || 0).getTime();
      const tb = new Date(b?.updated_at || 0).getTime();
      return tb - ta;
    });
  const latestFailedRun = failedRunsSorted[0] || null;
  const failedRunsLabel = failedRunsSorted.length
    ? failedRunsSorted
        .slice(0, 3)
        .map((r: any) => `${String(r?.job_name || "unknown")} (${fmtTs(r?.updated_at)})`)
        .join("; ")
    : "None";
  const sourceStatusCounts = healthMetrics?.source_status_counts || {};
  const sourceStatusRows = Object.entries(sourceStatusCounts || {}).sort((a: any, b: any) => Number(b?.[1] || 0) - Number(a?.[1] || 0));
  const dqGradeRows = Object.entries(dqMetrics?.grade_distribution || {}).sort((a: any, b: any) => Number(b?.[1] || 0) - Number(a?.[1] || 0));
  const evalCards = [
    { key: "rec_offline", label: "Recommendation (offline)", payload: evalMetrics?.recommendation_offline || null },
    { key: "rec_shadow", label: "Recommendation (shadow)", payload: evalMetrics?.recommendation_shadow || null },
    { key: "cal_offline", label: "Calibration (offline)", payload: evalMetrics?.calibration_offline || null },
    { key: "cal_shadow", label: "Calibration (shadow)", payload: evalMetrics?.calibration_shadow || null },
  ].filter((x) => x.payload);

  function fmtPct(v: any, digits = 1) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "-";
    return `${n.toFixed(digits)}%`;
  }
  function fmtNum(v: any, digits = 2) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "-";
    return n.toFixed(digits);
  }
  function fmtRate(v: any, digits = 2) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "-";
    const pct = n <= 1 ? n * 100 : n;
    return `${pct.toFixed(digits)}%`;
  }
  function evalTypeLabel(v: any) {
    const s = String(v || "").trim();
    if (!s) return "-";
    return s.replaceAll("_", " ");
  }

  const stage = useMemo(() => {
    const discoveryReady = !!discoveryTs;

    const screenerStatus = String(pipeline?.screener || "").toLowerCase();
    const screenerTone: Tone =
      screenerStatus === "failed" || screenerStatus === "stalled"
        ? "bad"
        : screenerStatus === "running"
        ? "warn"
        : screenerStatus === "complete" || screenerStatus === "ready"
        ? "ok"
        : "warn";

    const filingsStatus = String(pipeline?.filings_status || pipeline?.docloader || "").toLowerCase();
    const filingsTone: Tone = !docIngestEnabled
      ? "neutral"
      : filingsStatus === "failed" || filingsStatus === "stalled"
      ? "bad"
      : filingsStatus === "running"
      ? "warn"
      : filingsStatus === "complete" || filingsStatus === "ready"
      ? "ok"
      : "warn";

    const analystStatus = String(pipeline?.analyst || "").toLowerCase();
    const analystTone: Tone =
      analystStatus === "failed" || analystStatus === "stalled"
        ? "bad"
        : analystStatus === "running"
        ? "warn"
        : analystStatus === "complete" || analystStatus === "ready"
        ? "ok"
        : "warn";

    return {
      discovery: {
        label: discoveryReady ? "Ready" : "Missing",
        tone: discoveryReady ? "ok" : "warn",
      },
      screener: {
        label: screenerStatus || (screenerMeta?.run_ts ? "complete" : "missing"),
        tone: screenerTone,
      },
      filings: {
        label: docIngestEnabled ? (filingsStatus || (docMeta?.run_ts ? "complete" : "missing")) : "disabled",
        tone: filingsTone,
      },
      analyst: {
        label: analystStatus || (analystMeta?.run_ts ? "complete" : "missing"),
        tone: analystTone,
      },
    };
  }, [analystMeta?.run_ts, discoveryTs, docIngestEnabled, docMeta?.run_ts, pipeline?.analyst, pipeline?.docloader, pipeline?.filings_status, pipeline?.screener, screenerMeta?.run_ts]);

  return (
    <main className="opsRoot">
      <div className="opsHeader">
        <div className="opsHeaderTitleWrap">
          <h1 className="opsTitle">Ops dashboard</h1>
          <p className="opsSubtitle">Run, monitor, and recover the research pipeline.</p>
        </div>
        <div className="opsToolbar">
          <label className="opsToolbarLabel">Region</label>
          <select
            className="opsInput opsSelectCompact"
            value={region}
            onChange={(e) => setRegion((e.target.value as "us" | "india") || "us")}
          >
            <option value="us">US</option>
            <option value="india">India</option>
          </select>
          <button
            className="btn opsBtn"
            onClick={() => void refresh(true)}
            disabled={!!busy}
          >
            {refreshing ? "Refreshing..." : "Refresh status"}
          </button>
        </div>
      </div>

      <div className="opsMeta">
        Last refreshed: {lastRefreshedAt ? fmtTs(lastRefreshedAt) : "-"}
      </div>

      <div className="opsPillRow">
        <Pill label={`API ${apiHealth === "ok" ? "Healthy" : apiHealth === "down" ? "Down" : "Unknown"}`} tone={apiHealth === "ok" ? "ok" : apiHealth === "down" ? "bad" : "warn"} />
        <Pill label={`Running: ${running}`} tone={running > 0 ? "warn" : "neutral"} />
        <Pill label={`Failed: ${failed}`} tone={failed > 0 ? "bad" : "neutral"} />
        <Pill label={`Retryable: ${retryable}`} tone={retryable > 0 ? "warn" : "neutral"} />
        <Pill label={`Filings ingestion: ${docIngestEnabled ? "ON" : "OFF"}`} tone={docIngestEnabled ? "ok" : "warn"} />
      </div>

      {err ? (
        <div className="opsBanner opsBannerError">
          {err}
        </div>
      ) : null}
      {opMsg ? <div className="opsBanner opsBannerInfo">{opMsg}</div> : null}

      <section className="opsPanel" style={{ marginTop: 16 }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Research Factory Metrics</div>
        <div style={{ marginTop: 6, color: OPS_MUTED, fontSize: 13 }}>
          Tenant-safe operational view for health, coverage, quality, and evaluation gates.
        </div>
        <div className="opsGrid2" style={{ marginTop: 12 }}>
          <div className="opsMetricCard">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <div style={{ fontSize: 14, fontWeight: 800 }}>Health &amp; Freshness</div>
              <Pill
                label={String(healthMetrics?.status || "unknown")}
                tone={
                  String(healthMetrics?.status || "").toLowerCase() === "healthy"
                    ? "ok"
                    : String(healthMetrics?.status || "").toLowerCase() === "degraded"
                    ? "bad"
                    : "warn"
                }
              />
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Metric</th>
                    <th style={{ padding: "6px 4px" }}>Current value</th>
                    <th style={{ padding: "6px 4px" }}>Why / details</th>
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Overall system health</td>
                    <td style={{ padding: "6px 4px" }}>{String(healthMetrics?.status || "unknown")}</td>
                    <td style={{ padding: "6px 4px" }}>
                      {String(healthMetrics?.status || "").toLowerCase() === "healthy"
                        ? "No active blockers and no recent failed runs."
                        : "Attention needed: one or more hard checks failed or recent jobs failed."}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Production validation gate</td>
                    <td style={{ padding: "6px 4px" }}>
                      {healthMetrics?.production_validation_passed ? "pass" : "fail"} · blockers {healthMetrics?.validation_blockers ?? "-"}
                    </td>
                    <td style={{ padding: "6px 4px" }}>
                      {blockerChecks.length
                        ? `Open blocker checks: ${blockerChecksLabel}`
                        : "All blocker checks passed."}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>
                      Blocker drill-down
                    </td>
                    <td style={{ padding: "6px 4px" }}>{blockerChecksLabel}</td>
                    <td style={{ padding: "6px 4px" }}>
                      Phase-1 error sources: {phase1ErroredSourcesLabel} · stale: {phase1StaleSourcesLabel} · missing: {phase1MissingSourcesLabel}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Recent failed runs</td>
                    <td style={{ padding: "6px 4px" }}>{healthMetrics?.recent_failed_runs ?? "-"}</td>
                    <td style={{ padding: "6px 4px" }}>
                      {failedRunsSorted.length ? (
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                          <span>
                            {`Latest: ${String(latestFailedRun?.job_name || "unknown")} at ${fmtTs(latestFailedRun?.updated_at)} · ${String(latestFailedRun?.last_error || "no error text")}`}
                          </span>
                          {latestFailedRun?.run_id ? (
                            <button
                              onClick={() => jumpToRun(latestFailedRun.run_id)}
                              style={{
                                padding: "4px 8px",
                                borderRadius: 8,
                                border: "1px solid #d4d4d8",
                                background: "#fff",
                                cursor: "pointer",
                                whiteSpace: "nowrap",
                              }}
                            >
                              Open run
                            </button>
                          ) : null}
                        </div>
                      ) : (
                        "No recent failed jobs."
                      )}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Failed runs (latest 3)</td>
                    <td style={{ padding: "6px 4px" }}>{failedRunsSorted.length ? Math.min(3, failedRunsSorted.length) : 0}</td>
                    <td style={{ padding: "6px 4px" }}>{failedRunsLabel}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Phase-1 freshness summary</td>
                    <td style={{ padding: "6px 4px" }}>
                      missing {healthMetrics?.phase1_source_freshness?.missing_sources ?? "-"}, stale {healthMetrics?.phase1_source_freshness?.stale_sources ?? "-"}, error {healthMetrics?.phase1_source_freshness?.errored_sources ?? "-"}
                    </td>
                    <td style={{ padding: "6px 4px" }}>
                      Freshness gate for must-have sources. Any error here can block production validation.
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Tracked sources</td>
                    <td style={{ padding: "6px 4px" }}>{healthMetrics?.sources_latest_count ?? "-"}</td>
                    <td style={{ padding: "6px 4px" }}>Number of data sources with latest status snapshots.</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Average freshness score</td>
                    <td style={{ padding: "6px 4px" }}>{fmtNum(healthMetrics?.source_freshness_score_avg)}</td>
                    <td style={{ padding: "6px 4px" }}>Higher is fresher overall. This can look good even when one critical source is failing.</td>
                  </tr>
                  <tr>
                    <td style={{ padding: "6px 4px" }}>Sources older than 7 days</td>
                    <td style={{ padding: "6px 4px" }}>{healthMetrics?.sources_older_than_7d ?? "-"}</td>
                    <td style={{ padding: "6px 4px" }}>Count of sources with stale latest snapshot (&gt;7 days).</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Source status</th>
                    <th style={{ padding: "6px 4px" }}>Count</th>
                  </tr>
                </thead>
                <tbody>
                  {sourceStatusRows.length ? (
                    sourceStatusRows.map((row: any) => (
                      <tr key={String(row?.[0] || "status")} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{friendlySourceStatus(String(row?.[0] || "unknown"))}</td>
                        <td style={{ padding: "6px 4px" }}>{Number(row?.[1] || 0)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={2}>No source status rows.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="opsMetricCard">
            <div style={{ fontSize: 14, fontWeight: 800 }}>Coverage Funnel</div>
            <div style={{ marginTop: 6, fontSize: 12, color: OPS_MUTED }}>
              Scope: {funnelScope?.mode === "service_backend" ? "Service/backend baseline run" : "Unknown"}
              {funnelScope?.region ? ` · region ${String(funnelScope.region).toUpperCase()}` : ""}
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Stage</th>
                    <th style={{ padding: "6px 4px" }}>Symbols</th>
                    <th style={{ padding: "6px 4px" }}>% universe</th>
                  </tr>
                </thead>
                <tbody>
                  {funnelRows.length ? (
                    funnelRows.map((row: any, idx: number) => (
                      <tr key={`${row?.stage || row?.label || "stage"}-${idx}`} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{row?.label || row?.stage || "-"}</td>
                        <td style={{ padding: "6px 4px" }}>{row?.symbols ?? "-"}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtPct(row?.pct_universe)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={3}>No funnel data yet.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 6, fontSize: 12, color: OPS_MUTED }}>
              Top readiness blockers: {(analysisCoverage?.not_ready_reasons_top || []).slice(0, 3).map((r: any) => `${r?.key || "unknown"} (${r?.count ?? 0})`).join(", ") || "-"}
            </div>
          </div>

          <div className="opsMetricCard">
            <div style={{ fontSize: 14, fontWeight: 800 }}>Data Availability &amp; Quality</div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Metric</th>
                    <th style={{ padding: "6px 4px" }}>Value</th>
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Price available</td>
                    <td style={{ padding: "6px 4px" }}>{fmtPct(availabilityMetrics?.price_available_pct)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Target range available</td>
                    <td style={{ padding: "6px 4px" }}>{fmtPct(availabilityMetrics?.target_range_available_pct)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Revenue/Profit/FCF facts</td>
                    <td style={{ padding: "6px 4px" }}>{fmtPct(availabilityMetrics?.revenue_points_pct)} / {fmtPct(availabilityMetrics?.profit_points_pct)} / {fmtPct(availabilityMetrics?.fcf_points_pct)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Provider errors</td>
                    <td style={{ padding: "6px 4px" }}>{fmtPct(availabilityMetrics?.provider_error_rows_pct)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Price stale &gt;48h</td>
                    <td style={{ padding: "6px 4px" }}>{fmtPct(availabilityMetrics?.stale_price_rows_48h_pct)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Evidence docs avg</td>
                    <td style={{ padding: "6px 4px" }}>{fmtNum(availabilityMetrics?.evidence_docs_avg)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>DQ score avg (p50)</td>
                    <td style={{ padding: "6px 4px" }}>{fmtNum(dqMetrics?.score_avg)} ({fmtNum(dqMetrics?.score_p50)})</td>
                  </tr>
                  {(qualityMetrics as any)?.fallback_doc_symbols != null || (qualityMetrics as any)?.fallback_fact_symbols != null ? (
                    <tr>
                      <td style={{ padding: "6px 4px" }}>Docs/Facts symbols</td>
                      <td style={{ padding: "6px 4px" }}>{(qualityMetrics as any)?.fallback_doc_symbols ?? "-"} / {(qualityMetrics as any)?.fallback_fact_symbols ?? "-"}</td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>DQ grade</th>
                    <th style={{ padding: "6px 4px" }}>Count</th>
                  </tr>
                </thead>
                <tbody>
                  {dqGradeRows.length ? (
                    dqGradeRows.map((row: any) => (
                      <tr key={String(row?.[0] || "grade")} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{String(row?.[0] || "unknown")}</td>
                        <td style={{ padding: "6px 4px" }}>{Number(row?.[1] || 0)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={2}>No DQ grade rows.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="opsMetricCard">
            <div style={{ fontSize: 14, fontWeight: 800 }}>Evaluation Gates</div>
            <div style={{ marginTop: 6, fontSize: 12, color: OPS_TEXT }}>
              Passed cards: {evalMetrics?.cards_passed ?? "-"} / {evalMetrics?.cards_total ?? "-"} ({fmtPct(evalMetrics?.overall_pass_pct)})
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Eval</th>
                    <th style={{ padding: "6px 4px" }}>Pass</th>
                    <th style={{ padding: "6px 4px" }}>Outcomes</th>
                    <th style={{ padding: "6px 4px" }}>Hit</th>
                    <th style={{ padding: "6px 4px" }}>Cal Err</th>
                  </tr>
                </thead>
                <tbody>
                  {evalCards.length ? (
                    evalCards.map((card: any) => (
                      <tr key={card.key} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{card.label}</td>
                        <td style={{ padding: "6px 4px" }}>
                          <Pill label={card.payload?.passed ? "pass" : "fail"} tone={card.payload?.passed ? "ok" : "bad"} />
                        </td>
                        <td style={{ padding: "6px 4px" }}>{card.payload?.outcome_count ?? "-"}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtRate(card.payload?.hit_rate, 2)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtNum(card.payload?.calibration_error, 4)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={5}>No evaluation runs found.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 8, fontSize: 12, color: OPS_SUBTLE }}>Detailed runs (latest 60)</div>
            <div style={{ marginTop: 6, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Created</th>
                    <th style={{ padding: "6px 4px" }}>Eval type</th>
                    <th style={{ padding: "6px 4px" }}>Model</th>
                    <th style={{ padding: "6px 4px" }}>Pass</th>
                    <th style={{ padding: "6px 4px" }}>Outcomes</th>
                    <th style={{ padding: "6px 4px" }}>Hit</th>
                    <th style={{ padding: "6px 4px" }}>Gate pass</th>
                    <th style={{ padding: "6px 4px" }}>Cal err</th>
                    <th style={{ padding: "6px 4px" }}>Drawdown</th>
                    <th style={{ padding: "6px 4px" }}>Turnover bps</th>
                    <th style={{ padding: "6px 4px" }}>Regret</th>
                    <th style={{ padding: "6px 4px" }}>Segments</th>
                    <th style={{ padding: "6px 4px" }}>Largest segment</th>
                    <th style={{ padding: "6px 4px" }}>Windows</th>
                    <th style={{ padding: "6px 4px" }}>Feedback agree</th>
                  </tr>
                </thead>
                <tbody>
                  {evalDetailedRuns.length ? (
                    evalDetailedRuns.map((r: any) => (
                      <tr key={String(r?.eval_id || `${r?.eval_type || "eval"}-${r?.created_at || ""}`)} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{fmtTs(r?.created_at)}</td>
                        <td style={{ padding: "6px 4px" }}>{evalTypeLabel(r?.eval_type)}</td>
                        <td style={{ padding: "6px 4px" }}>{String(r?.confidence_model_version || "-")}</td>
                        <td style={{ padding: "6px 4px" }}>
                          <Pill label={r?.passed ? "pass" : "fail"} tone={r?.passed ? "ok" : "bad"} />
                        </td>
                        <td style={{ padding: "6px 4px" }}>{r?.outcome_count ?? "-"}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtRate(r?.hit_rate, 2)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtRate(r?.gate_pass_rate, 2)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtNum(r?.calibration_error, 4)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtNum(r?.avg_buy_drawdown, 4)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtNum(r?.avg_turnover_cost_bps, 2)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtNum(r?.avg_decision_regret_vs_benchmark, 4)}</td>
                        <td style={{ padding: "6px 4px" }}>{r?.segment_passed_count ?? 0}/{r?.segment_count ?? 0}</td>
                        <td style={{ padding: "6px 4px" }}>
                          {r?.largest_segment_name
                            ? `${String(r?.largest_segment_name)} (${fmtPct(r?.largest_segment_share_real)})`
                            : "-"}
                        </td>
                        <td style={{ padding: "6px 4px" }}>{r?.window_passed_count ?? 0}/{r?.window_count ?? 0}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtRate(r?.feedback_agreement_rate, 2)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={15}>No detailed evaluation runs found.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 10, fontSize: 12, color: OPS_SUBTLE }}>Model &amp; segment diagnostics</div>
            <div style={{ marginTop: 6, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Metric</th>
                    <th style={{ padding: "6px 4px" }}>Value</th>
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Dominant model (30d)</td>
                    <td style={{ padding: "6px 4px" }}>
                      {evalDiagnostics?.dominant_model_30d
                        ? `${String(evalDiagnostics.dominant_model_30d)} (${fmtPct(evalDiagnostics?.dominant_model_30d_pct)})`
                        : "-"}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Legacy model share (30d)</td>
                    <td style={{ padding: "6px 4px" }}>{fmtPct(evalDiagnostics?.legacy_model_30d_pct)}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Dominant model (latest recommendation run)</td>
                    <td style={{ padding: "6px 4px" }}>
                      {evalDiagnostics?.dominant_model_latest_run
                        ? `${String(evalDiagnostics.dominant_model_latest_run)} (${fmtPct(evalDiagnostics?.dominant_model_latest_run_pct)})`
                        : "-"}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Latest recommendation run ID</td>
                    <td style={{ padding: "6px 4px" }}>{String(evalDiagnostics?.latest_recommendation_run_id || "-")}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Recommendation shadow segments</td>
                    <td style={{ padding: "6px 4px" }}>
                      {recSegmentDiag
                        ? `${recSegmentDiag?.segment_passed_count ?? 0}/${recSegmentDiag?.segment_count ?? 0} passed · active ${recSegmentDiag?.active_segments ?? 0}/${recSegmentDiag?.required_active_segments ?? 0}`
                        : "-"}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Recommendation shadow concentration</td>
                    <td style={{ padding: "6px 4px" }}>
                      {recSegmentDiag?.largest_segment_name
                        ? `${String(recSegmentDiag.largest_segment_name)} (${fmtPct(recSegmentDiag?.largest_segment_share_real)})`
                        : "-"}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Recommendation failing segments</td>
                    <td style={{ padding: "6px 4px" }}>{recFailingSegments.length ? recFailingSegments.join(", ") : "None"}</td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Calibration shadow segments</td>
                    <td style={{ padding: "6px 4px" }}>
                      {calSegmentDiag
                        ? `${calSegmentDiag?.segment_passed_count ?? 0}/${calSegmentDiag?.segment_count ?? 0} passed · active ${calSegmentDiag?.active_segments ?? 0}/${calSegmentDiag?.required_active_segments ?? 0}`
                        : "-"}
                    </td>
                  </tr>
                  <tr style={{ borderBottom: "1px solid #f4f4f5" }}>
                    <td style={{ padding: "6px 4px" }}>Calibration shadow concentration</td>
                    <td style={{ padding: "6px 4px" }}>
                      {calSegmentDiag?.largest_segment_name
                        ? `${String(calSegmentDiag.largest_segment_name)} (${fmtPct(calSegmentDiag?.largest_segment_share_real)})`
                        : "-"}
                    </td>
                  </tr>
                  <tr>
                    <td style={{ padding: "6px 4px" }}>Calibration failing segments</td>
                    <td style={{ padding: "6px 4px" }}>{calFailingSegments.length ? calFailingSegments.join(", ") : "None"}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Model mix (30d)</th>
                    <th style={{ padding: "6px 4px" }}>Rows</th>
                    <th style={{ padding: "6px 4px" }}>%</th>
                  </tr>
                </thead>
                <tbody>
                  {modelMix30d.length ? (
                    modelMix30d.map((row: any) => (
                      <tr key={`mix30-${String(row?.model_version || "legacy_v0")}`} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{String(row?.model_version || "legacy_v0")}</td>
                        <td style={{ padding: "6px 4px" }}>{Number(row?.rows || 0)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtPct(row?.pct)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={3}>No model-mix rows for last 30 days.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div style={{ marginTop: 8, overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                    <th style={{ padding: "6px 4px" }}>Model mix (latest recommendation run)</th>
                    <th style={{ padding: "6px 4px" }}>Rows</th>
                    <th style={{ padding: "6px 4px" }}>%</th>
                  </tr>
                </thead>
                <tbody>
                  {modelMixLatestRun.length ? (
                    modelMixLatestRun.map((row: any) => (
                      <tr key={`mixLatest-${String(row?.model_version || "legacy_v0")}`} style={{ borderBottom: "1px solid #f4f4f5" }}>
                        <td style={{ padding: "6px 4px" }}>{String(row?.model_version || "legacy_v0")}</td>
                        <td style={{ padding: "6px 4px" }}>{Number(row?.rows || 0)}</td>
                        <td style={{ padding: "6px 4px" }}>{fmtPct(row?.pct)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td style={{ padding: "8px 4px", color: OPS_MUTED }} colSpan={3}>No model-mix rows for latest recommendation run.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
        <div className="opsGrid4" style={{ marginTop: 12 }}>
          <Sparkline
            title="Screening eligible %"
            points={screeningTrend}
            valueKey="eligible_pct"
            lineColor="#0284c7"
            suffix="%"
          />
          <Sparkline
            title="Analysis ready %"
            points={readinessTrend}
            valueKey="ready_pct"
            lineColor="#0f766e"
            suffix="%"
          />
          <Sparkline
            title="Recommendation eval pass %"
            points={evalTrendRec}
            valueKey="pass_pct"
            lineColor="#7c3aed"
            suffix="%"
          />
          <Sparkline
            title="Calibration eval pass %"
            points={evalTrendCal}
            valueKey="pass_pct"
            lineColor="#b45309"
            suffix="%"
          />
        </div>
      </section>

      <section style={{ marginTop: 16 }}>
        <div className="opsGrid2">
          <StageCard
            title="Discovery"
            subtitle="Shared universe refresh for the selected region"
            statusLabel={stage.discovery.label}
            tone={stage.discovery.tone as Tone}
            lastRun={discoveryTs}
            actions={
              <button
                disabled={!!busy}
                onClick={() => runAction("Discovery", () => opsRunDiscovery(region))}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "Discovery" ? "Running..." : "Run Discovery"}
              </button>
            }
            details={<span>Updates baseline candidate universe and market inputs.</span>}
          />

          <StageCard
            title="Screening"
            subtitle="Strategy-weighted ranking pass"
            statusLabel={stage.screener.label}
            tone={stage.screener.tone as Tone}
            lastRun={screenerMeta?.run_ts}
            actions={
              <button
                disabled={!!busy}
                onClick={() => runAction("Screener", () => opsRunScreener(screenerMode || null, region))}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "Screener" ? "Running..." : "Run Screener"}
              </button>
            }
            details={
              <span>
                Rows written: {screenerMeta?.rows_written ?? "-"} · Mode:
                <span style={{ marginLeft: 6 }}>
                  <LabeledInput label="Screener mode" value={screenerMode} onChange={setScreenerMode} placeholder="default" width={140} />
                </span>
              </span>
            }
          />

          <StageCard
            title="Filings Ingestion"
            subtitle="Deep docs + structured facts ingestion"
            statusLabel={stage.filings.label}
            tone={stage.filings.tone as Tone}
            lastRun={docMeta?.run_ts}
            actions={
              <>
                <button
                  disabled={!!busy || busy === "doc-toggle"}
                  onClick={() => void toggleDocIngestion(!docIngestEnabled)}
                  style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: docIngestEnabled ? "#ecfdf5" : "#fff", cursor: "pointer" }}
                >
                  {busy === "doc-toggle" ? "Saving..." : `Turn ${docIngestEnabled ? "Off" : "On"}`}
                </button>
                <button
                  disabled={!!busy || !docIngestEnabled}
                  onClick={() => runAction("Doc Loader", () => opsRunDocLoader(parseMaybeInt(docLimit), region, null, docLoaderMode))}
                  style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
                >
                  {busy === "Doc Loader" ? "Running..." : "Run Filings Ingestion"}
                </button>
                <button
                  disabled={!!busy}
                  onClick={() => runAction("Backfill Embeddings", () => opsBackfillEmbeddings(parseMaybeInt(backfillBatch), backfillTargetRunTs || null))}
                  style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
                >
                  {busy === "Backfill Embeddings" ? "Running..." : "Backfill Embeddings"}
                </button>
              </>
            }
            details={
              <span>
                Docs symbols: {docMeta?.coverage_docs?.symbols_with_docs ?? "-"} · Facts symbols: {docMeta?.coverage_facts?.symbols_with_facts ?? "-"} ·
                <span style={{ marginLeft: 6, display: "inline-flex", gap: 8, flexWrap: "wrap", verticalAlign: "middle" }}>
                  <LabeledInput label="Doc limit" value={docLimit} onChange={setDocLimit} placeholder="all" width={90} />
                  <span style={{ display: "inline-flex", flexDirection: "column", gap: 4 }}>
                    <label style={{ fontSize: 11, color: OPS_SUBTLE, fontWeight: 700 }}>Doc mode</label>
                    <select
                      value={docLoaderMode}
                      onChange={(e) => setDocLoaderMode((e.target.value as "all" | "missing_only") || "all")}
                      style={{ width: 170, padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff" }}
                    >
                      <option value="all">All symbols</option>
                      <option value="missing_only">Only missing symbols</option>
                    </select>
                  </span>
                  <LabeledInput label="Backfill batch" value={backfillBatch} onChange={setBackfillBatch} placeholder="20" width={90} />
                  <LabeledInput label="Target run_ts" value={backfillTargetRunTs} onChange={setBackfillTargetRunTs} placeholder="optional" width={210} />
                </span>
              </span>
            }
          />

          <StageCard
            title="Analyst"
            subtitle="Personalized analyst scoring/thesis generation"
            statusLabel={stage.analyst.label}
            tone={stage.analyst.tone as Tone}
            lastRun={analystMeta?.run_ts}
            actions={
              <button
                disabled={!!busy}
                onClick={() =>
                  runAction("Analyst Pipeline", () =>
                    opsRunAnalystPipeline(
                      {
                        topN: parseMaybeInt(analystTopN),
                        ideasLimit: parseMaybeInt(analystIdeasLimit),
                        docLimit: parseMaybeInt(analystDocLimit),
                      },
                      region
                    )
                  )
                }
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "Analyst Pipeline" ? "Running..." : "Run Analyst"}
              </button>
            }
            details={
              <span>
                Latest rows: {analystMeta?.rows_written ?? "-"} · Top N:
                <span style={{ marginLeft: 6, display: "inline-flex", gap: 8, flexWrap: "wrap", verticalAlign: "middle" }}>
                  <LabeledInput label="Top N" value={analystTopN} onChange={setAnalystTopN} width={90} />
                  <LabeledInput label="Ideas limit" value={analystIdeasLimit} onChange={setAnalystIdeasLimit} width={90} />
                  <LabeledInput label="Doc limit" value={analystDocLimit} onChange={setAnalystDocLimit} placeholder="optional" width={90} />
                </span>
              </span>
            }
          />
        </div>
      </section>

      <section className="opsPanel" style={{ marginTop: 12 }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Runtime controls</div>
        <div style={{ marginTop: 8, color: OPS_MUTED, fontSize: 13 }}>
          Owner controls for stale-state detection and durable timeout policy (minutes). Blank means unset.
        </div>
        <div className="opsGrid5" style={{ marginTop: 10 }}>
          <LabeledInput label="Screener stale (mins)" value={staleScreenerMins} onChange={setStaleScreenerMins} placeholder="90" />
          <LabeledInput label="Filings stale (mins)" value={staleDocloaderMins} onChange={setStaleDocloaderMins} placeholder="180" />
          <LabeledInput label="Global timeout (mins)" value={globalTimeoutMins} onChange={setGlobalTimeoutMins} placeholder="unset" />
          <LabeledInput label="Filings timeout (mins)" value={docloaderTimeoutMins} onChange={setDocloaderTimeoutMins} placeholder="unset" />
          <LabeledInput label="Analyst timeout (mins)" value={analystTimeoutMins} onChange={setAnalystTimeoutMins} placeholder="unset" />
        </div>
        <div style={{ marginTop: 10 }}>
          <button
            disabled={!!busy}
            onClick={() => void saveOpsConfig()}
            style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
          >
            {busy === "ops-config" ? "Saving..." : "Save Runtime Controls"}
          </button>
        </div>
      </section>

      <section className="opsPanel" style={{ marginTop: 12 }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Orchestrated run</div>
        <div style={{ fontSize: 13, color: OPS_MUTED, marginTop: 6 }}>
          Recommended sequence: Discovery -&gt; Screen -&gt; Filings -&gt; Analyse (500).
        </div>
        <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            disabled={!!busy}
            onClick={() => void runOrderedPipeline500()}
            style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
          >
            {busy === "ordered" ? "Running ordered pipeline..." : "Run Ordered Pipeline"}
          </button>
        </div>
      </section>

      <section className="opsPanel" style={{ marginTop: 12 }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Analyst Agent (Service Scope)</div>
        <div style={{ marginTop: 6, color: OPS_MUTED, fontSize: 13 }}>
          Create a session, iteratively refine objective, generate versioned artifacts, and run the agent pipeline.
        </div>

        <div className="opsSplitWide" style={{ marginTop: 10 }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span style={{ fontSize: 12, color: OPS_SUBTLE, fontWeight: 700 }}>Objective</span>
              <textarea
                value={agentObjective}
                onChange={(e) => setAgentObjective(e.target.value)}
                placeholder="Example: Find durable US compounders with strong ROIC and manageable leverage."
                rows={4}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", color: OPS_TEXT, resize: "vertical" }}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span style={{ fontSize: 12, color: OPS_SUBTLE, fontWeight: 700 }}>Strategy note</span>
              <input
                value={agentStrategyNote}
                onChange={(e) => setAgentStrategyNote(e.target.value)}
                placeholder="Optional context for factor/style constraints"
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", color: OPS_TEXT }}
              />
            </label>
            <LabeledInput label="Risk profile" value={agentRiskProfile} onChange={setAgentRiskProfile} placeholder="moderate" />
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <button
                disabled={!!busy}
                onClick={() => void createAgentSession()}
                style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "agent-create" ? "Creating..." : "Create Session"}
              </button>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, color: OPS_SUBTLE }}>
                <input type="checkbox" checked={agentUseLlm} onChange={(e) => setAgentUseLlm(e.target.checked)} />
                Use LLM for artifact generation
              </label>
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <LabeledInput label="Session ID" value={agentSessionId} onChange={setAgentSessionId} placeholder="session id" />
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                disabled={!!busy}
                onClick={() => void loadAgentSession(agentSessionId)}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "agent-load" ? "Loading..." : "Load Session"}
              </button>
              <button
                disabled={!!busy}
                onClick={() => void regenerateAgentArtifact()}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "agent-artifact" ? "Generating..." : "Generate Artifact"}
              </button>
            </div>
            <LabeledInput label="Artifact ID (optional)" value={agentArtifactId} onChange={setAgentArtifactId} placeholder="latest if blank" />
            <button
              disabled={!!busy}
              onClick={() => void runAgent()}
              style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer", width: "fit-content" }}
            >
              {busy === "agent-run" ? "Running..." : "Run Analyst Agent"}
            </button>
          </div>
        </div>

        <div className="opsSplitWide" style={{ marginTop: 10 }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span style={{ fontSize: 12, color: OPS_SUBTLE, fontWeight: 700 }}>Message to session</span>
              <textarea
                value={agentMessage}
                onChange={(e) => setAgentMessage(e.target.value)}
                placeholder="Example: Increase value tilt and cap process_limit to 200."
                rows={3}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", color: OPS_TEXT, resize: "vertical" }}
              />
            </label>
            <div>
              <button
                disabled={!!busy}
                onClick={() => void sendAgentMessage()}
                style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
              >
                {busy === "agent-message" ? "Sending..." : "Append Message"}
              </button>
            </div>
          </div>

          <div style={{ fontSize: 12, color: OPS_TEXT, lineHeight: 1.6 }}>
            <div><strong>Loaded session:</strong> {agentSession?.session_id || "-"}</div>
            <div><strong>Latest artifact:</strong> {agentArtifact?.artifact_id || "-"}</div>
            <div><strong>Version:</strong> {agentArtifact?.version ?? "-"}</div>
            <div><strong>Status:</strong> {agentArtifact?.status || "-"}</div>
            <div><strong>Steps:</strong> {Array.isArray(agentArtifact?.plan?.steps) ? agentArtifact.plan.steps.join(" -> ") : "-"}</div>
            <div><strong>Top N:</strong> {agentArtifact?.plan?.top_n ?? "-"}</div>
            <div><strong>Process limit:</strong> {agentArtifact?.plan?.process_limit ?? "-"}</div>
            <div><strong>Doc limit:</strong> {agentArtifact?.plan?.doc_limit ?? "-"}</div>
            <div style={{ marginTop: 6 }}>
              <strong>Summary:</strong> {agentArtifact?.summary || "-"}
            </div>
          </div>
        </div>

        <div style={{ marginTop: 10, overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12, color: OPS_TEXT }}>
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                <th style={{ padding: "6px 4px" }}>Artifact</th>
                <th style={{ padding: "6px 4px" }}>Version</th>
                <th style={{ padding: "6px 4px" }}>Updated</th>
                <th style={{ padding: "6px 4px" }}>Status</th>
                <th style={{ padding: "6px 4px" }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {agentArtifacts.slice(0, 20).map((a) => (
                <tr key={String(a?.artifact_id)} style={{ borderBottom: "1px solid #f4f4f5" }}>
                  <td style={{ padding: "7px 4px", fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace" }}>
                    {String(a?.artifact_id || "").slice(0, 12)}...
                  </td>
                  <td style={{ padding: "7px 4px" }}>{a?.version ?? "-"}</td>
                  <td style={{ padding: "7px 4px" }}>{fmtTs(a?.updated_at)}</td>
                  <td style={{ padding: "7px 4px" }}>{a?.status || "-"}</td>
                  <td style={{ padding: "7px 4px" }}>
                    <button
                      disabled={!!busy}
                      onClick={() => {
                        setAgentArtifact(a);
                        setAgentArtifactId(String(a?.artifact_id || ""));
                      }}
                      style={{ padding: "5px 8px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
                    >
                      Use
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="opsSplit" style={{ marginTop: 12 }}>
        <div className="opsPanel" ref={runQueueRef}>
          <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Run queue and incidents</div>
          {latestFailure ? (
            <div style={{ marginTop: 8, padding: 10, borderRadius: 8, border: "1px solid #fecaca", background: "#fff1f2", color: "#9f1239", fontSize: 13 }}>
              Latest failure: <strong>{latestFailure.job_name}</strong> - {latestFailure.last_error || "unknown error"}
            </div>
          ) : null}
          <div style={{ marginTop: 10, overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13, color: OPS_TEXT }}>
              <thead>
                <tr style={{ textAlign: "left", borderBottom: "1px solid #e4e4e7", color: OPS_SUBTLE }}>
                  <th style={{ padding: "6px 4px" }}>Run ID</th>
                  <th style={{ padding: "6px 4px" }}>Job</th>
                  <th style={{ padding: "6px 4px" }}>Status</th>
                  <th style={{ padding: "6px 4px" }}>Attempts</th>
                  <th style={{ padding: "6px 4px" }}>Updated</th>
                  <th style={{ padding: "6px 4px" }}>Error</th>
                  <th style={{ padding: "6px 4px" }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {runs.slice(0, 25).map((r) => (
                  <tr
                    id={`ops-run-${r.run_id}`}
                    key={r.run_id}
                    style={{
                      borderBottom: "1px solid #f4f4f5",
                      background: focusedRunId === r.run_id ? "rgba(37,99,235,0.12)" : "transparent",
                      transition: "background-color 240ms ease",
                    }}
                  >
                    <td style={{ padding: "7px 4px", fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace" }}>
                      {String(r.run_id || "").slice(0, 8)}...
                    </td>
                    <td style={{ padding: "7px 4px" }}>{r.job_name}</td>
                    <td style={{ padding: "7px 4px" }}>{r.status}</td>
                    <td style={{ padding: "7px 4px" }}>{r.attempt_count}/{r.max_attempts}</td>
                    <td style={{ padding: "7px 4px" }}>{fmtTs(r.updated_at)}</td>
                    <td style={{ padding: "7px 4px", maxWidth: 280, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={r.last_error || ""}>
                      {r.last_error || "-"}
                    </td>
                    <td style={{ padding: "7px 4px" }}>
                      {r.status === "error" ? (
                        <button
                          disabled={!!busy}
                          onClick={() => runAction(`Retry ${String(r.run_id).slice(0, 8)}`, () => opsRetryRun(r.run_id))}
                          style={{ padding: "6px 8px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
                        >
                          Retry
                        </button>
                      ) : (
                        "-"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="opsPanel">
          <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Data quality and readiness</div>
          <div style={{ marginTop: 10, fontSize: 13, lineHeight: 1.6, color: OPS_TEXT }}>
            <div><strong>Pipeline:</strong> discovery={summary?.pipeline?.discovery || "-"}, screen={summary?.pipeline?.screener || "-"}, filings={summary?.pipeline?.docloader || "-"}, analyst={summary?.pipeline?.analyst || "-"}</div>
            <div><strong>Stale mins:</strong> screener={opsCfg?.stale_screener_minutes ?? "-"}, filings={opsCfg?.stale_docloader_minutes ?? "-"}</div>
            <div><strong>Timeout mins:</strong> global={opsCfg?.durable_global_timeout_minutes ?? "-"}, filings={opsCfg?.durable_docloader_timeout_minutes ?? "-"}, analyst={opsCfg?.durable_analyst_pipeline_timeout_minutes ?? "-"}</div>
            <div><strong>Filings ingestion:</strong> {summary?.pipeline?.filings_ingestion || "-"} ({summary?.pipeline?.filings_status || "-"})</div>
            <div><strong>Analyst DQ:</strong> {summary?.quality_checks?.analyst_data_quality?.label || "-"} · {summary?.quality_checks?.analyst_data_quality?.freshness || "-"}</div>
            <div><strong>Analyst changes:</strong> {summary?.quality_checks?.analyst_changes_count ?? "-"}</div>
            <div><strong>Failed runs (recent):</strong> {summary?.quality_checks?.failed_runs_recent ?? "-"}</div>
            <div><strong>Screener rows:</strong> {summary?.screener_meta?.rows_written ?? "-"}</div>
            <div><strong>Docs symbols:</strong> {summary?.docloader_meta?.coverage_docs?.symbols_with_docs ?? "-"}</div>
            <div><strong>Facts symbols:</strong> {summary?.docloader_meta?.coverage_facts?.symbols_with_facts ?? "-"}</div>
          </div>
          <div style={{ marginTop: 10, fontSize: 12, color: OPS_MUTED }}>
            <strong>Sources:</strong>
            <div style={{ marginTop: 4 }}>Discovery/Screen: {(summary?.data_sources?.discovery_screener || []).join(", ") || "-"}</div>
            <div>Filings: {(summary?.data_sources?.docloader || []).join(", ") || "-"}</div>
            <div>Market price: {(summary?.data_sources?.market_price || []).join(", ") || "-"}</div>
          </div>
        </div>
      </section>
    </main>
  );
}
