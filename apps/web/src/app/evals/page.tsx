"use client";

import { useEffect, useRef, useState } from "react";
import { opsEvalBenchmarks, opsEvalHolistic } from "@/lib/client";

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */

type TestResult = {
  name: string;
  description: string;
  status: "passed" | "failed" | "error";
  error: string | null;
  duration_ms: number;
};

type CategoryResult = {
  id: string;
  category: string;
  title: string;
  description: string;
  external_source: string;
  what_it_tests: string;
  metric_count: number;
  tests: TestResult[];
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
  categories: CategoryResult[];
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
/*  Category icons & colors                                            */
/* ------------------------------------------------------------------ */

const CATEGORY_ICONS: Record<string, string> = {
  "Forensic / Fraud Detection": "\u26a0",
  "Forensic / Financial Strength": "\u2694",
  "Earnings Quality": "\u2728",
  "Capital Allocation": "\u2696",
  "Risk Analytics": "\u26a1",
  "Portfolio Analytics": "\u25ce",
  "Valuation": "\u2261",
  "Financial Analysis": "\u2211",
  "Cross-Metric Consistency": "\u2192",
};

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

function statusTone(status: string): Tone {
  if (status === "passed") return "ok";
  if (status === "failed") return "bad";
  return "warn";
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

/* ------------------------------------------------------------------ */
/*  Main page                                                          */
/* ------------------------------------------------------------------ */

export default function EvalsPage() {
  const [benchmarks, setBenchmarks] = useState<BenchmarkReport | null>(null);
  const [holistic, setHolistic] = useState<HolisticReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [holisticLoading, setHolisticLoading] = useState(false);
  const [expandedCats, setExpandedCats] = useState<Set<string>>(new Set());
  const [lastRefresh, setLastRefresh] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "passed" | "failed">("all");
  const inflight = useRef(false);

  async function loadBenchmarks() {
    if (inflight.current) return;
    inflight.current = true;
    setLoading(true);
    setError(null);
    try {
      const res = await opsEvalBenchmarks();
      setBenchmarks(res as BenchmarkReport);
      setLastRefresh(new Date().toISOString());
    } catch (e: any) {
      setError(e?.message || "Failed to load benchmark results");
    } finally {
      setLoading(false);
      inflight.current = false;
    }
  }

  async function loadHolistic() {
    setHolisticLoading(true);
    try {
      const res = await opsEvalHolistic(true);
      setHolistic(res as HolisticReport);
    } catch {
      // holistic is optional
    } finally {
      setHolisticLoading(false);
    }
  }

  useEffect(() => {
    loadBenchmarks();
    loadHolistic();
  }, []);

  function toggleCategory(id: string) {
    setExpandedCats((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function expandAll() {
    if (benchmarks) {
      setExpandedCats(new Set(benchmarks.categories.map((c) => c.id)));
    }
  }

  function collapseAll() {
    setExpandedCats(new Set());
  }

  const filteredCategories = benchmarks?.categories.filter((cat) => {
    if (filter === "all") return true;
    if (filter === "passed") return cat.failed === 0;
    if (filter === "failed") return cat.failed > 0;
    return true;
  });

  return (
    <div className="opsRoot" style={{ maxWidth: 1200 }}>
      {/* ===== HEADER ===== */}
      <div className="opsHeader" style={{ marginBottom: 16 }}>
        <div className="opsHeaderTitleWrap">
          <h1 className="opsTitle">Dawo Evals</h1>
          <p className="opsSubtitle">
            Financial metric benchmarks validated against external references
          </p>
        </div>
        <div className="opsToolbar">
          {lastRefresh && (
            <span className="opsToolbarLabel">{ago(lastRefresh)}</span>
          )}
          <button
            className="btnSmall"
            onClick={loadBenchmarks}
            disabled={loading}
            style={{ minWidth: 90 }}
          >
            {loading ? "Running..." : "Run Evals"}
          </button>
        </div>
      </div>

      {error && <div className="opsBanner opsBannerError">{error}</div>}

      {/* ===== SUMMARY CARDS ===== */}
      {benchmarks && (
        <>
          <div className="evalsGrid4" style={{ marginBottom: 16 }}>
            <div className="opsPanel evalsMetricCard">
              <div className="evalsMetricValue" style={{ color: `var(--tone-${rateTone(benchmarks.summary.pass_rate) === "ok" ? "good" : rateTone(benchmarks.summary.pass_rate) === "warn" ? "warn" : "bad"})` }}>
                {benchmarks.summary.pass_rate}%
              </div>
              <div className="evalsMetricLabel">Pass Rate</div>
            </div>
            <div className="opsPanel evalsMetricCard">
              <div className="evalsMetricValue">
                <span style={{ color: "var(--tone-good)" }}>{benchmarks.summary.passed}</span>
                {benchmarks.summary.failed > 0 && (
                  <span style={{ color: "var(--tone-bad)", marginLeft: 6 }}>/ {benchmarks.summary.failed} failed</span>
                )}
              </div>
              <div className="evalsMetricLabel">Tests ({benchmarks.summary.total_tests} total)</div>
            </div>
            <div className="opsPanel evalsMetricCard">
              <div className="evalsMetricValue">{benchmarks.summary.total_metrics_covered}</div>
              <div className="evalsMetricLabel">Financial Metrics Covered</div>
            </div>
            <div className="opsPanel evalsMetricCard">
              <div className="evalsMetricValue">{benchmarks.duration_s}s</div>
              <div className="evalsMetricLabel">Run Duration</div>
            </div>
          </div>

          {/* ===== HOLISTIC EVAL ===== */}
          {holistic && (
            <section className="opsPanel" style={{ marginBottom: 16 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
                <h2 className="opsSectionTitle" style={{ margin: 0 }}>System Health (Holistic)</h2>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Pill
                    label={holistic.launch_ready ? "Launch Ready" : "Not Ready"}
                    tone={holistic.launch_ready ? "ok" : "bad"}
                  />
                  <span style={{ fontSize: "1.3rem", fontWeight: 700, color: `var(--tone-${scoreTone(holistic.overall_score) === "ok" ? "good" : scoreTone(holistic.overall_score) === "warn" ? "warn" : "bad"})` }}>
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

          {/* ===== FILTERS & CONTROLS ===== */}
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
            <h2 className="opsSectionTitle" style={{ margin: 0, flex: 1 }}>
              Benchmark Categories ({benchmarks.summary.categories})
            </h2>
            <div style={{ display: "flex", gap: 4 }}>
              {(["all", "passed", "failed"] as const).map((f) => (
                <button
                  key={f}
                  className={`btnSmall ${filter === f ? "btnSmallActive" : ""}`}
                  onClick={() => setFilter(f)}
                  style={{ textTransform: "capitalize" }}
                >
                  {f}
                </button>
              ))}
            </div>
            <button className="btnSmall" onClick={expandAll}>Expand All</button>
            <button className="btnSmall" onClick={collapseAll}>Collapse</button>
          </div>

          {/* ===== CATEGORY CARDS ===== */}
          <div className="evalsCategoryList">
            {filteredCategories?.map((cat) => {
              const expanded = expandedCats.has(cat.id);
              const icon = CATEGORY_ICONS[cat.category] || "\u2022";
              const allPassed = cat.failed === 0;
              return (
                <div key={cat.id} className="opsPanel evalsCategoryCard">
                  {/* Category header */}
                  <div
                    className="evalsCategoryHeader"
                    onClick={() => toggleCategory(cat.id)}
                  >
                    <div className="evalsCategoryLeft">
                      <span className="evalsCategoryIcon">{icon}</span>
                      <div>
                        <div className="evalsCategoryTitle">{cat.title}</div>
                        <div className="evalsCategorySubtitle">{cat.category}</div>
                      </div>
                    </div>
                    <div className="evalsCategoryRight">
                      <Pill
                        label={`${cat.passed}/${cat.total}`}
                        tone={allPassed ? "ok" : "bad"}
                      />
                      <span className="evalsCategoryMetrics">
                        {cat.metric_count} metric{cat.metric_count !== 1 ? "s" : ""}
                      </span>
                      <span className="evalsCategoryChevron">
                        {expanded ? "\u25b4" : "\u25be"}
                      </span>
                    </div>
                  </div>

                  {/* Expanded detail */}
                  {expanded && (
                    <div className="evalsCategoryBody">
                      {/* Description */}
                      <div className="evalsCategoryDesc">
                        {cat.description}
                      </div>

                      {/* External source */}
                      <div className="evalsCategorySource">
                        <strong>External Reference:</strong> {cat.external_source}
                      </div>

                      {/* What it tests */}
                      <div className="evalsCategoryWhat">
                        <strong>Validates:</strong> {cat.what_it_tests}
                      </div>

                      {/* Individual tests */}
                      <div className="evalsTestList">
                        {cat.tests.map((t) => (
                          <div key={t.name} className="evalsTestRow">
                            <span className={`evalsTestDot evalsTestDot-${t.status}`} />
                            <div className="evalsTestInfo">
                              <span className="evalsTestName">{t.name.replace(/_/g, " ")}</span>
                              <span className="evalsTestDesc">{t.description}</span>
                            </div>
                            <div className="evalsTestMeta">
                              <Pill label={t.status} tone={statusTone(t.status)} />
                              <span className="evalsTestDuration">{t.duration_ms}ms</span>
                            </div>
                          </div>
                        ))}
                      </div>

                      {/* Failed test errors */}
                      {cat.tests.filter((t) => t.error).length > 0 && (
                        <div className="evalsErrors">
                          {cat.tests
                            .filter((t) => t.error)
                            .map((t) => (
                              <div key={t.name} className="evalsErrorRow">
                                <strong>{t.name}:</strong> {t.error}
                              </div>
                            ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* ===== EXTERNAL BENCHMARKS SUMMARY ===== */}
          <section className="opsPanel" style={{ marginTop: 16 }}>
            <h2 className="opsSectionTitle">External Benchmark Sources</h2>
            <div className="evalsSourceTable">
              <div className="evalsSourceHeader">
                <span>Category</span>
                <span>Reference Source</span>
                <span>Score</span>
              </div>
              {benchmarks.categories.map((cat) => (
                <div key={cat.id} className="evalsSourceRow">
                  <span className="evalsSourceCat">{cat.title}</span>
                  <span className="evalsSourceRef">{cat.external_source}</span>
                  <span>
                    <Pill
                      label={`${cat.passed}/${cat.total}`}
                      tone={cat.failed === 0 ? "ok" : "bad"}
                    />
                  </span>
                </div>
              ))}
            </div>
          </section>
        </>
      )}

      {/* ===== LOADING STATE ===== */}
      {loading && !benchmarks && (
        <div style={{ textAlign: "center", padding: 40, color: "var(--muted)" }}>
          Running benchmark tests...
        </div>
      )}
    </div>
  );
}
