#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";

const cwd = process.cwd();
const repoRoot = fs.existsSync(path.join(cwd, "apps", "web"))
  ? cwd
  : path.resolve(cwd, "../..");
const apiBase = (process.env.DAWO_API_BASE || "https://api-morning-silence-6501.fly.dev").replace(/\/+$/, "");
const siteBase = (process.env.DAWO_SITE_BASE || "https://www.dawo.ai").replace(/\/+$/, "");
const asOf = new Date(process.env.DAWO_GATE_AS_OF || Date.now());
const maxCoreMs = Number(process.env.DAWO_GATE_MAX_CORE_MS || 6000);
const maxReadMs = Number(process.env.DAWO_GATE_MAX_READ_MS || 6000);
const warnTaxMs = Number(process.env.DAWO_GATE_TAX_WARN_MS || 20_000);
const blockTaxMs = Number(process.env.DAWO_GATE_TAX_BLOCK_MS || 40_000);
const maxTaxUsefulReadyMs = Number(process.env.DAWO_GATE_TAX_USEFUL_READY_MS || 6000);
const maxDriverPrintAgeDays = Number(process.env.DAWO_GATE_MAX_DRIVER_PRINT_AGE_DAYS || 135);
const maxLowAnalyticalFlags = Number(process.env.DAWO_GATE_MAX_LOW_ANALYTICAL_FLAGS || 12);
const fetchTimeoutMs = Number(process.env.DAWO_GATE_FETCH_TIMEOUT_MS || 30_000);
const requireBrowserJourney = process.env.DAWO_GATE_REQUIRE_BROWSER !== "0";
const fallbackSymbols = ["META", "MSFT", "AAPL", "TSM", "UBER", "GOOGL", "AMZN", "NVDA", "AVGO"];
const TAX_COST_MAP_HASH = "tax-cost-map";

const blockers = [];
const warnings = [];
const passes = [];
const measurements = {};

function rel(file) {
  return path.relative(repoRoot, file);
}

function issue(kind, code, message, detail = undefined) {
  const item = { code, message };
  if (detail !== undefined) item.detail = detail;
  if (kind === "blocker") blockers.push(item);
  else warnings.push(item);
}

function pass(code, message, detail = undefined) {
  const item = { code, message };
  if (detail !== undefined) item.detail = detail;
  passes.push(item);
}

function assertBlock(condition, code, message, detail = undefined) {
  if (condition) pass(code, message, detail);
  else issue("blocker", code, message, detail);
}

function readSource(localPath) {
  return fs.readFileSync(path.join(repoRoot, localPath), "utf8");
}

function stripSourceComments(source) {
  return source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

async function timed(label, fn) {
  const started = Date.now();
  try {
    const value = await fn();
    return { label, ok: true, ms: Date.now() - started, value };
  } catch (error) {
    return { label, ok: false, ms: Date.now() - started, error };
  }
}

async function jsonFetch(url, init = {}) {
  const method = String(init.method || "GET").toUpperCase();
  const attempts = method === "GET" || method === "HEAD" ? 3 : 1;
  let lastError = null;
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      const response = await fetch(url, {
        ...init,
        signal: init.signal ?? AbortSignal.timeout(fetchTimeoutMs),
        headers: {
          ...(init.headers || {}),
        },
      });
      const text = await response.text();
      let body = null;
      try {
        body = text ? JSON.parse(text) : null;
      } catch {
        body = { raw: text };
      }
      if (!response.ok) {
        const message = body?.detail || body?.error || response.statusText;
        const error = new Error(`${response.status} ${message}`);
        error.status = response.status;
        error.body = body;
        throw error;
      }
      return body;
    } catch (error) {
      lastError = error;
      const retryableStatus = error?.status == null || error.status === 408 || error.status === 429 || error.status >= 500;
      if (attempt >= attempts || !retryableStatus) throw error;
      await new Promise((resolve) => setTimeout(resolve, attempt * 750));
    }
  }
  throw lastError;
}

function api(pathname, init) {
  return jsonFetch(`${apiBase}${pathname}`, init);
}

function authApi(pathname, token, init = {}) {
  return api(pathname, {
    ...init,
    headers: {
      ...(init.headers || {}),
      authorization: `Bearer ${token}`,
    },
  });
}

function ageDays(dateText) {
  if (!dateText) return null;
  const t = Date.parse(`${String(dateText).slice(0, 10)}T00:00:00Z`);
  if (!Number.isFinite(t)) return null;
  return Math.floor((asOf.getTime() - t) / 86_400_000);
}

function symbolFromHolding(h) {
  return String(h?.symbol || h?.ticker || h?.name || "").trim().toUpperCase();
}

function driverRows(read) {
  return Object.entries(read?.drivers || {}).map(([driverId, row]) => ({ driverId, row }));
}

function driverValidity(read, driverId, row = undefined) {
  return row?.issuer_driver_validity
    || row?.analysis_admission?.issuer_driver_validity
    || read?.audit?.gate?.checks?.issuer_driver_validity?.[driverId]
    || null;
}

function admissionStatus(row) {
  const a = row?.analysis_admission;
  return typeof a === "string" ? a : a?.status;
}

function isMaterialDriver(read, driverId, row) {
  if (row?.price_implied?.value != null) return true;
  const sens = (read?.sensitivities || []).find((s) => s?.driver_id === driverId);
  return Number(sens?.span_pct || 0) >= 0.05;
}

function collectKnownDriverRefs(value, knownIds, out = new Set()) {
  if (!value) return out;
  if (Array.isArray(value)) {
    for (const item of value) {
      if (typeof item === "string" && knownIds.has(item)) out.add(item);
      else collectKnownDriverRefs(item, knownIds, out);
    }
    return out;
  }
  if (typeof value === "object") {
    for (const [key, item] of Object.entries(value)) {
      if ((key === "driver_id" || key === "id") && typeof item === "string" && knownIds.has(item)) out.add(item);
      else collectKnownDriverRefs(item, knownIds, out);
    }
  }
  return out;
}

function assertIssuerDriverValidity(symbol, read) {
  const validityChecks = read?.audit?.gate?.checks?.issuer_driver_validity;
  assertBlock(
    validityChecks && typeof validityChecks === "object",
    `read_${symbol}_issuer_validity_contract`,
    `${symbol} read must carry issuer-driver validity checks from the backend gate.`
  );
  const taxonomy = read?.structure?.taxonomy_admission;
  if (!taxonomy) {
    issue("warning", `read_${symbol}_taxonomy_admission_missing`, `${symbol} read should carry issuer-driver taxonomy admission metadata.`);
  } else if (taxonomy.status !== "pass") {
    issue("blocker", `read_${symbol}_taxonomy_admission_blocked`, `${symbol} read has blocked issuer-driver taxonomy admission.`, {
      status: taxonomy.status,
      blockers: taxonomy.blockers || [],
      repairs: taxonomy.repairs || [],
    });
  } else {
    pass(`read_${symbol}_taxonomy_admission`, `${symbol} issuer-driver taxonomy admission passes.`, {
      repairs: taxonomy.repairs || [],
    });
  }

  const knownIds = new Set(driverRows(read).map(({ driverId }) => driverId));
  for (const { driverId, row } of driverRows(read)) {
    const validity = driverValidity(read, driverId, row);
    if (!validity) {
      issue("blocker", `read_${symbol}_${driverId}_validity_missing`, `${symbol} ${driverId} must carry issuer-driver validity metadata.`);
      continue;
    }
    const admitted = admissionStatus(row) === "admitted";
    if (admitted && validity.price_needs_allowed !== true) {
      issue("blocker", `read_${symbol}_${driverId}_invalid_admitted`, `${symbol} ${row?.label || driverId} is admitted without issuer-valid price-needs lineage.`, {
        validity,
        analysis_admission: row?.analysis_admission,
      });
    }
    const reported = row?.reported || {};
    if (admitted && (reported.value == null || !reported.period_end || Number(reported.n_observations ?? 0) <= 0)) {
      issue("blocker", `read_${symbol}_${driverId}_admitted_missing_print`, `${symbol} ${row?.label || driverId} is admitted without a dated reported print and observation count.`, {
        reported,
      });
    }
    if (isMaterialDriver(read, driverId, row) && validity.display_allowed !== true) {
      issue("blocker", `read_${symbol}_${driverId}_material_missing_print`, `${symbol} ${row?.label || driverId} is material but lacks a dated issuer print.`, {
        reported,
        validity,
      });
    }
  }

  const headlineDriver = read?.expectations?.sentence?.parts?.driver_id || read?.expectations?.sentence?.driver_id;
  if (headlineDriver) {
    const validity = driverValidity(read, headlineDriver, read?.drivers?.[headlineDriver]);
    if (!validity || validity.headline_allowed !== true) {
      issue("blocker", `read_${symbol}_${headlineDriver}_invalid_headline`, `${symbol} headline references a driver that is not issuer-valid.`);
    }
  }

  const pathDriver = read?.expectations?.path?.driver_id;
  if (pathDriver) {
    const validity = driverValidity(read, pathDriver, read?.drivers?.[pathDriver]);
    if (!validity || validity.price_needs_allowed !== true) {
      issue("blocker", `read_${symbol}_${pathDriver}_invalid_path`, `${symbol} path chart references a driver that is not issuer-valid for price-needs.`);
    }
  }

  for (const row of read?.expectations?.ruler || []) {
    const driverId = row?.driver_id;
    if (!driverId) continue;
    const priced = row?.price_needs != null || row?.analysis_admission === "admitted";
    const validity = driverValidity(read, driverId, read?.drivers?.[driverId]);
    if (priced && (!validity || validity.price_needs_allowed !== true)) {
      issue("blocker", `read_${symbol}_${driverId}_invalid_ruler`, `${symbol} ruler admits a driver that is not issuer-valid.`);
    }
  }

  for (const driverId of collectKnownDriverRefs(read?.case, knownIds)) {
    const validity = driverValidity(read, driverId, read?.drivers?.[driverId]);
    if (validity && validity.case_allowed !== true) {
      issue("blocker", `read_${symbol}_${driverId}_invalid_case`, `${symbol} bull/bear case references a driver without a dated issuer print.`);
    }
  }
}

