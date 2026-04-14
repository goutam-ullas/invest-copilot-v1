"use client";

import "@/app/app.css";
import { useEffect, useRef, useState, useCallback } from "react";
import {
  opsEvalBenchmarks,
  opsEvalHolistic,
  opsEvalSuiteCategories,
  opsEvalSuiteRunCategory,
  opsEvalSuiteRunAll,
  opsEvalDataReadiness,
  opsEvalPredictiveAccuracy,
  opsEvalFillGaps,
} from "@/lib/client";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

type TestResult = {
  name: string;
  description?: string;
  class?: string;
  file?: string;
  status: "passed" | "failed" | "error" | "skipped";
  error: string | null;
  duration_ms: number;
};

type FileGroup = {
  name: string;
  tests: TestResult[];
  passed: number;
  failed: number;
};

type CategoryMeta = {
  id: string;
  title: string;
  icon: string;
  kind?: "eval" | "test";
  description: string;
  file_count: number;
  requires_api_key?: boolean;
};

type CategoryResult = {
  ok: boolean;
  category: CategoryMeta;
  tests: TestResult[];
  files: FileGroup[];
  summary: {
    total: number;
    passed: number;
    failed: number;
    errors: number;
    skipped: number;
    pass_rate: number;
  };
  duration_s: number;
  skipped_reason?: string;
  stdout_tail?: string;
  cached?: boolean;
  cached_at?: string;
};

type BenchmarkTestResult = {
  name: string;
  description: string;
  status: "passed" | "failed" | "error";
  error: string | null;
  duration_ms: number;
};

type BenchmarkCategory = {
  id: string;
  category: string;
  title: string;
  description: string;
  external_source: string;
  what_it_tests: string;
  metric_count: number;
  tests: BenchmarkTestResult[];
  passed: number;
  failed: number;
  total: number;
};

type BenchmarkReport = {
  ok: boolean;
  generated_at: string;
  duration_s: number;
  summary: {
    total_tests: number;
    passed: number;
    failed: number;
    pass_rate: number;
    categories: number;
    total_metrics_covered: number;
  };
  categories: BenchmarkCategory[];
};

type HolisticReport = {
  overall_score: number;
  launch_ready: boolean;
  gates: Record<string, any>;
  blockers: string[];
  dimensions: any[];
  top_improvements: any[];
};

type Tone = "ok" | "warn" | "bad" | "neutral";

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

function Pill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return <span className={`opsPill opsPill-${tone}`}>{label}</span>;
}

function ago(ts?: string | null): string {
  if (!ts) return "--";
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
    return "--";
  }
}

function rateTone(rate: number): Tone {
  if (rate >= 95) return "ok";
  if (rate >= 80) return "warn";
  return "bad";
}

function scoreTone(score: number): Tone {
  if (score >= 80) return "ok";
  if (score >= 60) return "warn";
  return "bad";
}

function toneColor(tone: Tone): string {
  if (tone === "ok") return "var(--tone-good)";
  if (tone === "warn") return "var(--tone-warn)";
  if (tone === "bad") return "var(--tone-bad)";
  return "var(--muted)";
}

type TabId = "overview" | "benchmarks" | "engines" | "analyst" | "portfolio" | "advisor" | "valuation" | "infra" | "evals" | "llm" | "output_sanity";

/* ------------------------------------------------------------------ */
/*  Main page                                                          */
/* ------------------------------------------------------------------ */

