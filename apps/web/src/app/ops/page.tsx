"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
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

const OPS_FONT = '"Manrope","IBM Plex Sans","Segoe UI",sans-serif';
const OPS_TEXT = "#111827";
const OPS_MUTED = "#4b5563";
const OPS_SUBTLE = "#6b7280";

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

function toneStyle(t: Tone): CSSProperties {
  if (t === "ok") return { background: "#e7f8ef", color: "#0f7a42", border: "1px solid #b7ebcc" };
  if (t === "warn") return { background: "#fff7e6", color: "#9a6700", border: "1px solid #ffe0a3" };
  if (t === "bad") return { background: "#fff1f0", color: "#b42318", border: "1px solid #ffccc7" };
  return { background: "#f4f4f5", color: "#3f3f46", border: "1px solid #e4e4e7" };
}

function Pill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return (
    <span
      style={{
        ...toneStyle(tone),
        fontSize: 12,
        lineHeight: 1,
        fontWeight: 700,
        borderRadius: 999,
        padding: "6px 10px",
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
      }}
    >
      {label}
    </span>
  );
}

function LabeledInput(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  width?: number | string;
}) {
  return (
    <label style={{ display: "flex", flexDirection: "column", gap: 6, minWidth: 0 }}>
      <span style={{ fontSize: 12, color: OPS_SUBTLE, fontWeight: 700 }}>{props.label}</span>
      <input
        value={props.value}
        onChange={(e) => props.onChange(e.target.value)}
        placeholder={props.placeholder}
        style={{
          width: props.width,
          padding: "8px 10px",
          borderRadius: 8,
          border: "1px solid #d4d4d8",
          color: OPS_TEXT,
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
    <div
      style={{
        border: "1px solid #e4e4e7",
        borderRadius: 12,
        padding: 14,
        background: "#fff",
        minHeight: 176,
        color: OPS_TEXT,
        fontFamily: OPS_FONT,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "flex-start" }}>
        <div>
          <div style={{ fontSize: 15, fontWeight: 800, color: OPS_TEXT }}>{props.title}</div>
          <div style={{ fontSize: 12, color: OPS_MUTED, marginTop: 4 }}>{props.subtitle}</div>
        </div>
        <Pill label={props.statusLabel} tone={props.tone} />
      </div>
      <div style={{ marginTop: 10, fontSize: 12, color: OPS_MUTED }}>
        Last run: <span style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace" }}>{fmtTs(props.lastRun)}</span>
      </div>
      {props.details ? <div style={{ marginTop: 10, fontSize: 12, color: OPS_TEXT }}>{props.details}</div> : null}
      {props.actions ? <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>{props.actions}</div> : null}
    </div>
  );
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
    <div style={{ border: "1px solid #e4e4e7", borderRadius: 10, padding: 10 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: OPS_TEXT }}>{props.title}</div>
        <div style={{ fontSize: 12, color: OPS_SUBTLE }}>{latestLabel}</div>
      </div>
      <div style={{ marginTop: 6 }}>
        <svg width={width} height={height} role="img" aria-label={props.title}>
          <rect x={0} y={0} width={width} height={height} fill="#fafafa" rx={8} ry={8} />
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
      <div style={{ fontSize: 11, color: OPS_SUBTLE }}>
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
  const refreshInFlight = useRef(false);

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
  const factoryMetrics = summary?.factory_metrics || {};
  const healthMetrics = factoryMetrics?.health || {};
  const coverageMetrics = factoryMetrics?.coverage || {};
  const qualityMetrics = factoryMetrics?.quality || {};
  const evalMetrics = factoryMetrics?.evals || {};
  const screeningCoverage = coverageMetrics?.screening || {};
  const analysisCoverage = coverageMetrics?.analysis || {};
  const availabilityMetrics = qualityMetrics?.availability || {};
  const dqMetrics = qualityMetrics?.data_quality || {};
  const trendMetrics = factoryMetrics?.trends || {};
  const screeningTrend = trendMetrics?.screening_eligible_pct || [];
  const readinessTrend = trendMetrics?.analysis_readiness_pct || [];
  const evalTrendRec = trendMetrics?.eval_pass_rate?.recommendation || [];
  const evalTrendCal = trendMetrics?.eval_pass_rate?.calibration || [];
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
    <main
      style={{
        maxWidth: 1400,
        margin: "24px auto",
        padding: "20px 16px 24px",
        fontFamily: OPS_FONT,
        color: OPS_TEXT,
        background: "#f8fafc",
        border: "1px solid #e5e7eb",
        borderRadius: 16,
        boxShadow: "0 8px 30px rgba(15, 23, 42, 0.12)",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start", flexWrap: "wrap" }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: '"Space Grotesk","Manrope","Segoe UI",sans-serif', letterSpacing: "0.01em", color: OPS_TEXT }}>
            Ops Monitoring &amp; Control Panel
          </h1>
          <p style={{ opacity: 0.95, marginTop: 8, marginBottom: 0, color: OPS_MUTED, fontSize: 15 }}>
            Internal shared-services controls. Discovery and Filings are intentionally managed here, not in the end-user workspace.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <label style={{ fontSize: 12, color: OPS_SUBTLE, fontWeight: 600 }}>Region</label>
          <select
            value={region}
            onChange={(e) => setRegion((e.target.value as "us" | "india") || "us")}
            style={{ padding: "8px 10px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff" }}
          >
            <option value="us">US</option>
            <option value="india">India</option>
          </select>
          <button
            onClick={() => void refresh(true)}
            disabled={!!busy}
            style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid #d4d4d8", background: "#fff", cursor: "pointer" }}
          >
            {refreshing ? "Refreshing..." : "Refresh Status"}
          </button>
        </div>
      </div>

      <div style={{ marginTop: 6, fontSize: 12, color: OPS_SUBTLE }}>
        Last refreshed: {lastRefreshedAt ? fmtTs(lastRefreshedAt) : "-"}
      </div>

      <div style={{ marginTop: 14, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <Pill label={`API ${apiHealth === "ok" ? "Healthy" : apiHealth === "down" ? "Down" : "Unknown"}`} tone={apiHealth === "ok" ? "ok" : apiHealth === "down" ? "bad" : "warn"} />
        <Pill label={`Running: ${running}`} tone={running > 0 ? "warn" : "neutral"} />
        <Pill label={`Failed: ${failed}`} tone={failed > 0 ? "bad" : "neutral"} />
        <Pill label={`Retryable: ${retryable}`} tone={retryable > 0 ? "warn" : "neutral"} />
        <Pill label={`Filings ingestion: ${docIngestEnabled ? "ON" : "OFF"}`} tone={docIngestEnabled ? "ok" : "warn"} />
      </div>

      {err ? (
        <div style={{ color: "#b42318", marginTop: 12, background: "#fff1f0", border: "1px solid #ffccc7", borderRadius: 8, padding: "8px 10px" }}>
          {err}
        </div>
      ) : null}
      {opMsg ? <div style={{ marginTop: 12, color: "#1d4ed8" }}>{opMsg}</div> : null}

      <section style={{ marginTop: 16, border: "1px solid #e4e4e7", borderRadius: 12, padding: 14, background: "#fff" }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Research Factory Metrics</div>
        <div style={{ marginTop: 6, color: OPS_MUTED, fontSize: 13 }}>
          Tenant-safe operational view for health, coverage, quality, and evaluation gates.
        </div>
        <div style={{ marginTop: 12, display: "grid", gridTemplateColumns: "repeat(2, minmax(320px, 1fr))", gap: 12 }}>
          <div style={{ border: "1px solid #e4e4e7", borderRadius: 10, padding: 12 }}>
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
            <div style={{ marginTop: 8, fontSize: 12, lineHeight: 1.7, color: OPS_TEXT }}>
              <div><strong>Validation:</strong> {healthMetrics?.production_validation_passed ? "pass" : "fail"} · blockers {healthMetrics?.validation_blockers ?? "-"}</div>
              <div><strong>Recent failed runs:</strong> {healthMetrics?.recent_failed_runs ?? "-"}</div>
              <div><strong>Phase-1 freshness:</strong> missing {healthMetrics?.phase1_source_freshness?.missing_sources ?? "-"}, stale {healthMetrics?.phase1_source_freshness?.stale_sources ?? "-"}, error {healthMetrics?.phase1_source_freshness?.errored_sources ?? "-"}</div>
              <div><strong>Latest sources tracked:</strong> {healthMetrics?.sources_latest_count ?? "-"}</div>
              <div><strong>Avg source freshness score:</strong> {fmtNum(healthMetrics?.source_freshness_score_avg)}</div>
            </div>
          </div>

          <div style={{ border: "1px solid #e4e4e7", borderRadius: 10, padding: 12 }}>
            <div style={{ fontSize: 14, fontWeight: 800 }}>Coverage Funnel</div>
            <div style={{ marginTop: 8, fontSize: 12, lineHeight: 1.7, color: OPS_TEXT }}>
              <div><strong>Screened:</strong> {screeningCoverage?.screened_total ?? "-"}</div>
              <div><strong>Eligible:</strong> {screeningCoverage?.eligible_total ?? "-"} ({fmtPct(screeningCoverage?.eligible_pct)})</div>
              <div><strong>Analysed:</strong> {analysisCoverage?.research_total ?? "-"}</div>
              <div><strong>Ready:</strong> {analysisCoverage?.ready_total ?? "-"} ({fmtPct(analysisCoverage?.ready_pct)})</div>
              <div><strong>Ranked:</strong> {analysisCoverage?.ranked_total ?? "-"} ({fmtPct(analysisCoverage?.ranked_pct_of_research)})</div>
            </div>
            <div style={{ marginTop: 6, fontSize: 12, color: OPS_MUTED }}>
              Top readiness blockers: {(analysisCoverage?.not_ready_reasons_top || []).slice(0, 3).map((r: any) => `${r?.key || "unknown"} (${r?.count ?? 0})`).join(", ") || "-"}
            </div>
          </div>

          <div style={{ border: "1px solid #e4e4e7", borderRadius: 10, padding: 12 }}>
            <div style={{ fontSize: 14, fontWeight: 800 }}>Data Availability &amp; Quality</div>
            <div style={{ marginTop: 8, fontSize: 12, lineHeight: 1.7, color: OPS_TEXT }}>
              <div><strong>Price available:</strong> {fmtPct(availabilityMetrics?.price_available_pct)}</div>
              <div><strong>Target range available:</strong> {fmtPct(availabilityMetrics?.target_range_available_pct)}</div>
              <div><strong>Revenue/Profit/FCF facts:</strong> {fmtPct(availabilityMetrics?.revenue_points_pct)} / {fmtPct(availabilityMetrics?.profit_points_pct)} / {fmtPct(availabilityMetrics?.fcf_points_pct)}</div>
              <div><strong>Provider errors:</strong> {fmtPct(availabilityMetrics?.provider_error_rows_pct)}</div>
              <div><strong>Price stale &gt;48h:</strong> {fmtPct(availabilityMetrics?.stale_price_rows_48h_pct)}</div>
              <div><strong>DQ score avg (p50):</strong> {fmtNum(dqMetrics?.score_avg)} ({fmtNum(dqMetrics?.score_p50)})</div>
            </div>
          </div>

          <div style={{ border: "1px solid #e4e4e7", borderRadius: 10, padding: 12 }}>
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
                        <td style={{ padding: "6px 4px" }}>{fmtPct((card.payload?.hit_rate ?? 0) * 100, 2)}</td>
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
          </div>
        </div>
        <div style={{ marginTop: 12, display: "grid", gridTemplateColumns: "repeat(4, minmax(220px, 1fr))", gap: 10 }}>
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
        <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(320px, 1fr))", gap: 12 }}>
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

      <section style={{ border: "1px solid #e4e4e7", borderRadius: 12, padding: 14, marginTop: 12, background: "#fff" }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Runtime controls</div>
        <div style={{ marginTop: 8, color: OPS_MUTED, fontSize: 13 }}>
          Owner controls for stale-state detection and durable timeout policy (minutes). Blank means unset.
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(5, minmax(140px, 1fr))", gap: 10, marginTop: 10 }}>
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

      <section style={{ border: "1px solid #e4e4e7", borderRadius: 12, padding: 14, marginTop: 12, background: "#fff" }}>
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

      <section style={{ border: "1px solid #e4e4e7", borderRadius: 12, padding: 14, marginTop: 12, background: "#fff" }}>
        <div style={{ fontSize: 16, fontWeight: 800, color: OPS_TEXT }}>Analyst Agent (Service Scope)</div>
        <div style={{ marginTop: 6, color: OPS_MUTED, fontSize: 13 }}>
          Create a session, iteratively refine objective, generate versioned artifacts, and run the agent pipeline.
        </div>

        <div style={{ marginTop: 10, display: "grid", gridTemplateColumns: "1.3fr 1fr", gap: 10 }}>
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

        <div style={{ marginTop: 10, display: "grid", gridTemplateColumns: "1.3fr 1fr", gap: 10 }}>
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

      <section style={{ marginTop: 12, display: "grid", gridTemplateColumns: "1.2fr 1fr", gap: 12 }}>
        <div style={{ border: "1px solid #e4e4e7", borderRadius: 12, padding: 14, background: "#fff" }}>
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
                  <tr key={r.run_id} style={{ borderBottom: "1px solid #f4f4f5" }}>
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

        <div style={{ border: "1px solid #e4e4e7", borderRadius: 12, padding: 14, background: "#fff" }}>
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