async function checkLiveLanding() {
  const html = await fetch(`${siteBase}/?gate=${Date.now()}`).then((r) => r.text());
  measurements.landingHtmlBytes = html.length;
  assertBlock(
    /Prepare for every wealth review with the full portfolio picture/i.test(html),
    "landing_current_tagline",
    "Live landing page must render the current advised-wealth review promise."
  );
  assertBlock(
    !/Investment research that shows its work|Know your true exposure, tax cost|Know what you own|shows it math|shows it work/i.test(html),
    "landing_no_retired_tagline",
    "Live landing page must not contain retired tagline variants."
  );
  assertBlock(
    /Explore a sample review|See it live/i.test(html),
    "landing_demo_entry",
    "Live landing page must expose the sample-portfolio demo entry."
  );
}

async function checkDemoApiAndReads() {
  const demo = await timed("demo-session", () => api("/auth/demo-session", { method: "POST" }));
  if (!demo.ok || !demo.value?.access_token) {
    issue("blocker", "demo_session", "Demo session must be creatable.", { ms: demo.ms, error: demo.error?.message });
    return [];
  }
  pass("demo_session", "Demo session is creatable.", { ms: demo.ms });
  measurements.demoMs = demo.ms;
  const token = demo.value.access_token;

  const reviewWorkspace = await timed("review workspace", () => authApi("/reviews/workspace", token));
  if (!reviewWorkspace.ok || reviewWorkspace.value?.ok !== true) {
    issue("blocker", "review_workspace_load", "Demo review workspace must load.", {
      ms: reviewWorkspace.ms,
      error: reviewWorkspace.error?.message,
    });
  } else {
    const seededPriority = (reviewWorkspace.value?.items || []).find((item) => item?.item_type === "priority");
    assertBlock(
      seededPriority?.source_ref === "cluster:growth-style" &&
        /Growth style is 44%/i.test(seededPriority?.title || "") &&
        !/behave like one|High Growth exposure is 42%/i.test(`${seededPriority?.title || ""} ${seededPriority?.detail || ""}`),
      "review_workspace_current_demo_priority",
      "Demo review agenda must use the current Growth style classification and measured-correlation boundary.",
      { ms: reviewWorkspace.ms, priority: seededPriority }
    );
  }

  const metrics = timed("portfolio metrics", () => authApi("/portfolio/metrics?window=year", token));
  const holdings = timed("enriched holdings", () => authApi("/portfolio/enriched-holdings", token));
  const core = await Promise.all([metrics, holdings]);
  for (const result of core) {
    if (!result.ok) {
      issue("blocker", `core_${result.label.replace(/\s+/g, "_")}`, `${result.label} must load.`, {
        ms: result.ms,
        error: result.error?.message,
      });
      continue;
    }
    if (result.ms > maxCoreMs) {
      issue("blocker", `core_${result.label.replace(/\s+/g, "_")}_latency`, `${result.label} exceeded ${maxCoreMs}ms.`, {
        ms: result.ms,
      });
    } else {
      pass(`core_${result.label.replace(/\s+/g, "_")}`, `${result.label} loaded quickly.`, { ms: result.ms });
    }
  }
  measurements.core = Object.fromEntries(core.map((r) => [r.label, r.ms]));

  const holdingSymbols = Array.from(new Set(
    (holdings.value?.holdings || []).map(symbolFromHolding).filter(Boolean)
  ));
  const symbols = (process.env.DAWO_GATE_SYMBOLS
    ? process.env.DAWO_GATE_SYMBOLS.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean)
    : holdingSymbols.length ? holdingSymbols : fallbackSymbols
  );
  measurements.symbols = symbols;
  assertBlock(symbols.length >= 8, "demo_holdings_universe", "Demo holdings universe must include the see-it-live portfolio.", { symbols });

  const lotHistory = await timed("demo lot history", () => authApi("/portfolio/tax/unrealized", token));
  if (!lotHistory.ok) {
    issue("blocker", "demo_lot_history_api", "Demo tax-lot history must load.", {
      ms: lotHistory.ms,
      error: lotHistory.error?.message,
    });
  } else {
    const lots = lotHistory.value?.positions || [];
    const lotsBySymbol = new Map();
    for (const lot of lots) {
      const symbol = String(lot?.symbol || "").toUpperCase();
      if (!symbol) continue;
      const rows = lotsBySymbol.get(symbol) || [];
      rows.push(lot);
      lotsBySymbol.set(symbol, rows);
    }
    const incompleteSymbols = holdingSymbols.filter((symbol) => {
      const rows = lotsBySymbol.get(symbol) || [];
      const terms = new Set(rows.map((lot) => lot?.term));
      return rows.length < 3 || !terms.has("short") || !terms.has("long");
    });
    measurements.demoTaxLots = {
      ms: lotHistory.ms,
      lots: lots.length,
      symbols: lotsBySymbol.size,
    };
    assertBlock(
      incompleteSymbols.length === 0 && lots.length >= holdingSymbols.length * 3,
      "demo_lot_history_complete",
      "Every demo holding must expose three reconciled lots across short- and long-term treatment.",
      { lots: lots.length, symbols: lotsBySymbol.size, incompleteSymbols },
    );
  }

  const tax = await timed("tax-cost map", () => authApi("/transition/position/tax-cost-map", token, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ symbol: "META" }),
  }));
  if (!tax.ok) {
    issue("blocker", "tax_map_api", "Tax-cost map API must return for the demo portfolio.", {
      ms: tax.ms,
      error: tax.error?.message,
    });
  } else {
    measurements.taxMapMs = tax.ms;
    const coverage = Number(tax.value?.data_quality?.lot_coverage ?? 0);
    measurements.taxCoverage = coverage;
    assertBlock(tax.value?.ok === true, "tax_map_ok", "Tax-cost map must return ok=true.", tax.value?.reason);
    assertBlock((tax.value?.frontier?.length ?? 0) >= 4, "tax_map_frontier", "Tax-cost map must expose a frontier.", {
      rows: tax.value?.frontier?.length ?? 0,
    });
    assertBlock(coverage >= 0.95, "tax_map_lot_coverage", "Tax-cost map lot coverage must be at least 95%.", {
      coverage,
      data_quality: tax.value?.data_quality,
    });
    if (tax.ms >= blockTaxMs) {
      issue("blocker", "tax_map_latency_blocker", `Tax-cost map exceeded ${blockTaxMs}ms.`, { ms: tax.ms });
    } else if (tax.ms >= warnTaxMs) {
      issue("warning", "tax_map_latency_warning", `Tax-cost map exceeded ${warnTaxMs}ms.`, { ms: tax.ms });
    } else {
      pass("tax_map_latency", "Tax-cost map returned within the desired latency budget.", { ms: tax.ms });
    }
    if (tax.ms > maxTaxUsefulReadyMs) {
      issue("blocker", "tax_map_useful_ready_latency", `Tax-cost map useful rows exceeded ${maxTaxUsefulReadyMs}ms.`, {
        ms: tax.ms,
        rows: tax.value?.frontier?.length ?? 0,
      });
    } else {
      pass("tax_map_useful_ready_latency", "Tax-cost map useful rows are available within the investor-demo budget.", {
        ms: tax.ms,
        rows: tax.value?.frontier?.length ?? 0,
      });
    }
  }

  const coverage = await timed("driver coverage", () => authApi("/engines/drivers-coverage?region=us", token));
  if (!coverage.ok || coverage.value?.ok !== true) {
    issue("blocker", "portfolio_read_coverage_load", "Portfolio read coverage must load for the demo.", {
      ms: coverage.ms,
      error: coverage.error?.message,
      reason: coverage.value?.reason,
    });
  } else {
    pass("portfolio_read_coverage_load", "Portfolio read coverage loads.", { ms: coverage.ms });
    measurements.coverageMs = coverage.ms;
    measurements.coverageVersions = {};
    for (const row of coverage.value?.holdings || []) {
      const sym = symbolFromHolding(row);
      if (!sym) continue;
      const consistency = row?.read_consistency || {};
      measurements.coverageVersions[sym] = {
        structure_version: consistency.structure_version ?? row?.analysis_version ?? row?.structure?.version ?? null,
        context_version: consistency.context_version ?? row?.read?.analysis_version ?? null,
        rests_on_version: consistency.rests_on_version ?? row?.rests_on?.analysis_version ?? null,
        status: consistency.status ?? (row?.read_consistent ? "pass" : "unknown"),
      };
      if (row?.structure && row?.read_consistent !== true) {
        issue("blocker", `portfolio_read_version_${sym}`, `${sym} portfolio row must use the same read version as the ticker read.`, {
          row: measurements.coverageVersions[sym],
        });
      } else if (row?.structure) {
        pass(`portfolio_read_version_${sym}`, `${sym} portfolio row is bound to the active read version.`, measurements.coverageVersions[sym]);
      }
    }
  }

  await checkPublicReads(symbols, token);
  return symbols;
}

function readDefects(read) {
  const gateStatus = read?.audit?.gate?.status || "missing";
  const polish = read?.audit?.polish || read?.audit?.checks?.polish || {};
  const auditFlags = Array.isArray(read?.audit?.flags) ? read.audit.flags : [];
  const mediumFlags = auditFlags.filter((f) => f?.severity === "medium").map((f) => f?.code).filter(Boolean);
  return {
    gateStatus,
    polish,
    mediumFlags,
    needsRepair: gateStatus !== "pass" || polish.grade !== "showcase" || mediumFlags.length > 0,
  };
}

async function loadPublicRead(symbol, labelSuffix = "") {
  const bust = labelSuffix ? `&gate_bust=${Date.now()}` : "";
  return timed(`public read ${symbol}${labelSuffix}`, () => api(`/engines/public/read/${encodeURIComponent(symbol)}?region=us${bust}`));
}