export default function EvalsPage() {
  const [activeTab, setActiveTab] = useState<TabId>("overview");
  const [categories, setCategories] = useState<CategoryMeta[]>([]);
  const [categoryResults, setCategoryResults] = useState<Record<string, CategoryResult>>({});
  const [benchmarks, setBenchmarks] = useState<BenchmarkReport | null>(null);
  const [holistic, setHolistic] = useState<HolisticReport | null>(null);
  const [dataReadiness, setDataReadiness] = useState<any>(null);
  const [predAccuracy, setPredAccuracy] = useState<any>(null);
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [runAllLoading, setRunAllLoading] = useState(false);
  const [lastRefresh, setLastRefresh] = useState<string | null>(null);
  const inflight = useRef<Set<string>>(new Set());

  // Load category metadata + data readiness on mount
  useEffect(() => {
    opsEvalSuiteCategories()
      .then((res: any) => {
        if (res.categories) setCategories(res.categories);
      })
      .catch(() => {});
    opsEvalHolistic(true)
      .then((res: any) => setHolistic(res))
      .catch(() => {});
    opsEvalDataReadiness()
      .then((res: any) => setDataReadiness(res))
      .catch(() => {});
    opsEvalPredictiveAccuracy()
      .then((res: any) => setPredAccuracy(res))
      .catch(() => {});
  }, []);

  const runCategory = useCallback(async (catId: string) => {
    if (inflight.current.has(catId)) return;
    inflight.current.add(catId);
    setLoading((prev) => ({ ...prev, [catId]: true }));
    try {
      const res = await opsEvalSuiteRunCategory(catId);
      setCategoryResults((prev) => ({ ...prev, [catId]: res as CategoryResult }));
      setLastRefresh(new Date().toISOString());
    } catch (e: any) {
      setCategoryResults((prev) => ({
        ...prev,
        [catId]: {
          ok: false,
          category: categories.find((c) => c.id === catId) || { id: catId, title: catId, icon: "?", description: "", file_count: 0 },
          tests: [],
          files: [],
          summary: { total: 0, passed: 0, failed: 0, errors: 0, skipped: 0, pass_rate: 0 },
          duration_s: 0,
          skipped_reason: e?.message || "Failed",
        } as CategoryResult,
      }));
    } finally {
      setLoading((prev) => ({ ...prev, [catId]: false }));
      inflight.current.delete(catId);
    }
  }, [categories]);

  const runBenchmarks = useCallback(async () => {
    if (inflight.current.has("_bench")) return;
    inflight.current.add("_bench");
    setLoading((prev) => ({ ...prev, _bench: true }));
    try {
      const res = await opsEvalBenchmarks();
      setBenchmarks(res as BenchmarkReport);
      setLastRefresh(new Date().toISOString());
    } catch {
    } finally {
      setLoading((prev) => ({ ...prev, _bench: false }));
      inflight.current.delete("_bench");
    }
  }, []);

  const runAll = useCallback(async () => {
    if (runAllLoading) return;
    setRunAllLoading(true);
    try {
      const res = await opsEvalSuiteRunAll();
      if (res.categories) {
        const map: Record<string, CategoryResult> = {};
        for (const cr of res.categories) {
          if (cr.category?.id) map[cr.category.id] = cr;
        }
        setCategoryResults((prev) => ({ ...prev, ...map }));
      }
      setLastRefresh(new Date().toISOString());
    } catch {
    } finally {
      setRunAllLoading(false);
    }
  }, [runAllLoading]);

  // Auto-run when switching to a tab that hasn't been loaded
  useEffect(() => {
    if (activeTab === "benchmarks" && !benchmarks && !loading._bench) {
      runBenchmarks();
    } else if (activeTab !== "overview" && activeTab !== "benchmarks") {
      if (!categoryResults[activeTab] && !loading[activeTab]) {
        runCategory(activeTab);
      }
    }
  }, [activeTab, benchmarks, categoryResults, loading, runBenchmarks, runCategory]);

  // Build tab list
  const tabs: { id: TabId; label: string; icon?: string; kind?: string }[] = [
    { id: "overview", label: "Overview", icon: "\u25a3" },
  ];
  if (categories.length > 0) {
    for (const cat of categories) {
      tabs.push({ id: cat.id as TabId, label: cat.title, icon: cat.icon, kind: cat.kind });
    }
  } else {
    // Fallback before categories load
    tabs.push(
      { id: "benchmarks", label: "Benchmarks", icon: "\u2295", kind: "eval" },
      { id: "llm", label: "LLM Evals", icon: "\u2604", kind: "eval" },
      { id: "engines", label: "Engines", icon: "\u2699", kind: "test" },
      { id: "analyst", label: "Analyst", icon: "\u2316", kind: "test" },
      { id: "portfolio", label: "Portfolio", icon: "\u25ce", kind: "test" },
      { id: "advisor", label: "Advisor", icon: "\u2637", kind: "test" },
      { id: "valuation", label: "Valuation", icon: "\u2261", kind: "test" },
      { id: "infra", label: "Infrastructure", icon: "\u2692", kind: "test" },
      { id: "evals", label: "Eval Framework", icon: "\u2713", kind: "test" },
    );
  }

  return (
    <div className="opsRoot" style={{ maxWidth: 1200 }}>
      {/* ===== HEADER ===== */}
      <div className="opsHeader" style={{ marginBottom: 16 }}>
        <div className="opsHeaderTitleWrap">
          <h1 className="opsTitle">Dawo Evals</h1>
          <p className="opsSubtitle">
            Full test suite dashboard — {categories.reduce((s, c) => s + c.file_count, 0) || "..."} test files across {categories.length || "..."} categories
          </p>
        </div>
        <div className="opsToolbar">
          {lastRefresh && <span className="opsToolbarLabel">{ago(lastRefresh)}</span>}
          <button className="btnSmall" onClick={runAll} disabled={runAllLoading} style={{ minWidth: 90 }}>
            {runAllLoading ? "Running..." : "Run All"}
          </button>
        </div>
      </div>

      {/* ===== TABS ===== */}
      <div className="evalsTabBar">
        {tabs.map((tab, i) => {
          const isActive = activeTab === tab.id;
          const result = categoryResults[tab.id];
          const hasFails = result && (result.summary.failed > 0 || result.summary.errors > 0);
          const benchFails = tab.id === "benchmarks" && benchmarks && benchmarks.summary.failed > 0;
          const hasResults = !!result || (tab.id === "benchmarks" && !!benchmarks);
          // Show separator between eval tabs and test tabs
          const prevTab = i > 0 ? tabs[i - 1] : null;
          const showSep = prevTab && prevTab.kind === "eval" && tab.kind === "test";
          return (
            <span key={tab.id} style={{ display: "contents" }}>
              {showSep && <span className="evalsTabSep" />}
              <button
                className={`evalsTab ${isActive ? "evalsTabActive" : ""}`}
                onClick={() => setActiveTab(tab.id)}
              >
                <span className="evalsTabIcon">{tab.icon}</span>
                <span className="evalsTabLabel">{tab.label}</span>
                {tab.kind && tab.id !== "overview" && (
                  <span
                    className="evalsTabKind"
                    style={{
                      color: tab.kind === "eval" ? "var(--tone-good)" : "var(--muted)",
                      fontSize: "0.6rem",
                      textTransform: "uppercase",
                      letterSpacing: "0.05em",
                    }}
                  >
                    {tab.kind === "eval" ? "Eval" : "Tests"}
                  </span>
                )}
                {hasResults && (
                  <span
                    className="evalsTabDot"
                    style={{ background: hasFails || benchFails ? "var(--tone-bad)" : "var(--tone-good)" }}
                  />
                )}
              </button>
            </span>
          );
        })}
      </div>

      {/* ===== TAB CONTENT ===== */}
      <div className="evalsTabContent">
        {activeTab === "overview" && (
          <OverviewTab
            categories={categories}
            categoryResults={categoryResults}
            benchmarks={benchmarks}
            holistic={holistic}
            dataReadiness={dataReadiness}
            predAccuracy={predAccuracy}
            loading={loading}
            runAllLoading={runAllLoading}
            onSelectTab={setActiveTab}
          />
        )}
        {activeTab === "benchmarks" && (
          <BenchmarksTab benchmarks={benchmarks} loading={!!loading._bench} onRun={runBenchmarks} />
        )}
        {activeTab !== "overview" && activeTab !== "benchmarks" && (
          <SuiteTab
            categoryId={activeTab}
            result={categoryResults[activeTab]}
            loading={!!loading[activeTab]}
            onRun={() => runCategory(activeTab)}
            meta={categories.find((c) => c.id === activeTab)}
          />
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Fill Gaps Button                                                   */
/* ------------------------------------------------------------------ */

function FillGapsButton({ onDone }: { onDone: () => void }) {
  const [filling, setFilling] = useState(false);
  const [result, setResult] = useState<any>(null);

  async function handleFill() {
    setFilling(true);
    setResult(null);
    try {
      const r = await opsEvalFillGaps();
      setResult(r);
      setTimeout(onDone, 3000);
    } catch (e: any) {
      setResult({ ok: false, error: e.message });
    } finally {
      setFilling(false);
    }
  }

  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <button className="btnSmall" onClick={handleFill} disabled={filling} style={{ fontSize: "0.72rem" }}>
        {filling ? "Filling..." : "Fill Gaps"}
      </button>
      {result && (
        <span style={{ fontSize: "0.7rem", color: result.ok ? "var(--tone-good)" : "var(--tone-bad)" }}>
          {result.ok
            ? `Sell-side: ${result.sell_side_ratings?.filled ?? 0}, Earnings: ${result.earnings_events?.calendar_refreshed ?? 0}, Strategy: ${result.strategy_eval_snapshots?.trades_recorded ?? 0}`
            : result.error || "Failed"}
        </span>
      )}
    </span>
  );
}

/* ------------------------------------------------------------------ */
/*  Overview Tab                                                       */
/* ------------------------------------------------------------------ */

function OverviewTab({
  categories,
  categoryResults,
  benchmarks,
  holistic,
  dataReadiness,
  predAccuracy,
  loading,
  runAllLoading,
  onSelectTab,
}: {
  categories: CategoryMeta[];
  categoryResults: Record<string, CategoryResult>;
  benchmarks: BenchmarkReport | null;
  holistic: HolisticReport | null;
  dataReadiness: any;
  predAccuracy: any;
  loading: Record<string, boolean>;
  runAllLoading: boolean;
  onSelectTab: (id: TabId) => void;
}) {
  const allResults = Object.values(categoryResults);
  const totalTests = allResults.reduce((s, r) => s + r.summary.total, 0) + (benchmarks?.summary.total_tests || 0);
  const totalPassed = allResults.reduce((s, r) => s + r.summary.passed, 0) + (benchmarks?.summary.passed || 0);
  const totalFailed = allResults.reduce((s, r) => s + r.summary.failed + r.summary.errors, 0) + (benchmarks?.summary.failed || 0);
  const totalDuration = allResults.reduce((s, r) => s + r.duration_s, 0) + (benchmarks?.duration_s || 0);
  const passRate = totalTests > 0 ? Math.round((totalPassed / totalTests) * 1000) / 10 : 0;
  const loadedCount = allResults.filter((r) => r.summary.total > 0).length + (benchmarks ? 1 : 0);

  return (
    <>
      {/* ═══ DATA READINESS DASHBOARD ═══ */}
      {dataReadiness?.ok && (
        <section className="opsPanel" style={{ marginBottom: 16, padding: 16 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
            <h2 className="opsSectionTitle" style={{ margin: 0 }}>Data Readiness</h2>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Pill
                label={`${dataReadiness.summary?.ready_evals ?? 0}/${dataReadiness.summary?.total_evals ?? 0} evals ready`}
                tone={dataReadiness.summary?.blocked_evals === 0 ? "ok" : "warn"}
              />
              {(dataReadiness.summary?.blocked_evals ?? 0) > 0 && (
                <FillGapsButton onDone={() => window.location.reload()} />
              )}
            </div>
          </div>

          {/* Rankings overview */}
          {dataReadiness.rankings_overview && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 8, marginBottom: 12 }}>
              <div style={{ background: "var(--bg-inset)", borderRadius: 6, padding: "8px 12px" }}>
                <div style={{ fontSize: "1.2rem", fontWeight: 700, color: "var(--text)" }}>{dataReadiness.rankings_overview.total?.toLocaleString()}</div>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>Total Rankings</div>
              </div>
              {Object.entries(dataReadiness.rankings_overview.by_view || {}).map(([view, count]: [string, any]) => (
                <div key={view} style={{ background: "var(--bg-inset)", borderRadius: 6, padding: "8px 12px" }}>
                  <div style={{ fontSize: "1.2rem", fontWeight: 700, color: view === "POSITIVE" ? "var(--tone-good)" : view === "NEGATIVE" ? "var(--tone-bad)" : "var(--muted)" }}>
                    {count?.toLocaleString()}
                  </div>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>{view}</div>
                </div>
              ))}
              <div style={{ background: "var(--bg-inset)", borderRadius: 6, padding: "8px 12px" }}>
                <div style={{ fontSize: "1.2rem", fontWeight: 700, color: "var(--text)" }}>{dataReadiness.rankings_overview.unique_symbols}</div>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>Unique Symbols</div>
              </div>
            </div>
          )}

          {/* Matured samples */}
          {dataReadiness.matured_samples && (
            <div style={{ marginBottom: 12 }}>
              <div style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)", marginBottom: 6 }}>Matured Samples</div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: 6 }}>
                {["30d", "60d", "90d", "180d"].map((horizon) => {
                  const bucket = dataReadiness.matured_samples[horizon] || {};
                  return (
                    <div key={horizon} style={{ background: "var(--bg-inset)", borderRadius: 6, padding: "6px 10px", fontSize: "0.78rem" }}>
                      <div style={{ fontWeight: 600, color: "var(--text)", marginBottom: 2 }}>{horizon}+</div>
                      <div style={{ color: "var(--muted)" }}>
                        All: {bucket.all ?? 0} &middot;
                        <span style={{ color: "var(--tone-good)" }}> +{bucket.POSITIVE ?? 0}</span> &middot;
                        <span style={{ color: "var(--tone-bad)" }}> -{bucket.NEGATIVE ?? 0}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Empty tables alert */}
          {dataReadiness.table_counts && (() => {
            const empty = Object.entries(dataReadiness.table_counts)
              .filter(([, v]: [string, any]) => v === 0 || v === -1);
            if (empty.length === 0) return null;
            return (
              <div style={{ background: "rgba(239,68,68,0.08)", border: "1px solid rgba(239,68,68,0.2)", borderRadius: 6, padding: "8px 12px", marginBottom: 12, fontSize: "0.8rem" }}>
                <strong style={{ color: "var(--tone-bad)" }}>Empty Tables:</strong>{" "}
                <span style={{ color: "var(--muted)" }}>
                  {empty.map(([t, v]) => `${t} (${v === -1 ? "missing" : "0 rows"})`).join(", ")}
                </span>
              </div>
            );
          })()}

          {/* Per-eval readiness */}
          {dataReadiness.eval_readiness && (
            <div>
              <div style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)", marginBottom: 6 }}>Eval Readiness</div>
              <div style={{ display: "grid", gap: 4 }}>
                {Object.entries(dataReadiness.eval_readiness).map(([evalName, info]: [string, any]) => (
                  <div key={evalName} style={{
                    display: "flex", alignItems: "center", gap: 8,
                    background: "var(--bg-inset)", borderRadius: 4, padding: "6px 10px", fontSize: "0.78rem",
                  }}>
                    <span style={{
                      width: 7, height: 7, borderRadius: "50%", flexShrink: 0,
                      background: info.ready ? "var(--tone-good)" : info.blocker?.includes("blocked") ? "var(--tone-bad)" : "var(--tone-warn)",
                    }} />
                    <span style={{ fontWeight: 600, color: "var(--text)", minWidth: 200 }}>{info.display}</span>
                    <span style={{ color: "var(--muted)", flex: 1 }}>
                      {info.ready ? `✓ ${info.current_samples} samples` : info.blocker}
                    </span>
                    {info.eta && !info.ready && (
                      <span style={{ color: "var(--muted)", fontSize: "0.72rem", whiteSpace: "nowrap" }}>{info.eta}</span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Scheduled job status */}
          {dataReadiness.scheduled_jobs?.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)", marginBottom: 6 }}>Recent Eval Runs (7d)</div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 4 }}>
                {dataReadiness.scheduled_jobs.slice(0, 12).map((job: any, i: number) => (
                  <div key={i} style={{ display: "flex", alignItems: "center", gap: 6, background: "var(--bg-inset)", borderRadius: 4, padding: "4px 8px", fontSize: "0.75rem" }}>
                    <span style={{
                      width: 6, height: 6, borderRadius: "50%",
                      background: job.status === "complete" ? "var(--tone-good)" : job.status === "failed" ? "var(--tone-bad)" : "var(--tone-warn)",
                    }} />
                    <span style={{ color: "var(--text)", fontWeight: 500 }}>{job.eval_type}</span>
                    <span style={{ color: "var(--muted)" }}>{job.runs_7d}x</span>
                    <span style={{ color: "var(--muted)", marginLeft: "auto" }}>{ago(job.last_run)}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* ═══ PREDICTIVE ACCURACY OVERVIEW ═══ */}
      {predAccuracy?.ok && !predAccuracy?.skipped && predAccuracy?.metrics && (
        <section className="opsPanel" style={{ marginBottom: 16, padding: 16 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
            <h2 className="opsSectionTitle" style={{ margin: 0 }}>Predictive Accuracy</h2>
            <Pill
              label={`${predAccuracy.metrics_ready ?? 0}/${predAccuracy.metrics_total ?? 0} metrics`}
              tone={(predAccuracy.metrics_ready ?? 0) > 3 ? "ok" : "warn"}
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
            {Object.entries(predAccuracy.metrics).map(([key, metric]: [string, any]) => (
              <div key={key} style={{ background: "var(--bg-inset)", borderRadius: 6, padding: "8px 12px" }}>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>{key.replace(/_/g, " ")}</div>
                <div style={{
                  fontSize: "1.1rem", fontWeight: 700,
                  color: metric.publishable ? "var(--tone-good)" : "var(--muted)",
                }}>
                  {metric.value != null ? (typeof metric.value === "number" ? metric.value.toFixed(3) : metric.value) : "Pending"}
                </div>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
                  {metric.publishable ? `✓ ${metric.sample_size ?? ""} samples` : "accumulating"}
                </div>
              </div>
            ))}
          </div>
          {predAccuracy.skipped_evals?.length > 0 && (
            <div style={{ marginTop: 8, fontSize: "0.75rem", color: "var(--muted)" }}>
              Skipped: {predAccuracy.skipped_evals.join(", ")}
            </div>
          )}
        </section>
      )}

      {/* Summary cards */}
      <div className="evalsGrid4" style={{ marginBottom: 16 }}>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue" style={{ color: totalTests > 0 ? toneColor(rateTone(passRate)) : "var(--muted)" }}>
            {totalTests > 0 ? `${passRate}%` : "--"}
          </div>
          <div className="evalsMetricLabel">Pass Rate</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">
            {totalTests > 0 ? (
              <>
                <span style={{ color: "var(--tone-good)" }}>{totalPassed}</span>
                {totalFailed > 0 && (
                  <span style={{ color: "var(--tone-bad)", marginLeft: 6, fontSize: "1.1rem" }}>/ {totalFailed} failed</span>
                )}
              </>
            ) : "--"}
          </div>
          <div className="evalsMetricLabel">Tests ({totalTests || "..."} total)</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">{loadedCount}/{categories.length + 1}</div>
          <div className="evalsMetricLabel">Categories Loaded</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">{totalDuration > 0 ? `${totalDuration.toFixed(1)}s` : "--"}</div>
          <div className="evalsMetricLabel">Total Duration</div>
        </div>
      </div>

      {/* Holistic health */}
      {holistic && (
        <section className="opsPanel" style={{ marginBottom: 16 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
            <h2 className="opsSectionTitle" style={{ margin: 0 }}>System Health (Holistic)</h2>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Pill label={holistic.launch_ready ? "Launch Ready" : "Not Ready"} tone={holistic.launch_ready ? "ok" : "bad"} />
              <span style={{ fontSize: "1.3rem", fontWeight: 700, color: toneColor(scoreTone(holistic.overall_score)) }}>
                {holistic.overall_score}/100
              </span>
            </div>
          </div>
          <div className="evalsGateGrid">
            {Object.entries(holistic.gates || {}).map(([gate, info]) => {
              const passed = typeof info === "object" ? info?.passed : info;
              return (
                <div key={gate} className="evalsGateItem">
                  <span className={`evalsGateDot ${passed ? "evalsGateDotOk" : "evalsGateDotBad"}`} />
                  <span className="evalsGateLabel">{gate}</span>
                  <Pill label={passed ? "Pass" : "Fail"} tone={passed ? "ok" : "bad"} />
                </div>
              );
            })}
          </div>
          {holistic.blockers.length > 0 && (
            <div style={{ marginTop: 10, fontSize: "0.82rem", color: "var(--tone-bad)" }}>
              <strong>Blockers:</strong> {holistic.blockers.join("; ")}
            </div>
          )}
        </section>
      )}

      {/* Quality Evals */}
      <h2 className="opsSectionTitle" style={{ marginBottom: 12 }}>
        Quality Evals
        <span style={{ fontSize: "0.7rem", color: "var(--muted)", fontWeight: 400, marginLeft: 8 }}>Output correctness validated against external references</span>
      </h2>
      <div className="evalsCategoryGrid" style={{ marginBottom: 20 }}>
        {/* Benchmarks card */}
        <div className="opsPanel evalsCategoryGridCard" onClick={() => onSelectTab("benchmarks")}>
          <div className="evalsCategoryGridIcon">{"\u2295"}</div>
          <div className="evalsCategoryGridTitle">External Benchmarks</div>
          <div className="evalsCategoryGridDesc">Academic reference validation</div>
          {benchmarks ? (
            <div className="evalsCategoryGridStats">
              <Pill label={`${benchmarks.summary.passed}/${benchmarks.summary.total_tests}`} tone={benchmarks.summary.failed === 0 ? "ok" : "bad"} />
              <span className="evalsCategoryGridDuration">{benchmarks.duration_s}s</span>
            </div>
          ) : (
            <div className="evalsCategoryGridStats"><span className="evalsCategoryGridPending">Not run</span></div>
          )}
        </div>

        {/* Other eval-kind categories */}
        {categories.filter((c) => c.kind === "eval" && c.id !== "benchmarks").map((cat) => {
          const result = categoryResults[cat.id];
          const isLoading = loading[cat.id];
          return (
            <div key={cat.id} className="opsPanel evalsCategoryGridCard" onClick={() => onSelectTab(cat.id as TabId)}>
              <div className="evalsCategoryGridIcon">{cat.icon}</div>
              <div className="evalsCategoryGridTitle">{cat.title}</div>
              <div className="evalsCategoryGridDesc">{cat.file_count} test files</div>
              {isLoading ? (
                <div className="evalsCategoryGridStats"><span className="evalsCategoryGridPending">Running...</span></div>
              ) : result ? (
                <div className="evalsCategoryGridStats">
                  <Pill label={`${result.summary.passed}/${result.summary.total}`} tone={result.summary.failed + result.summary.errors === 0 ? "ok" : "bad"} />
                  <span className="evalsCategoryGridDuration">{result.duration_s}s</span>
                </div>
              ) : (
                <div className="evalsCategoryGridStats">
                  <span className="evalsCategoryGridPending">{cat.requires_api_key ? "Needs API key" : "Not run"}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Unit Test Suites */}
      <h2 className="opsSectionTitle" style={{ marginBottom: 12 }}>
        Unit Test Suites
        <span style={{ fontSize: "0.7rem", color: "var(--muted)", fontWeight: 400, marginLeft: 8 }}>Code correctness and regression tests</span>
      </h2>
      <div className="evalsCategoryGrid">
        {categories.filter((c) => c.kind !== "eval").map((cat) => {
          const result = categoryResults[cat.id];
          const isLoading = loading[cat.id];
          return (
            <div key={cat.id} className="opsPanel evalsCategoryGridCard" onClick={() => onSelectTab(cat.id as TabId)}>
              <div className="evalsCategoryGridIcon">{cat.icon}</div>
              <div className="evalsCategoryGridTitle">{cat.title}</div>
              <div className="evalsCategoryGridDesc">{cat.file_count} test files</div>
              {isLoading ? (
                <div className="evalsCategoryGridStats"><span className="evalsCategoryGridPending">Running...</span></div>
              ) : result ? (
                <div className="evalsCategoryGridStats">
                  <Pill label={`${result.summary.passed}/${result.summary.total}`} tone={result.summary.failed + result.summary.errors === 0 ? "ok" : "bad"} />
                  <span className="evalsCategoryGridDuration">{result.duration_s}s</span>
                </div>
              ) : (
                <div className="evalsCategoryGridStats">
                  <span className="evalsCategoryGridPending">{cat.requires_api_key ? "Needs API key" : "Not run"}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {loadedCount === 0 && !runAllLoading && (
        <div style={{ textAlign: "center", padding: 30, color: "var(--muted)" }}>
          Click a category above to run its tests, or use <strong>Run All</strong> to execute the full suite.
        </div>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ */
/*  Benchmarks Tab (external references)                               */
/* ------------------------------------------------------------------ */

function BenchmarksTab({
  benchmarks,
  loading,
  onRun,
}: {
  benchmarks: BenchmarkReport | null;
  loading: boolean;
  onRun: () => void;
}) {
  const [expandedCats, setExpandedCats] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState<"all" | "passed" | "failed">("all");

  function toggleCategory(id: string) {
    setExpandedCats((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (loading && !benchmarks) {
    return <div style={{ textAlign: "center", padding: 40, color: "var(--muted)" }}>Running benchmark tests...</div>;
  }
  if (!benchmarks) {
    return <div style={{ textAlign: "center", padding: 40 }}><button className="btnSmall" onClick={onRun}>Run External Benchmarks</button></div>;
  }

  const filteredCategories = benchmarks.categories.filter((cat) => {
    if (filter === "passed") return cat.failed === 0;
    if (filter === "failed") return cat.failed > 0;
    return true;
  });

  return (
    <>
      <div className="evalsGrid4" style={{ marginBottom: 16 }}>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue" style={{ color: toneColor(rateTone(benchmarks.summary.pass_rate)) }}>{benchmarks.summary.pass_rate}%</div>
          <div className="evalsMetricLabel">Pass Rate</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">
            <span style={{ color: "var(--tone-good)" }}>{benchmarks.summary.passed}</span>
            {benchmarks.summary.failed > 0 && <span style={{ color: "var(--tone-bad)", marginLeft: 6 }}>/ {benchmarks.summary.failed} failed</span>}
          </div>
          <div className="evalsMetricLabel">Tests ({benchmarks.summary.total_tests} total)</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">{benchmarks.summary.total_metrics_covered}</div>
          <div className="evalsMetricLabel">Metrics Covered</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">{benchmarks.duration_s}s</div>
          <div className="evalsMetricLabel">Duration</div>
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
        <h2 className="opsSectionTitle" style={{ margin: 0, flex: 1 }}>Benchmark Categories ({benchmarks.summary.categories})</h2>
        <div style={{ display: "flex", gap: 4 }}>
          {(["all", "passed", "failed"] as const).map((f) => (
            <button key={f} className={`btnSmall ${filter === f ? "btnSmallActive" : ""}`} onClick={() => setFilter(f)} style={{ textTransform: "capitalize" }}>{f}</button>
          ))}
        </div>
        <button className="btnSmall" onClick={() => setExpandedCats(new Set(benchmarks.categories.map((c) => c.id)))}>Expand All</button>
        <button className="btnSmall" onClick={() => setExpandedCats(new Set())}>Collapse</button>
        <button className="btnSmall" onClick={onRun} disabled={loading}>{loading ? "Running..." : "Re-run"}</button>
      </div>

      <div className="evalsCategoryList">
        {filteredCategories.map((cat) => {
          const expanded = expandedCats.has(cat.id);
          return (
            <div key={cat.id} className="opsPanel evalsCategoryCard">
              <div className="evalsCategoryHeader" onClick={() => toggleCategory(cat.id)}>
                <div className="evalsCategoryLeft">
                  <div>
                    <div className="evalsCategoryTitle">{cat.title}</div>
                    <div className="evalsCategorySubtitle">{cat.category}</div>
                  </div>
                </div>
                <div className="evalsCategoryRight">
                  <Pill label={`${cat.passed}/${cat.total}`} tone={cat.failed === 0 ? "ok" : "bad"} />
                  <span className="evalsCategoryMetrics">{cat.metric_count} metric{cat.metric_count !== 1 ? "s" : ""}</span>
                  <span className="evalsCategoryChevron">{expanded ? "\u25b4" : "\u25be"}</span>
                </div>
              </div>
              {expanded && (
                <div className="evalsCategoryBody">
                  <div className="evalsCategoryDesc">{cat.description}</div>
                  <div className="evalsCategorySource"><strong>External Reference:</strong> {cat.external_source}</div>
                  <div className="evalsCategoryWhat"><strong>Validates:</strong> {cat.what_it_tests}</div>
                  <div className="evalsTestList">
                    {cat.tests.map((t) => (
                      <div key={t.name} className="evalsTestRow">
                        <span className={`evalsTestDot evalsTestDot-${t.status}`} />
                        <div className="evalsTestInfo">
                          <span className="evalsTestName">{t.name.replace(/_/g, " ")}</span>
                          <span className="evalsTestDesc">{t.description}</span>
                        </div>
                        <div className="evalsTestMeta">
                          <Pill label={t.status} tone={t.status === "passed" ? "ok" : t.status === "failed" ? "bad" : "warn"} />
                          <span className="evalsTestDuration">{t.duration_ms}ms</span>
                        </div>
                      </div>
                    ))}
                  </div>
                  {cat.tests.filter((t) => t.error).length > 0 && (
                    <div className="evalsErrors">
                      {cat.tests.filter((t) => t.error).map((t) => (
                        <div key={t.name} className="evalsErrorRow"><strong>{t.name}:</strong> {t.error}</div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <section className="opsPanel" style={{ marginTop: 16 }}>
        <h2 className="opsSectionTitle">External Benchmark Sources</h2>
        <div className="evalsSourceTable">
          <div className="evalsSourceHeader"><span>Category</span><span>Reference Source</span><span>Score</span></div>
          {benchmarks.categories.map((cat) => (
            <div key={cat.id} className="evalsSourceRow">
              <span className="evalsSourceCat">{cat.title}</span>
              <span className="evalsSourceRef">{cat.external_source}</span>
              <span><Pill label={`${cat.passed}/${cat.total}`} tone={cat.failed === 0 ? "ok" : "bad"} /></span>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}

/* ------------------------------------------------------------------ */
/*  Suite Tab (pytest-based categories)                                */
/* ------------------------------------------------------------------ */

function SuiteTab({
  categoryId,
  result,
  loading,
  onRun,
  meta,
}: {
  categoryId: string;
  result?: CategoryResult;
  loading: boolean;
  onRun: () => void;
  meta?: CategoryMeta;
}) {
  const [expandedFiles, setExpandedFiles] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState<"all" | "passed" | "failed">("all");

  function toggleFile(name: string) {
    setExpandedFiles((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  if (loading && !result) {
    return <div style={{ textAlign: "center", padding: 40, color: "var(--muted)" }}>Running {meta?.title || categoryId} tests...</div>;
  }
  if (!result) {
    return (
      <div style={{ textAlign: "center", padding: 40 }}>
        <p style={{ color: "var(--muted)", marginBottom: 12 }}>{meta?.description || ""}</p>
        <button className="btnSmall" onClick={onRun}>Run {meta?.title || categoryId}</button>
      </div>
    );
  }
  if (result.skipped_reason) {
    return (
      <div style={{ textAlign: "center", padding: 40 }}>
        <div className="opsPanel" style={{ display: "inline-block", padding: 20 }}>
          <div style={{ fontSize: "1.5rem", marginBottom: 8 }}>{meta?.icon || "?"}</div>
          <div style={{ fontWeight: 600, marginBottom: 4 }}>{meta?.title || categoryId}</div>
          <div style={{ color: "var(--muted)", fontSize: "0.85rem" }}>{result.skipped_reason}</div>
        </div>
      </div>
    );
  }

  const { summary } = result;
  const filteredFiles = result.files.filter((f) => {
    if (filter === "passed") return f.failed === 0;
    if (filter === "failed") return f.failed > 0;
    return true;
  });

  return (
    <>
      {meta && <div style={{ marginBottom: 16, color: "var(--muted)", fontSize: "0.88rem" }}>
        {meta.description}
        {result.cached && result.cached_at && (
          <span style={{ marginLeft: 12, fontSize: "0.8rem", opacity: 0.7 }}>
            Cached from CI run {new Date(result.cached_at).toLocaleString()}
          </span>
        )}
      </div>}

      <div className="evalsGrid4" style={{ marginBottom: 16 }}>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue" style={{ color: toneColor(rateTone(summary.pass_rate)) }}>{summary.pass_rate}%</div>
          <div className="evalsMetricLabel">Pass Rate</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">
            <span style={{ color: "var(--tone-good)" }}>{summary.passed}</span>
            {(summary.failed + summary.errors) > 0 && (
              <span style={{ color: "var(--tone-bad)", marginLeft: 6, fontSize: "1.1rem" }}>/ {summary.failed + summary.errors} failed</span>
            )}
          </div>
          <div className="evalsMetricLabel">Tests ({summary.total} total)</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">{result.files.length}</div>
          <div className="evalsMetricLabel">Test Files</div>
        </div>
        <div className="opsPanel evalsMetricCard">
          <div className="evalsMetricValue">{result.duration_s}s</div>
          <div className="evalsMetricLabel">Duration</div>
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
        <h2 className="opsSectionTitle" style={{ margin: 0, flex: 1 }}>Test Files ({result.files.length})</h2>
        <div style={{ display: "flex", gap: 4 }}>
          {(["all", "passed", "failed"] as const).map((f) => (
            <button key={f} className={`btnSmall ${filter === f ? "btnSmallActive" : ""}`} onClick={() => setFilter(f)} style={{ textTransform: "capitalize" }}>{f}</button>
          ))}
        </div>
        <button className="btnSmall" onClick={() => setExpandedFiles(new Set(result.files.map((f) => f.name)))}>Expand All</button>
        <button className="btnSmall" onClick={() => setExpandedFiles(new Set())}>Collapse</button>
        <button className="btnSmall" onClick={onRun} disabled={loading}>{loading ? "Running..." : "Re-run"}</button>
      </div>

      <div className="evalsCategoryList">
        {filteredFiles.map((file) => {
          const expanded = expandedFiles.has(file.name);
          return (
            <div key={file.name} className="opsPanel evalsCategoryCard">
              <div className="evalsCategoryHeader" onClick={() => toggleFile(file.name)}>
                <div className="evalsCategoryLeft">
                  <div>
                    <div className="evalsCategoryTitle">{file.name.replace(/^test_/, "").replace(/_/g, " ")}</div>
                    <div className="evalsCategorySubtitle">{file.name}.py</div>
                  </div>
                </div>
                <div className="evalsCategoryRight">
                  <Pill label={`${file.passed}/${file.tests.length}`} tone={file.failed === 0 ? "ok" : "bad"} />
                  <span className="evalsCategoryChevron">{expanded ? "\u25b4" : "\u25be"}</span>
                </div>
              </div>
              {expanded && (
                <div className="evalsCategoryBody">
                  <div className="evalsTestList">
                    {file.tests.map((t, i) => (
                      <div key={`${t.name}-${i}`} className="evalsTestRow">
                        <span className={`evalsTestDot evalsTestDot-${t.status}`} />
                        <div className="evalsTestInfo">
                          <span className="evalsTestName">{t.name.replace(/^test_/, "").replace(/_/g, " ")}</span>
                          {t.class && <span className="evalsTestDesc">{t.class}</span>}
                        </div>
                        <div className="evalsTestMeta">
                          <Pill label={t.status} tone={t.status === "passed" ? "ok" : t.status === "failed" ? "bad" : t.status === "skipped" ? "neutral" : "warn"} />
                          <span className="evalsTestDuration">{t.duration_ms}ms</span>
                        </div>
                      </div>
                    ))}
                  </div>
                  {file.tests.filter((t) => t.error).length > 0 && (
                    <div className="evalsErrors">
                      {file.tests.filter((t) => t.error).map((t, i) => (
                        <div key={`${t.name}-err-${i}`} className="evalsErrorRow"><strong>{t.name}:</strong> {t.error}</div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </>
  );
}
