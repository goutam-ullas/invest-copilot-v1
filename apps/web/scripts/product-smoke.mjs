#!/usr/bin/env node

const apiBase = (process.env.DAWO_API_BASE || "https://api-morning-silence-6501.fly.dev").replace(/\/+$/, "");
const maxCoreMs = Number(process.env.DAWO_SMOKE_MAX_CORE_MS || 6000);

async function timed(label, fn) {
  const started = Date.now();
  try {
    const value = await fn();
    return { label, ok: true, ms: Date.now() - started, value };
  } catch (error) {
    return { label, ok: false, ms: Date.now() - started, error };
  }
}

async function jsonFetch(path, init = {}) {
  const response = await fetch(`${apiBase}${path}`, {
    ...init,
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
    throw new Error(`${response.status} ${message}`);
  }
  return body;
}

async function authJson(path, token, init = {}) {
  return jsonFetch(path, {
    ...init,
    headers: {
      ...(init.headers || {}),
      authorization: `Bearer ${token}`,
    },
  });
}

function assert(condition, message, detail) {
  if (!condition) {
    const error = new Error(message);
    error.detail = detail;
    throw error;
  }
}

async function run() {
  const demo = await timed("demo-session", () => jsonFetch("/auth/demo-session", { method: "POST" }));
  assert(demo.ok, "demo session failed", demo.error);
  const token = demo.value?.access_token;
  assert(token, "demo session did not return an access token", demo.value);

  const metrics = timed("portfolio metrics", () => authJson("/portfolio/metrics?window=year", token));
  const holdings = timed("enriched holdings", () => authJson("/portfolio/enriched-holdings", token));
  const core = await Promise.all([metrics, holdings]);
  for (const result of core) {
    assert(result.ok, `${result.label} failed`, result.error);
    assert(result.ms <= maxCoreMs, `${result.label} exceeded ${maxCoreMs}ms`, { ms: result.ms });
  }
  const holdingsCount = core[1].value?.holdings?.length ?? 0;
  assert(holdingsCount >= 8, "demo holdings did not load", { holdingsCount });

  const tax = await timed("tax-cost map", () => authJson("/transition/position/tax-cost-map", token, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ symbol: "META" }),
  }));
  assert(tax.ok, "tax-cost map failed", tax.error);
  assert(tax.value?.ok === true, "tax-cost map returned a degraded response", tax.value);
  assert((tax.value?.frontier?.length ?? 0) >= 4, "tax-cost map frontier is missing", tax.value);
  const coverage = Number(tax.value?.data_quality?.lot_coverage ?? 0);
  assert(coverage >= 0.95, "tax-cost map lot coverage is unexpectedly low", tax.value?.data_quality);

  const summary = {
    apiBase,
    demoMs: demo.ms,
    core: Object.fromEntries(core.map((r) => [r.label, r.ms])),
    holdingsCount,
    taxMapMs: tax.ms,
    taxCoverage: coverage,
    taxFrontierRows: tax.value.frontier.length,
  };
  console.log(JSON.stringify({ ok: true, summary }, null, 2));
}

run().catch((error) => {
  console.error(JSON.stringify({
    ok: false,
    error: error.message,
    detail: error.detail || null,
  }, null, 2));
  process.exit(1);
});