async function maybeRepairPublicRead(symbol, token, read) {
  const defects = readDefects(read);
  if (!defects.needsRepair) return { read, repaired: false, defects };
  const repair = await timed(`repair read ${symbol}`, () => authApi(`/engines/drivers/${encodeURIComponent(symbol)}?region=us&persist=true`, token));
  if (!repair.ok || !repair.value?.ok) {
    issue("warning", `read_${symbol}_repair_attempt_failed`, `${symbol} read repair path did not complete before final gate evaluation.`, {
      ms: repair.ms,
      error: repair.error?.message,
      reason: repair.value?.reason,
    });
    return { read, repaired: false, defects };
  }
  measurements.readRepairs ||= {};
  measurements.readRepairs[symbol] = {
    ms: repair.ms,
    gateStatus: repair.value?.audit?.gate?.status || null,
    repair: repair.value?.audit?.repair || null,
  };
  const fresh = await loadPublicRead(symbol, " after repair");
  if (fresh.ok && fresh.value?.ok) {
    pass(`read_${symbol}_repair_path`, `${symbol} degraded public read was rechecked through the persisted repair path.`, measurements.readRepairs[symbol]);
    return { read: fresh.value, repaired: true, defects: readDefects(fresh.value) };
  }
  issue("warning", `read_${symbol}_repair_reload_failed`, `${symbol} repair ran, but the public read could not be reloaded for final evaluation.`, {
    ms: fresh.ms,
    error: fresh.error?.message,
    reason: fresh.value?.reason,
  });
  return { read, repaired: true, defects };
}

async function checkPublicReads(symbols, token) {
  const readSummaries = {};
  const lowAnalyticalFlags = [];
  for (const symbol of symbols) {
    const res = await loadPublicRead(symbol);
    if (!res.ok || !res.value?.ok) {
      issue("blocker", `read_${symbol}_load`, `${symbol} public read must load.`, {
        ms: res.ms,
        error: res.error?.message,
        reason: res.value?.reason,
      });
      continue;
    }
    const repaired = await maybeRepairPublicRead(symbol, token, res.value);
    const read = repaired.read;
    const gateStatus = repaired.defects.gateStatus;
    readSummaries[symbol] = { ms: res.ms, gateStatus, staleDrivers: [] };
    if (res.ms > maxReadMs) {
      issue("blocker", `read_${symbol}_latency`, `${symbol} public read exceeded ${maxReadMs}ms.`, { ms: res.ms });
    } else {
      pass(`read_${symbol}_latency`, `${symbol} public read loaded within the product threshold.`, { ms: res.ms });
    }
    if (gateStatus !== "pass") {
      issue("blocker", `read_${symbol}_integrity_gate`, `${symbol} read integrity gate must pass.`, {
        status: gateStatus,
        blockers: read.audit?.gate?.blockers || [],
        warnings: read.audit?.gate?.warnings || [],
      });
    } else {
      pass(`read_${symbol}_integrity_gate`, `${symbol} read integrity gate passes.`, { ms: res.ms });
    }
    const polish = repaired.defects.polish;
    const auditFlags = Array.isArray(read.audit?.flags) ? read.audit.flags : [];
    const mediumFlags = repaired.defects.mediumFlags;
    const lowFlags = auditFlags.filter((f) => f?.severity === "low");
    for (const flag of lowFlags) {
      const trackedFlag = {
        symbol,
        code: flag?.code || null,
        driver_id: flag?.driver_id || null,
        text: flag?.text || null,
      };
      lowAnalyticalFlags.push(trackedFlag);
      const percentages = String(flag?.text || "")
        .match(/-?[\d,]+(?:\.\d+)?%/g)
        ?.map((value) => Math.abs(Number(value.replace(/[,%]/g, ""))))
        .filter(Number.isFinite) ?? [];
      const impossibleForecastBias = String(flag?.code || "").includes("forecast_bias") && percentages.some((value) => value > 500);
      if (impossibleForecastBias) {
        issue("blocker", `read_${symbol}_impossible_forecast_bias`, `${symbol} contains an impossible forecast-bias magnitude and must be repaired before release.`, trackedFlag);
      }
      if (!flag?.code || !flag?.text) {
        issue("blocker", `read_${symbol}_low_flag_unactionable`, `${symbol} low analytical flags must be actionable for the operator dashboard.`, {
          flag,
        });
      }
    }
    if (polish.grade !== "showcase" || mediumFlags.length > 0) {
      issue("blocker", `read_${symbol}_showcase_polish`, `${symbol} demo read must be showcase-polished with no medium public defects.`, {
        polish,
        mediumFlags,
      });
    } else {
      pass(`read_${symbol}_showcase_polish`, `${symbol} demo read is showcase-polished.`);
    }
    assertIssuerDriverValidity(symbol, read);

    const frontier = await timed(`driver frontier ${symbol}`, () => api(`/engines/drivers/${encodeURIComponent(symbol)}/frontier?region=us`));
    if (!frontier.ok || !frontier.value?.ok) {
      issue("blocker", `frontier_${symbol}_load`, `${symbol} driver frontier must load.`, {
        ms: frontier.ms,
        error: frontier.error?.message,
        reason: frontier.value?.reason,
      });
    } else {
      const axes = [frontier.value?.frontier?.axes?.a, frontier.value?.frontier?.axes?.b].filter(Boolean);
      for (const axis of axes) {
        const driverId = axis?.driver_id;
        const validity = driverValidity(read, driverId, read?.drivers?.[driverId]);
        if (!driverId || !validity || validity.display_allowed !== true) {
          issue("blocker", `frontier_${symbol}_${driverId || "unknown"}_invalid_axis`, `${symbol} frontier axis must be backed by an issuer-valid displayed driver.`, {
            axis,
            validity,
          });
        }
      }
      pass(`frontier_${symbol}_issuer_valid_axes`, `${symbol} frontier axes are issuer-valid.`, { axes: axes.map((a) => a?.driver_id) });
    }

    for (const { driverId, row } of driverRows(read)) {
      const reported = row?.reported || {};
      const n = Number(reported.n_observations ?? 0);
      const value = reported.value;
      const periodEnd = reported.period_end;
      if (value == null || !n || !periodEnd) continue;
      const age = ageDays(periodEnd);
      if (age == null) {
        issue("blocker", `read_${symbol}_${driverId}_undated_print`, `${symbol} ${driverId} has a print without a parseable period_end.`, {
          period_end: periodEnd,
        });
        continue;
      }
      if (age > maxDriverPrintAgeDays) {
        readSummaries[symbol].staleDrivers.push({ driverId, label: row?.label, period_end: periodEnd, age_days: age });
        issue("blocker", `read_${symbol}_${driverId}_stale_print`, `${symbol} ${row?.label || driverId} print is older than ${maxDriverPrintAgeDays} days.`, {
          period_end: periodEnd,
          age_days: age,
          n_observations: n,
          basis: reported.basis,
        });
      }
    }
  }
  measurements.reads = readSummaries;
  measurements.operatorLowAnalyticalFlags = lowAnalyticalFlags;
  if (lowAnalyticalFlags.length > maxLowAnalyticalFlags) {
    issue("blocker", "operator_low_flags_budget", `Operator-only low analytical flags exceeded ${maxLowAnalyticalFlags}.`, {
      count: lowAnalyticalFlags.length,
      flags: lowAnalyticalFlags,
    });
  } else {
    pass("operator_low_flags_tracked", "Low analytical flags are tracked as operator-only quality debt and below budget.", {
      count: lowAnalyticalFlags.length,
      flags: lowAnalyticalFlags,
    });
  }
}

function checkSourceProductShape() {
  const appLayoutPath = "apps/web/src/components/layout/AppLayout.tsx";
  const appRailPath = "apps/web/src/components/layout/AppRail.tsx";
  const costPath = "apps/web/src/components/plan/CostToReduce.tsx";
  const authProviderPath = "apps/web/src/providers/AuthProvider.tsx";
  const authLoaderPath = "apps/web/src/components/AuthenticatedAppLoader.tsx";
  const productContractPath = "apps/web/src/lib/productContract.ts";
  const taxReviewPath = "apps/web/src/lib/taxReviewStatus.ts";
  const homePath = "apps/web/src/app/page.tsx";
  const landingPath = "apps/web/src/components/landing/LandingPage.tsx";
  const demoPath = "apps/web/src/app/demo/page.tsx";
  const expectationsPath = "apps/web/src/components/symbol/consult/expectations.tsx";
  const portfolioPath = "apps/web/src/components/screens/PortfolioScreen.tsx";
  const performanceSectionPath = "apps/web/src/components/portfolio/PerformanceSection.tsx";
  const performanceChartPath = "apps/web/src/components/portfolio/PerformanceChart.tsx";
  const stressTestResultPath = "apps/web/src/components/analysis/StressTestResult.tsx";
  const historicalReplayResultPath = "apps/web/src/components/analysis/HistoricalReplayResult.tsx";
  const decisionImpactPanelPath = "apps/web/src/components/plan/DecisionImpactPanel.tsx";
  const decisionBriefPath = "apps/web/src/components/plan/DecisionBrief.tsx";
  const workspaceOrganizerPath = "apps/web/src/lib/workspaceOrganizer.ts";
  const welcomePath = "apps/web/src/components/onboarding/WelcomeCard.tsx";
  const reviewWorkspacePath = "apps/web/src/components/review/ReviewWorkspace.tsx";
  const reviewEnginePath = "services/api/app/engines/review_workspace.py";
  const docContextPath = "services/api/app/engines/doc_context.py";
  const manualCheckPath = "apps/web/src/components/activation/ManualConcentrationCheck.tsx";
  const manualConcentrationPath = "apps/web/src/lib/manualConcentration.ts";
  const revisitCenterPath = "apps/web/src/components/portfolio/RevisitTriggerCenter.tsx";
  const trackingPath = "apps/web/src/components/plan/TrackingStage.tsx";
  const commandPalettePath = "apps/web/src/components/chat/CommandPalette.tsx";
  const contextualSuggestionsPath = "apps/web/src/components/chat/contextualSuggestions.ts";
  const copilotPanelPath = "apps/web/src/components/chat/CopilotPanel.tsx";
  const chatEmptyStatePath = "apps/web/src/components/chat/EmptyState.tsx";
  const opportunitiesPath = "apps/web/src/components/screens/OpportunitiesScreen.tsx";
  const analysisTerminalPath = "apps/web/src/components/screens/AnalysisTerminal.tsx";
  const clientPath = "apps/web/src/lib/client.ts";
  const appCssPath = "apps/web/src/app/app.css";
  const planPath = "apps/web/src/components/screens/PlanScreen.tsx";
  const consultationPath = "apps/web/src/components/symbol/consult/ConsultationPage.tsx";
  const symbolPagePath = "apps/web/src/components/symbol/SymbolPage.tsx";
  const forensicsPath = "apps/web/src/components/symbol/financials/ForensicsGrid.tsx";
  const decisionWorkspacePath = "apps/web/src/lib/decisionWorkspace.ts";
  const researchReadCachePath = "apps/web/src/lib/researchReadCache.ts";
  const policyStagePath = "apps/web/src/components/plan/PolicyStage.tsx";
  const policyDocumentPath = "apps/web/src/components/plan/PolicyDocument.tsx";
  const decisionWatchPath = "apps/web/src/lib/decisionWatch.ts";
  const advisorContextPath = "apps/web/src/lib/advisorContext.ts";
  const chatProviderPath = "apps/web/src/providers/ChatProvider.tsx";
  const advisorRoutePath = "services/api/app/routes/advisor.py";

  const appLayout = readSource(appLayoutPath);
  const appRail = readSource(appRailPath);
  const mobileMenuStart = appLayout.indexOf("{mobileMoreOpen &&");
  const mobileAskStart = appLayout.indexOf("mobileAskDock", mobileMenuStart);
  const mobileMenu = mobileMenuStart >= 0 && mobileAskStart > mobileMenuStart
    ? appLayout.slice(mobileMenuStart, mobileAskStart)
    : "";
  const navigateIdx = mobileMenu.indexOf("Navigate");
  const workspaceIdx = mobileMenu.indexOf("Workspace");
  const toolsIdx = mobileMenu.indexOf("Tools");

  assertBlock(
    /railNavigate\("portfolio"\)/.test(mobileMenu) && /railNavigate\("strategy"\)/.test(mobileMenu) && /railNavigate\("opportunities"\)/.test(mobileMenu),
    "mobile_menu_current_core_nav",
    "Mobile menu must expose the current Portfolio, Plan, Research core nav.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  assertBlock(
    /className="mobileMenuSheetGroupLabel">\s*Navigate\s*</.test(mobileMenu) && /className="mobileMenuSheetGroupLabel">\s*Tools\s*</.test(mobileMenu),
    "mobile_menu_grouped_product_and_setup",
    "Mobile menu must distinguish core product surfaces from setup actions.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  assertBlock(
    navigateIdx >= 0 && workspaceIdx > navigateIdx && toolsIdx > workspaceIdx,
    "mobile_menu_product_first_order",
    "Mobile menu must open product-first, then workspace, then setup actions.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  assertBlock(
    /Set target/.test(mobileMenu) && !/Set Goal/.test(mobileMenu),
    "mobile_menu_current_setup_language",
    "Mobile setup actions must use current Plan vocabulary instead of the old goal-setting label.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  const railProductIdx = appRail.indexOf("{railItems.map");
  const railWorkspaceIdx = appRail.indexOf("navRailWorkspaceGroup");
  assertBlock(
    railProductIdx >= 0 && railWorkspaceIdx > railProductIdx,
    "desktop_rail_product_first_order",
    "Desktop rail must present Portfolio, Plan, Research before New/History workspace controls.",
    { file: rel(path.join(repoRoot, appRailPath)) }
  );
  assertBlock(
    !/railNavigate\("updates"\)/.test(mobileMenu) && !/>\s*Today\s*</.test(mobileMenu),
    "mobile_menu_no_today_primary",
    "Mobile menu must not expose retired Today as a primary product item.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  const mobileBottomStart = appLayout.indexOf('className="mobileBottomBar"');
  const mobileBottom = mobileBottomStart >= 0 ? appLayout.slice(mobileBottomStart) : "";
  assertBlock(
    !/navigate\("updates"\)/.test(mobileBottom) && !/>\s*Today\s*</.test(mobileBottom),
    "mobile_bottom_no_today_primary",
    "Mobile bottom bar must not expose retired Today as a primary product item.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  assertBlock(
    !/railNavigate\("deploy"\)/.test(mobileMenu) && !/>\s*Deploy\s*</.test(mobileMenu),
    "mobile_menu_no_deploy_primary",
    "Mobile menu must not expose Deploy as a separate primary item.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
  if (/demo_tour_reopened|>\s*Help\s*</.test(mobileMenu)) {
    issue("warning", "mobile_menu_demo_help", "Mobile demo Help still routes to the old demo tour surface; review copy/shape before release.", {
      file: rel(path.join(repoRoot, appLayoutPath)),
    });
  }

  const cost = readSource(costPath);
  assertBlock(
    /data-tax-cost-map/.test(cost),
    "tax_map_has_anchor",
    "Tax-cost map must keep a stable focus anchor.",
    { file: rel(path.join(repoRoot, costPath)) }
  );
  assertBlock(
    /data-tax-cost-map-ready/.test(cost),
    "tax_map_has_useful_ready_marker",
    "Tax-cost map must expose an explicit useful-ready marker for release checks.",
    { file: rel(path.join(repoRoot, costPath)) }
  );
  assertBlock(
    /onReady\?: \(\) => void/.test(cost) && /onReady\?\.\(\)/.test(cost),
    "tax_map_emits_useful_ready_signal",
    "Tax-cost map must notify Plan when useful rows are ready so the lab can load below it.",
    { file: rel(path.join(repoRoot, costPath)) }
  );
  const portfolio = readSource(portfolioPath);
  const performanceSection = readSource(performanceSectionPath);
  const performanceChart = readSource(performanceChartPath);
  const stressTestResult = readSource(stressTestResultPath);
  const historicalReplayResult = readSource(historicalReplayResultPath);
  const decisionImpactPanel = readSource(decisionImpactPanelPath);
  const decisionBrief = readSource(decisionBriefPath);
  const workspaceOrganizer = readSource(workspaceOrganizerPath);
  const welcome = readSource(welcomePath);
  const reviewWorkspace = readSource(reviewWorkspacePath);
  const reviewEngine = readSource(reviewEnginePath);
  const docContext = readSource(docContextPath);
  const manualCheck = readSource(manualCheckPath);
  const manualConcentration = readSource(manualConcentrationPath);
  const revisitCenter = readSource(revisitCenterPath);
  const tracking = readSource(trackingPath);
  const opportunities = readSource(opportunitiesPath);
  const commandPalette = readSource(commandPalettePath);
  const contextualSuggestions = readSource(contextualSuggestionsPath);
  const copilotPanel = readSource(copilotPanelPath);
  const chatEmptyState = readSource(chatEmptyStatePath);
  const analysisTerminal = readSource(analysisTerminalPath);
  const appCss = readSource(appCssPath);
  const client = readSource(clientPath);
  const demo = readSource(demoPath);
  const planScreen = readSource(planPath);
  const consultation = readSource(consultationPath);
  const symbolPage = readSource(symbolPagePath);
  const forensics = readSource(forensicsPath);
  const decisionWorkspace = readSource(decisionWorkspacePath);
  const researchReadCache = readSource(researchReadCachePath);
  const policyStage = readSource(policyStagePath);
  const policyDocument = readSource(policyDocumentPath);
  const decisionWatch = readSource(decisionWatchPath);
  const advisorContext = readSource(advisorContextPath);
  const chatProvider = readSource(chatProviderPath);
  const advisorRoute = readSource(advisorRoutePath);
  assertBlock(
    /onOpenTaxCostMap=\{holdings\.length > 0 \? onOpenTaxCostMap : undefined\}/.test(portfolio) &&
      /requestTaxCostMapFocus\(\)/.test(appLayout) &&
      /window\.history\.replaceState\(null, "", `#\$\{TAX_COST_MAP_HASH\}`\)/.test(appLayout) &&
      /_taxCostMapInflight/.test(client) &&
      /tax-cost-map:/.test(client),
    "tax_map_preload_and_cache_source",
    "Portfolio quick check must route to the focused, deduped tax-cost map workflow.",
    { files: [rel(path.join(repoRoot, portfolioPath)), rel(path.join(repoRoot, appLayoutPath)), rel(path.join(repoRoot, clientPath))] }
  );
  assertBlock(
    /window\.location\.hash\.replace/.test(demo) &&
      /(requestedHash|normalizedHash) === TAX_COST_MAP_HASH/.test(demo) &&
      /requestTaxCostMapFocus\(\)/.test(demo) &&
      /route = `\/#\$\{TAX_COST_MAP_HASH\}`/.test(demo),
    "demo_preserves_tax_map_deeplink",
    "/demo#tax-cost-map must preserve the requested tax-cost map destination through demo session creation.",
    { file: rel(path.join(repoRoot, demoPath)) }
  );
  assertBlock(
    /label: "Activity"/.test(portfolio) && /label: "Holdings"/.test(portfolio) && /label: "Risk"/.test(portfolio) &&
      !/label: "What matters"/.test(portfolio) && !/label: "Open questions"/.test(portfolio),
    "portfolio_guided_section_spine",
    "Portfolio sections must read as a guided investor workflow, not raw dashboard modules.",
    { file: rel(path.join(repoRoot, portfolioPath)) }
  );
  assertBlock(
    portfolio.includes('className="portfolioActiveDecisionSummary"') &&
      portfolio.includes("Capital affected") &&
      portfolio.includes('className="portfolioPriorityEvidenceStack"') &&
      portfolio.includes("Why Dawo prioritised it") &&
      performanceSection.includes('className="portfolioPerformanceImpact"') &&
      performanceSection.includes('className="portfolioMeasurementDetails portfolioPerformanceDetails"') &&
      performanceSection.includes("Period change") &&
      workspaceOrganizer.includes("dollarValue?: number | null") &&
      workspaceOrganizer.includes("Position value"),
    "core_surfaces_lead_with_dollar_impact",
    "Portfolio must lead with capital and dollar impact while keeping HHI, beta, Sharpe, and Sortino in detail views.",
    { files: [
      rel(path.join(repoRoot, portfolioPath)),
      rel(path.join(repoRoot, performanceSectionPath)),
      rel(path.join(repoRoot, workspaceOrganizerPath)),
    ] }
  );
  assertBlock(
    workspaceOrganizer.includes("currency?: string | null") &&
      workspaceOrganizer.includes("fmtCurrencyCompact(value, currency || \"USD\", locale || \"en-US\")") &&
      !workspaceOrganizer.includes("formatDollars") &&
      portfolio.includes("currency: displayCurrency") &&
      planScreen.includes("currency: displayCurrency") &&
      opportunities.includes("currency: displayCurrency") &&
      performanceSection.includes("fmtCC(endValue)") &&
      performanceChart.includes("currencySymbol") &&
      analysisTerminal.includes("fmtCC(totalValue * var95)") &&
      stressTestResult.includes("money(-Math.abs(totalLoss))") &&
      !stressTestResult.includes('How your ${Math.round(totalValue)') &&
      historicalReplayResult.includes("tickFormatter={(v) => fmtCC(Number(v))}"),
    "portfolio_currency_follows_account",
    "Portfolio-level capital, performance, risk, research, and decision values must follow the account display currency.",
    { files: [
      rel(path.join(repoRoot, workspaceOrganizerPath)),
      rel(path.join(repoRoot, portfolioPath)),
      rel(path.join(repoRoot, planPath)),
      rel(path.join(repoRoot, opportunitiesPath)),
      rel(path.join(repoRoot, performanceSectionPath)),
      rel(path.join(repoRoot, performanceChartPath)),
      rel(path.join(repoRoot, analysisTerminalPath)),
      rel(path.join(repoRoot, stressTestResultPath)),
      rel(path.join(repoRoot, historicalReplayResultPath)),
    ] }
  );
  assertBlock(
    portfolio.includes("const priorityCandidates = candidates.slice(0, 3)") &&
      portfolio.includes("const reviewCandidates = candidates.slice(3)") &&
      portfolio.includes('aria-label="Top portfolio insights"') &&
      portfolio.includes("addDecisionCandidateToReview") &&
      portfolio.includes("Add to next review") &&
      portfolio.includes("In next review") &&
      planScreen.includes("function DecisionPrioritySwitcher") &&
      planScreen.includes('aria-label="Choose a portfolio decision"') &&
      !planScreen.includes("function DecisionQueue") &&
      analysisTerminal.includes("const needsAttention") &&
      analysisTerminal.includes("Interesting information") &&
      analysisTerminal.includes("Worth inspecting"),
    "top_three_decisions_dominate",
    "The top three decisions must remain dominant, with lower-priority findings separated into a review queue and informational context.",
    { files: [
      rel(path.join(repoRoot, portfolioPath)),
      rel(path.join(repoRoot, planPath)),
      rel(path.join(repoRoot, analysisTerminalPath)),
    ] }
  );
  assertBlock(
    planScreen.includes('className="planDecisionSwitcher"') &&
      planScreen.includes('aria-label="Switch decision priority"') &&
      planScreen.includes("DecisionFocusWorkspace") &&
      planScreen.includes("How strong is the evidence?") &&
      planScreen.includes("What still needs a choice?") &&
      planScreen.includes("Examine the evidence or act when ready") &&
      planScreen.includes("Tax and trading cost are priced after you choose what should change") &&
      planScreen.includes('if (stage !== "lab") void goTo("lab");') &&
      !planScreen.includes("<ActiveDecisionContext"),
    "decisions_has_one_evidence_to_action_workspace",
    "Decisions must keep priority selection, verification, and next steps in one focused workspace without repeating the active insight.",
    { files: [rel(path.join(repoRoot, planPath))] }
  );
  assertBlock(
    !/Save readiness/i.test(decisionImpactPanel) &&
      !/Not chosen yet/i.test(decisionBrief) &&
      decisionImpactPanel.includes('label: "Decision record"') &&
      decisionImpactPanel.includes('deliberateHold ? "No-change case"') &&
      decisionBrief.includes("Choose a position or portfolio mix"),
    "decision_language_is_direct",
    "Decision surfaces must use direct target and record language instead of abstract scope or readiness labels.",
    { files: [
      rel(path.join(repoRoot, decisionImpactPanelPath)),
      rel(path.join(repoRoot, decisionBriefPath)),
    ] }
  );
  assertBlock(
    portfolio.includes("ManualConcentrationCheck") &&
      portfolio.includes("onOpenQuickCheck") &&
      portfolio.includes('variant="app"') &&
      portfolio.includes("Run quick check") &&
      welcome.includes("Run an optional big-position check") &&
      welcome.includes("MANUAL_CHECK_COMPLETED_EVENT") &&
      manualCheck.includes("Open tax-cost map") &&
      manualCheck.includes("Open tax-cost sample"),
    "app_onboarding_manual_quick_check",
    "Authenticated onboarding must offer a manual big-position check before requiring import or broker connection.",
    { files: [rel(path.join(repoRoot, portfolioPath)), rel(path.join(repoRoot, welcomePath)), rel(path.join(repoRoot, manualCheckPath))] }
  );
  assertBlock(
    welcome.includes("Build your first review brief") &&
      welcome.includes("Add your next wealth review") &&
      welcome.includes("getWealthReviewWorkspace") &&
      !welcome.includes("Set your investment goal") &&
      !appLayout.includes("OnboardingConvictionFlow"),
    "onboarding_leads_to_client_review",
    "Authenticated onboarding must lead from holdings into the client-owned wealth review instead of the retired conviction and goal flows.",
    { files: [rel(path.join(repoRoot, welcomePath)), rel(path.join(repoRoot, appLayoutPath))] }
  );
  assertBlock(
    workspaceOrganizer.includes("largestPositionWeightPct") &&
      workspaceOrganizer.includes("hasNoDominantPosition") &&
      reviewWorkspace.includes("canExamine") &&
      reviewWorkspace.includes("Priority changed"),
    "review_priorities_stay_current",
    "Portfolio-wide ranking and saved review priorities must preserve current evidence and never expose a dead Examine action.",
    { files: [rel(path.join(repoRoot, workspaceOrganizerPath)), rel(path.join(repoRoot, reviewWorkspacePath))] }
  );
  assertBlock(
    reviewEngine.includes("_next_review_date") &&
      reviewWorkspace.includes("openAgendaItems") &&
      reviewWorkspace.includes("unresolvedProposals") &&
      reviewWorkspace.includes("Mark agenda ready") &&
      reviewWorkspace.includes("notesDirtyRef") &&
      reviewWorkspace.includes("commitmentDueAt") &&
      !reviewWorkspace.includes('base_currency: "USD"'),
    "review_lifecycle_is_durable",
    "Review readiness, completion, recurrence, authoring, due dates, and currency must be explicit and durable.",
    { file: rel(path.join(repoRoot, reviewWorkspacePath)) }
  );
  assertBlock(
    reviewWorkspace.includes("Confirm source text") &&
      reviewWorkspace.includes("Mark inputs resolved") &&
      reviewWorkspace.includes(".docx") &&
      docContext.includes("_parse_docx") &&
      reviewEngine.includes("due_days is not None") &&
      reviewEngine.includes("cluster:growth-style") &&
      !reviewEngine.includes("behave like one underlying growth exposure"),
    "review_evidence_and_followup_are_honest",
    "Proposal verification, Word ingestion, demo evidence, and due follow-ups must preserve the review's trust boundary.",
    { files: [rel(path.join(repoRoot, reviewWorkspacePath)), rel(path.join(repoRoot, reviewEnginePath)), rel(path.join(repoRoot, docContextPath))] }
  );
  assertBlock(
    portfolio.includes("RevisitTriggerCenter") &&
      tracking.includes("classifySavedRevisitTriggers") &&
      tracking.includes("trigger.stateLabel") &&
      manualConcentration.includes("classifySavedRevisitTriggers") &&
      manualConcentration.includes("state = \"due\"") &&
      revisitCenter.includes("What Dawo is watching for you") &&
      revisitCenter.includes("dueCount"),
    "revisit_triggers_fire_in_product",
    "Saved revisit triggers must surface as due/upcoming/watching in Portfolio and Tracking.",
    { files: [rel(path.join(repoRoot, portfolioPath)), rel(path.join(repoRoot, trackingPath)), rel(path.join(repoRoot, manualConcentrationPath)), rel(path.join(repoRoot, revisitCenterPath))] }
  );
  assertBlock(
    policyStage.includes("decision_record") &&
      policyStage.includes("alternatives_considered") &&
      policyStage.includes("estimated_tax_cost") &&
      policyStage.includes("personal_note") &&
      policyStage.includes("watch_conditions") &&
      policyDocument.includes('title="Evidence used"') &&
      policyDocument.includes('title="Alternatives considered"'),
    "decision_record_is_complete",
    "A saved decision must keep the commitment, evidence, alternatives, tax estimate, date, conditions, and optional personal note.",
    { files: [rel(path.join(repoRoot, policyStagePath)), rel(path.join(repoRoot, policyDocumentPath))] }
  );
  assertBlock(
    workspaceOrganizer.includes('targetKind: "cluster"') &&
      workspaceOrganizer.includes('basis: "classification"') &&
      workspaceOrganizer.includes("does not prove the holdings move as one") &&
      planScreen.includes("proportionalClusterTargets") &&
      planScreen.includes("position_targets: clusterTargets") &&
      policyStage.includes("decision_scope") &&
      policyStage.includes('kind: "cluster_max"'),
    "cluster_scope_survives_full_decision_journey",
    "A classified cluster must retain its named scope, measured relationship, proportional target, saved record, and watch condition.",
    { files: [rel(path.join(repoRoot, workspaceOrganizerPath)), rel(path.join(repoRoot, planPath)), rel(path.join(repoRoot, policyStagePath))] }
  );
  assertBlock(
    decisionWatch.includes('kind === "position_max"') &&
      decisionWatch.includes('kind === "driver_bar"') &&
      decisionWatch.includes('kind === "cluster_max"') &&
      decisionWatch.includes('kind === "tax_date"') &&
      decisionWatch.includes('kind === "review_date"') &&
      opportunities.includes("data-decision-watch-alert") &&
      opportunities.includes("What changed:") &&
      opportunities.includes("Why it matters:") &&
      opportunities.includes("Action now:") &&
      opportunities.includes("No portfolio decision is being monitored yet.") &&
      opportunities.includes("supporting research, not an authored target with conditions") &&
      opportunities.includes("decisionRecordTimeline") &&
      planScreen.includes("DecisionRecordsSurface") &&
      planScreen.includes("if (monitorActive)") &&
      planScreen.includes("onMonitor={openDecisionMonitor}"),
    "decision_monitor_evaluates_conditions",
    "Decisions > Monitor must evaluate saved conditions, preserve their history, and explain the change, relevance, and warranted action.",
    { files: [rel(path.join(repoRoot, decisionWatchPath)), rel(path.join(repoRoot, opportunitiesPath)), rel(path.join(repoRoot, planPath))] }
  );
  assertBlock(
    planScreen.includes("decisionAssistantContext") &&
      decisionWorkspace.includes("assistantContext") &&
      advisorContext.includes("normalizeDecisionAssistantContext") &&
      appLayout.includes("decisionContext: reviewAssistantContext ? undefined : activePlanAssistantContext ?? undefined") &&
      appLayout.includes("reviewContext: reviewAssistantContext ?? undefined") &&
      chatProvider.includes("decisionContext: opts?.decisionContext") &&
      client.includes("payload.decision_context") &&
      copilotPanel.includes("data-ask-dawo-context") &&
      !copilotPanel.includes("Active decision attached") &&
      !advisorContext.includes("research attached") &&
      !advisorContext.includes("tax route attached") &&
      !contextualSuggestions.includes("attached decision context") &&
      !contextualSuggestions.includes("attached evidence") &&
      !contextualSuggestions.includes("attached research") &&
      !contextualSuggestions.includes("attached lot timing"),
    "ask_dawo_inherits_active_decision",
    "Ask Dawo must carry the active decision context silently, while showing only a useful decision anchor and exceptional data gaps.",
    { files: [rel(path.join(repoRoot, planPath)), rel(path.join(repoRoot, decisionWorkspacePath)), rel(path.join(repoRoot, advisorContextPath)), rel(path.join(repoRoot, appLayoutPath)), rel(path.join(repoRoot, chatProviderPath)), rel(path.join(repoRoot, clientPath)), rel(path.join(repoRoot, copilotPanelPath))] }
  );
  assertBlock(
    contextualSuggestions.includes("What changed since I recorded") &&
      contextualSuggestions.includes("Does moving") &&
      contextualSuggestions.includes("Which assumption behind") &&
      contextualSuggestions.includes("Which existing, evidence-backed position") &&
      contextualSuggestions.includes("What am I risking by waiting") &&
      advisorRoute.includes("_format_decision_context") &&
      advisorRoute.includes("SAVED DECISION BASELINE") &&
      advisorRoute.includes("Never invent a target, tax lot") &&
      advisorRoute.includes("lead with the conclusion"),
    "ask_dawo_answers_are_auditable",
    "Decision answers must lead with a conclusion, show supplied arithmetic and evidence, name gaps, compare the saved baseline, and refuse invented decision data.",
    { files: [rel(path.join(repoRoot, contextualSuggestionsPath)), rel(path.join(repoRoot, advisorRoutePath))] }
  );
  const visibleCopilotEntrySource = stripSourceComments([
    commandPalette,
    contextualSuggestions,
    copilotPanel,
    chatEmptyState,
  ].join("\n"));
  const discoveryPatterns = [
    /Screen for stocks/i,
    /Find stocks/i,
    /Top opportunities/i,
    /Best opportunity/i,
    /ideas feed/i,
    /Build me a deployment plan/i,
    /Where should I deploy/i,
    /Where should I lean/i,
    /IPO calendar/i,
    /Best sector right now/i,
    /Sector rotation signals/i,
  ];
  assertBlock(
    discoveryPatterns.every((pattern) => !pattern.test(visibleCopilotEntrySource)) &&
      commandPalette.includes("Set revisit triggers") &&
      contextualSuggestions.includes("Research a holding") &&
      copilotPanel.includes("Do not screen for new stocks") &&
      chatEmptyState.includes("Research what you already own") &&
      chatEmptyState.includes("Place cash inside the plan"),
    "copilot_entry_points_scoped_to_holdings",
    "Visible copilot entry points must stay scoped to holdings, policy, cost, and revisit work rather than stock discovery.",
    { files: [
      rel(path.join(repoRoot, commandPalettePath)),
      rel(path.join(repoRoot, contextualSuggestionsPath)),
      rel(path.join(repoRoot, copilotPanelPath)),
      rel(path.join(repoRoot, chatEmptyStatePath)),
    ] }
  );
  const embeddedAnalysisStart = analysisTerminal.indexOf("if (embedded)");
  const embeddedAnalysisEnd = analysisTerminal.indexOf('<div className="anRoot">', embeddedAnalysisStart);
  const embeddedAnalysis = embeddedAnalysisStart >= 0 && embeddedAnalysisEnd > embeddedAnalysisStart
    ? analysisTerminal.slice(embeddedAnalysisStart, embeddedAnalysisEnd)
    : "";
  assertBlock(
    />Activity<\/h2>/.test(portfolio) &&
      />Holdings<\/h2>/.test(portfolio) &&
      /embedded \? "Exposure map"/.test(analysisTerminal) &&
      /embedded \? "Stress & risk"/.test(analysisTerminal) &&
      !/renderFindings\(\)/.test(embeddedAnalysis),
    "portfolio_body_titles_match_section_nav",
    "Portfolio body section titles must exactly match the updated section menu labels.",
    { files: [rel(path.join(repoRoot, portfolioPath)), rel(path.join(repoRoot, analysisTerminalPath))] }
  );
  const sectionElsStart = portfolio.indexOf("const sectionEls");
  const sectionElsEnd = portfolio.indexOf("const getScrollParents", sectionElsStart);
  const sectionEls = sectionElsStart >= 0 && sectionElsEnd > sectionElsStart
    ? portfolio.slice(sectionElsStart, sectionElsEnd)
    : "";
  const sectionOrder = ["overview", "holdings", "exposure", "risk"]
    .map((id) => sectionEls.indexOf(`id: "${id}"`));
  assertBlock(
    sectionOrder.every((idx) => idx >= 0) &&
      sectionOrder.every((idx, i) => i === 0 || idx > sectionOrder[i - 1]) &&
      /MutationObserver/.test(portfolio) &&
      /getScrollParents/.test(portfolio),
    "portfolio_scroll_spy_tracks_rendered_order",
    "Portfolio scroll-spy must follow the rendered section order and listen to nested app scrollers.",
    { file: rel(path.join(repoRoot, portfolioPath)) }
  );
  assertBlock(
    /Portfolio product-proof visual language/.test(appCss) &&
      /portfolioActiveDecisionLens/.test(appCss) &&
      /portfolioScreen \.perfChartContainer/.test(appCss) &&
      /portfolioScreen \.coverageTableFrame/.test(appCss) &&
      !/PortfolioDecisionHeader/.test(portfolio),
    "portfolio_uses_landing_product_visual_language",
    "Portfolio surfaces must share the landing hero's clean product-proof visual language.",
    { files: [rel(path.join(repoRoot, appCssPath)), rel(path.join(repoRoot, portfolioPath))] }
  );
  assertBlock(
    !/minWidth:\s*6\d\d/.test(cost) && !/minWidth:\s*["']6\d\d/.test(cost),
    "tax_map_no_fixed_wide_table",
    "Tax-cost map must not rely on a fixed 600px+ table width that clips on mobile.",
    { file: rel(path.join(repoRoot, costPath)) }
  );
  assertBlock(
    opportunities.indexOf("<PortfolioResearchStarter") >= 0 &&
      opportunities.indexOf("<ScreenedCandidatesSection") >= 0 &&
      opportunities.indexOf("<PortfolioResearchStarter") < opportunities.indexOf("<ScreenedCandidatesSection"),
    "research_portfolio_cards_before_discovery",
    "Research stocks tab must lead with portfolio-name cards before broader research candidates.",
    { file: rel(path.join(repoRoot, opportunitiesPath)) }
  );
  assertBlock(
    client.includes("/\\/portfolio\\/(xray|risk-analytics|factor-exposure|performance|enriched-holdings)\\b/") &&
      /shouldSuppressFetchFailureToast\(String\(detail\.path/.test(readSource("apps/web/src/components/shared/FetchErrorToast.tsx")),
    "background_fetch_failures_do_not_leak_globally",
    "Background portfolio and plan fetch failures must not show unrelated global connection toasts.",
    { files: [rel(path.join(repoRoot, clientPath)), rel(path.join(repoRoot, "apps/web/src/components/shared/FetchErrorToast.tsx"))] }
  );
  assertBlock(
    decisionWorkspace.includes("DECISION_WORKSPACE_KEY") &&
      planScreen.includes("rememberDecisionWorkspace") &&
      planScreen.includes("targetWeight: decisionImpact.targetSelected") &&
      planScreen.includes("routeYears: selectedRouteChoice?.years") &&
      planScreen.includes("hasRecord: decisionRecordSignal.hasRecord") &&
      planScreen.includes("setSelectedRouteChoice(acceptedRoute as RouteChoice)") &&
      opportunities.includes("rememberDecisionWorkspace") &&
      opportunities.includes("accepted_route"),
    "decision_context_persists_across_surfaces",
    "The active decision, target, route, and record state must survive navigation across the core journey.",
    { files: [rel(path.join(repoRoot, decisionWorkspacePath)), rel(path.join(repoRoot, planPath)), rel(path.join(repoRoot, opportunitiesPath))] }
  );
  assertBlock(
    planScreen.includes('channel: "decision_evidence"') &&
      symbolPage.includes("data-decision-research-context") &&
      symbolPage.includes("Return to Decisions") &&
      appLayout.includes("window.location.hash = target") &&
      appLayout.includes("routeForView(returnView)"),
    "decision_research_round_trip",
    "Research opened from a decision must retain the decision question and provide a reliable return path.",
    { files: [rel(path.join(repoRoot, planPath)), rel(path.join(repoRoot, symbolPagePath)), rel(path.join(repoRoot, appLayoutPath))] }
  );
  assertBlock(
    symbolPage.includes("decision={context?.decision}") &&
      consultation.includes("data-decision-evidence-brief") &&
      consultation.includes("Does the evidence justify owning this much?") &&
      consultation.includes("What current price requires") &&
      consultation.includes("What the latest reported result delivered") &&
      consultation.includes("Did the evidence clear the bar?") &&
      consultation.includes("What could invalidate this conclusion") &&
      consultation.includes("How the evidence affects proposed size") &&
      consultation.includes("When new evidence is expected") &&
      consultation.includes("Source:") &&
      consultation.includes("Period:") &&
      consultation.includes("Checked:") &&
      forensics.includes('data-testid="forensic-interpretation"') &&
      forensics.includes("This is a screening heuristic, not proof of manipulation") &&
      forensics.includes("Inspect next"),
    "decision_specific_research_contract",
    "Decision research must answer the sizing question with six sourced steps, and forensic warnings must explain their signal, limitation, and next inspection.",
    { files: [rel(path.join(repoRoot, consultationPath)), rel(path.join(repoRoot, symbolPagePath)), rel(path.join(repoRoot, forensicsPath))] }
  );
  assertBlock(
    researchReadCache.includes("readCachedResearchRead") &&
      consultation.includes("This read is temporarily unavailable") &&
      consultation.includes("Retry read") &&
      consultation.includes("Showing the last saved read") &&
      !consultation.includes("The consultation could not be loaded:") &&
      client.includes("/\\/engines\\/drivers\\/[^/]+$/") &&
      client.includes("/\\/engines\\/etf-reference\\//"),
    "research_failure_is_recoverable",
    "A transient research failure must fall back to a labeled saved read or a retryable state without leaking raw fetch errors.",
    { files: [rel(path.join(repoRoot, researchReadCachePath)), rel(path.join(repoRoot, consultationPath)), rel(path.join(repoRoot, clientPath))] }
  );

  const authProvider = readSource(authProviderPath);
  const authLoader = readSource(authLoaderPath);
  const home = readSource(homePath);
  assertBlock(
    authProvider.includes("clearDemoAuth();") &&
      authProvider.includes('window.dispatchEvent(new Event("dawo-demo-ended"))') &&
      authLoader.includes('sessionStorage.getItem("dawo_demo_active") && localStorage.getItem("dawo_demo_token")') &&
      !authLoader.includes('if (localStorage.getItem("dawo_demo_token")) return true'),
    "demo_exit_source_invariant",
    "Demo exit must clear demo auth and the app loader must not restore token-only demo state.",
    { files: [rel(path.join(repoRoot, authProviderPath)), rel(path.join(repoRoot, authLoaderPath))] }
  );
  assertBlock(
    home.includes('id="dawo-public-landing-root"') &&
      authLoader.includes('landing.setAttribute("aria-hidden", "true")') &&
      authLoader.includes('landing.setAttribute("inert", "")'),
    "landing_inert_when_app_active",
    "Public landing DOM must become inert and aria-hidden when the authenticated app shell is active.",
    { files: [rel(path.join(repoRoot, homePath)), rel(path.join(repoRoot, authLoaderPath))] }
  );

  const productContract = readSource(productContractPath);
  assertBlock(
    productContract.includes("Prepare for every wealth review with the full portfolio picture.") &&
      productContract.includes("Dawo shows what deserves attention, helps you examine your adviser's proposals against the evidence, and keeps every decision and follow-up attached to the portfolio.") &&
      productContract.includes("Your client-owned decision system before, during, and after every wealth review.") &&
      !/Investment research that shows its work|Know your true exposure, tax cost|Know what you own|shows it math|shows it work/.test(productContract),
    "landing_source_current_copy",
    "Product contract must contain the current advised-wealth review copy and no retired tagline variants.",
    { file: rel(path.join(repoRoot, productContractPath)) }
  );
  const landing = readSource(landingPath);
  const taxReview = readSource(taxReviewPath);
  assertBlock(
    taxReview.includes('status: "beta_unreviewed"') &&
      taxReview.includes("has not yet completed independent professional review") &&
      landing.includes("TAX_PATH_REVIEW") &&
      readSource("apps/web/src/components/plan/PathStage.tsx").includes("TAX_PATH_REVIEW"),
    "tax_review_boundary_visible",
    "Beta tax routes must disclose the outstanding professional-review boundary on landing and in the live route comparison.",
    { files: [rel(path.join(repoRoot, taxReviewPath)), rel(path.join(repoRoot, landingPath))] }
  );
  assertBlock(
    landing.includes('className="landingDecisionQueue"') &&
      landing.includes("SAMPLE_DECISION_QUEUE.map") &&
      landing.includes('className="landingDecisionPreview"') &&
      landing.includes("Adviser proposal") &&
      landing.includes("3 inputs unresolved") &&
      landing.indexOf('title: "META · 25.8%"') < landing.indexOf('title: "Growth style · 43.8%"') &&
      landing.includes("0.01 average correlation does not show one trade") &&
      !landing.includes("Growth exposure · 42.3%") &&
      landing.includes("Open sample review") &&
      !landing.includes("/dawo-landing-hero.png") &&
      !landing.includes("/dawo-landing-hero-mobile.png") &&
      !landing.includes("/dawo-valuation-hero.png"),
    "landing_hero_product_system_visual",
    "Landing must render the current review workspace and ranked agenda without stale screenshots.",
    { file: rel(path.join(repoRoot, landingPath)) }
  );
  const expectations = readSource(expectationsPath);
  assertBlock(
    !/v\{m\.rederived\.from_version\}|earlier days measured a different line|v\d+\s*→\s*v\d+/i.test(expectations),
    "public_read_no_internal_version_copy",
    "Public reads must not expose raw model-version language in investor-facing copy.",
    { file: rel(path.join(repoRoot, expectationsPath)) }
  );
  assertBlock(
    appLayout.includes("mobileAskDock") &&
      appLayout.includes("mobileContentZone") &&
      appLayout.includes('aria-hidden={!isMobileViewport}') &&
      appLayout.includes('data-active-surface={isMobileViewport ? "mobile" : undefined}'),
    "mobile_source_visual_readiness_contract",
    "Mobile app shell must keep one active surface and the persistent Ask Dawo dock.",
    { file: rel(path.join(repoRoot, appLayoutPath)) }
  );
}

async function dismissCookieBanner(page) {
  const cookieBanner = () => page.getByRole("dialog", { name: "Cookie preferences" });
  const essentialOnlyButton = () => cookieBanner()
    .getByRole("button", { name: "Essential only", exact: true });
  const appeared = await essentialOnlyButton().waitFor({ state: "visible", timeout: 5_000 })
    .then(() => true)
    .catch(() => false);
  if (!appeared) return;

  let lastClickError = null;
  for (const settleMs of [1_000, 2_500, 5_000]) {
    const stillVisible = await cookieBanner().isVisible().catch(() => false);
    if (!stillVisible) return;

    try {
      // Hydration can replace the server-rendered banner node. Reacquire the
      // locator on each attempt so a transient detachment does not fail a release.
      await essentialOnlyButton().click({ timeout: 5_000 });
      lastClickError = null;
    } catch (error) {
      lastClickError = error;
      const disappeared = !(await cookieBanner().isVisible().catch(() => false));
      if (disappeared) return;
      await page.waitForTimeout(250);
      continue;
    }

    const dismissed = await cookieBanner().waitFor({ state: "hidden", timeout: settleMs })
      .then(() => true)
      .catch(() => false);
    if (dismissed) return;
    await page.waitForTimeout(250);
  }

  const suffix = lastClickError instanceof Error ? ` Last click error: ${lastClickError.message}` : "";
  throw new Error(`Cookie preferences remained visible after choosing Essential only.${suffix}`);
}

async function checkBrowserJourneys() {
  let playwright = null;
  try {
    playwright = await import("playwright");
  } catch (error) {
    const detail = {
      reason: "playwright_not_installed",
      requireBrowserJourney,
      install: "Run npm ci and npx playwright install chromium before the product release gate.",
    };
    if (requireBrowserJourney) {
      issue("blocker", "browser_journey_unavailable", "Browser journey gate is required but Playwright is unavailable.", detail);
    } else {
      pass("browser_journey_optional_unavailable", "Browser journey gate is optional in this environment; source and API journey gates still ran.", detail);
    }
    return;
  }

  const browser = await playwright.chromium.launch({ headless: true });
  try {
    const desktop = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const page = await desktop.newPage();
    await page.goto(`${siteBase}/`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await page.getByText(/Prepare for every wealth review with the full portfolio picture/i).first().waitFor({ timeout: 15_000 });
    await dismissCookieBanner(page);
    pass("journey_landing_desktop", "Desktop landing renders the current product promise.");

    await page.goto(`${siteBase}/demo#${TAX_COST_MAP_HASH}`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await page.locator('[data-tax-cost-map-ready="true"]:visible').first().waitFor({ timeout: 30_000 });
    await dismissCookieBanner(page);
    const demoTaxUrl = page.url();
    assertBlock(
      demoTaxUrl.includes(`#${TAX_COST_MAP_HASH}`),
      "journey_demo_tax_map_deeplink",
      "/demo#tax-cost-map must land directly on a ready tax-cost map.",
      { url: demoTaxUrl }
    );

    await page.getByRole("button", { name: /Exit demo/i }).first().click({ timeout: 10_000 });
    await page.waitForURL((url) => url.origin === new URL(siteBase).origin && url.pathname === "/" && !url.hash, { timeout: 15_000 });
    pass("journey_demo_exit", "Demo exit returns to the public landing without looping.");
    await desktop.close();

    const reviewDesktop = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const reviewPage = await reviewDesktop.newPage();
    await reviewPage.goto(`${siteBase}/demo#review`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await dismissCookieBanner(reviewPage);
    const reviewPriority = reviewPage.locator(".reviewItem:visible").filter({ hasText: /Growth style is 44%/i }).first();
    await reviewPriority.waitFor({ timeout: 30_000 });
    const reviewText = await reviewPage.locator(".reviewWorkspace:visible").first().innerText();
    assertBlock(
      !/High Growth exposure is 42%|behave like one underlying growth exposure/i.test(reviewText),
      "journey_review_agenda_current",
      "Live Review preparation must not expose the retired cluster claim.",
      { excerpt: reviewText.slice(0, 1200) }
    );
    await reviewPriority.getByRole("button", { name: "Examine", exact: true }).click({ timeout: 15_000 });
    await reviewPage.waitForURL((url) => url.hash === "#strategy", { timeout: 15_000 });
    await reviewPage.getByText(/How strong is the evidence\?/i).filter({ visible: true }).first().waitFor({ timeout: 20_000 });
    pass("journey_review_priority_examine", "A current Review agenda priority opens its evidence workspace without losing context.");
    await reviewDesktop.close();

    const journeyDesktop = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const journeyPage = await journeyDesktop.newPage();
    await journeyPage.goto(`${siteBase}/demo`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await dismissCookieBanner(journeyPage);
    const metaInsight = journeyPage.locator('.portfolioDecisionCard[data-candidate-id="single:META"]:visible').first();
    await metaInsight.waitFor({ timeout: 30_000 });
    const metaAction = metaInsight.locator("button:visible").filter({ hasText: /^(Examine|Selected)$/ }).first();
    await metaAction.waitFor({ timeout: 15_000 });
    if ((await metaAction.textContent())?.trim() === "Examine") {
      await metaAction.click();
    }
    const testDecision = journeyPage.locator(".portfolioActiveDecisionActions button:visible").filter({ hasText: /^Test the decision/ }).first();
    await testDecision.waitFor({ timeout: 15_000 });
    await testDecision.click();

    const chooseSize = journeyPage.locator("button:visible").filter({ hasText: /^Choose intentional size$/ }).first();
    await chooseSize.waitFor({ timeout: 30_000 });
    await chooseSize.click();

    const targetInput = journeyPage.locator('input[aria-label="META target size number"]:visible').first();
    await targetInput.waitFor({ timeout: 20_000 });
    await targetInput.fill("15");
    await targetInput.press("Enter");
    await journeyPage.getByText(/15\.0% target/i).filter({ visible: true }).first().waitFor({ timeout: 15_000 });
    const targetText = await journeyPage.locator('[data-active-surface="desktop"]:visible, .desktopMainCol:visible').first().innerText();
    assertBlock(
      /Dollars kept/i.test(targetText) && /would be freed up/i.test(targetText) && /Tax cost at target/i.test(targetText) && /30% name drawdown/i.test(targetText),
      "journey_target_impact_visible",
      "Changing the META target must immediately show dollars moved, estimated tax, and downside impact."
    );

    const openResearch = journeyPage.locator("button:visible").filter({ hasText: /^Open META research/ }).first();
    await openResearch.waitFor({ timeout: 15_000 });
    await openResearch.click();
    await journeyPage.locator('[data-decision-research-context]:visible').first().waitFor({ timeout: 75_000 });
    await journeyPage.getByText(/Current target: 15%/i).filter({ visible: true }).first().waitFor({ timeout: 15_000 });
    const evidenceBrief = journeyPage.locator('[data-decision-evidence-brief]:visible').first();
    await evidenceBrief.waitFor({ timeout: 75_000 });
    const evidenceBriefText = await evidenceBrief.innerText();
    assertBlock(
      /Does the evidence justify owning this much\?/i.test(evidenceBriefText) &&
        /What current price requires/i.test(evidenceBriefText) &&
        /Did the evidence clear the bar\?/i.test(evidenceBriefText) &&
        /Current position [\d.]+% · Proposed target 15\.0%/i.test(evidenceBriefText) &&
        /Source:/i.test(evidenceBriefText) &&
        /Period:/i.test(evidenceBriefText) &&
        /Checked:/i.test(evidenceBriefText),
      "journey_decision_evidence_brief",
      "Live research must translate the sourced operating evidence into the active 15% portfolio decision.",
      { excerpt: evidenceBriefText.slice(0, 1200) }
    );
    const researchUrl = journeyPage.url();
    assertBlock(
      researchUrl.includes("#symbol/META"),
      "journey_decision_research_context",
      "Decision research must open META with the active 15% target attached.",
      { url: researchUrl }
    );

    const returnToDecision = journeyPage.locator("button:visible").filter({ hasText: /Return to Decisions/ }).first();
    await returnToDecision.click({ timeout: 15_000 });
    await journeyPage.waitForURL((url) => url.hash === "#strategy", { timeout: 20_000 });
    const restoredTargetInput = journeyPage.locator('input[aria-label="META target size number"]:visible').first();
    await restoredTargetInput.waitFor({ state: "visible", timeout: 20_000 });
    assertBlock(
      await restoredTargetInput.inputValue() === "15",
      "journey_research_round_trip_preserves_target",
      "Returning from research must preserve the active META target."
    );

    const priceTarget = journeyPage.locator("button:visible").filter({ hasText: /^Price 15% as the target$/ }).first();
    await priceTarget.click({ timeout: 15_000 });
    const useRoute = journeyPage.locator("button:visible").filter({ hasText: /^Use this route$/ }).first();
    await useRoute.waitFor({ timeout: 40_000 });
    await useRoute.click();
    const continueToRecord = journeyPage.locator("button:visible").filter({ hasText: /^Save decision/ }).first();
    await continueToRecord.click({ timeout: 15_000 });

    const rationale = journeyPage.locator('textarea[aria-label="Decision rationale"]:visible').first();
    await rationale.waitFor({ timeout: 20_000 });
    await rationale.fill("Keep META below 15% so one company cannot dominate the portfolio.");
    const revisit = journeyPage.locator("button:visible").filter({ hasText: /META rises above/ }).first();
    await revisit.click({ timeout: 15_000 });
    const saveDecision = journeyPage.locator("button:visible").filter({ hasText: /^Save decision$/ }).first();
    await saveDecision.click({ timeout: 15_000 });
    await journeyPage.getByText(/Saved\. Monitor uses these conditions\./i).filter({ visible: true }).first().waitFor({ timeout: 30_000 });
    await journeyPage.reload({ waitUntil: "domcontentloaded", timeout: 30_000 });
    await journeyPage.getByText(/Saved\. Monitor uses these conditions\./i).filter({ visible: true }).first().waitFor({ timeout: 30_000 });
    const openFollowUp = journeyPage.getByRole("button", { name: "Follow-up", exact: true }).filter({ visible: true }).first();
    await openFollowUp.click({ timeout: 15_000 });
    await journeyPage.waitForURL((url) => url.hash === "#decisions/monitor", { timeout: 15_000 });
    const monitorAlert = journeyPage.locator("[data-decision-watch-alert]:visible").first();
    await monitorAlert.waitFor({ timeout: 30_000 });
    const monitorText = await journeyPage.locator('[data-active-surface="desktop"]:visible, .desktopMainCol:visible').first().innerText();
    assertBlock(
      /I will hold META at no more than 15\.0% of this portfolio/i.test(monitorText) &&
        /What changed:/i.test(monitorText) &&
        /Why it matters:/i.test(monitorText) &&
        /Action now:/i.test(monitorText),
      "journey_saved_record_drives_monitor",
      "The durable META record must reopen in Review > Follow-up with a condition-specific change, relevance, and action read.",
      { excerpt: monitorText.slice(0, 1400) }
    );
    pass(
      "journey_portfolio_to_monitor_complete",
      "Desktop demo completes Portfolio to target to research to compare to a saved Follow-up record, and the record survives reload."
    );
    await journeyDesktop.close();

    const mobile = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
      deviceScaleFactor: 2,
    });
    const mpage = await mobile.newPage();
    await mpage.goto(`${siteBase}/`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await mpage.getByText(/Prepare for every wealth review with the full portfolio picture/i).first().waitFor({ timeout: 15_000 });
    const overflow = await mpage.evaluate(() => Math.max(0, document.documentElement.scrollWidth - document.documentElement.clientWidth));
    assertBlock(overflow <= 2, "journey_mobile_landing_no_overflow", "Mobile landing must not horizontally overflow.", { overflow });
    await mpage.goto(`${siteBase}/demo`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await mpage.locator(".mobileAskDock, .mobileChatScreenActive").first().waitFor({ timeout: 30_000 });
    pass("journey_mobile_demo_chat_entry", "Mobile demo exposes the persistent Dawo chat entry.");
    await mpage.goto(`${siteBase}/demo#portfolio`, { waitUntil: "domcontentloaded", timeout: 30_000 });
    await mpage.getByText(/The insights most likely to change a decision/i).first().waitFor({ timeout: 30_000 });
    const chatCoveringPortfolio = await mpage.locator(".mobileChatScreenActive").count();
    assertBlock(chatCoveringPortfolio === 0, "journey_mobile_portfolio_deeplink_visible", "Mobile #portfolio must open the portfolio surface instead of persisted chat.", { chatCoveringPortfolio });
    await mobile.close();
  } catch (error) {
    issue("blocker", "browser_journey_failed", "Live browser product journey failed.", {
      error: error?.stack || error?.message || String(error),
    });
  } finally {
    await browser.close().catch(() => {});
  }
}

async function main() {
  await checkLiveLanding().catch((error) => {
    issue("blocker", "landing_live_fetch", "Live landing page must be reachable.", { error: error.message });
  });
  try {
    checkSourceProductShape();
  } catch (error) {
    issue("blocker", "source_shape_gate_crashed", "Source product-shape gate crashed.", { error: error.stack || error.message });
  }
  await checkBrowserJourneys().catch((error) => {
    issue("blocker", "browser_journey_gate_crashed", "Browser journey gate crashed.", { error: error.stack || error.message });
  });
  await checkDemoApiAndReads().catch((error) => {
    issue("blocker", "demo_api_gate_crashed", "Demo API gate crashed.", { error: error.stack || error.message });
  });

  const result = {
    ok: blockers.length === 0,
    checked_at: new Date().toISOString(),
    as_of: asOf.toISOString().slice(0, 10),
    apiBase,
    siteBase,
    thresholds: {
      maxCoreMs,
      maxReadMs,
      warnTaxMs,
      blockTaxMs,
      maxTaxUsefulReadyMs,
      maxDriverPrintAgeDays,
      maxLowAnalyticalFlags,
      fetchTimeoutMs,
      requireBrowserJourney,
    },
    counts: {
      blockers: blockers.length,
      warnings: warnings.length,
      passes: passes.length,
    },
    measurements,
    readiness: blockers.length === 0 && warnings.length === 0 ? "beta_ready" : "not_ready",
    blockers,
    warnings,
    passes,
  };

  console.log(JSON.stringify(result, null, 2));
  if (!result.ok) process.exitCode = 1;
}

main();
