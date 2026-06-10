import { useState, useMemo } from "react";
import { ScrollView, View, ActivityIndicator, Pressable, StyleSheet } from "react-native";
import { useLocalSearchParams, useRouter, Stack } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import {
  analystResearch, stockPriceHistory, stockForensic, stockForwardModel,
  fetchFinancialsHistory, fetchGuidanceTrajectory,
  type AnalystResearchResponse,
} from "@dawo/core";
import { CartesianChart, Line, useChartPressState } from "victory-native";
import { Circle } from "@shopify/react-native-skia";
import { radius, space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button, useTheme, TabSelector } from "../../ui";
import { Sparkline } from "../../components/Sparkline";
import { viewTone, money, pctRatio, pctValue, type Tone } from "../../lib/verdict";

const pct = (v?: number | null) => pctRatio(v);
const pctRaw = (v?: number | null) => pctValue(v, 1);

type SymbolTab = "overview" | "valuation" | "quality" | "catalysts";
const SYMBOL_TABS = [
  { key: "overview" as const, label: "Overview" },
  { key: "valuation" as const, label: "Valuation" },
  { key: "quality" as const, label: "Quality" },
  { key: "catalysts" as const, label: "Catalysts" },
];

const PRICE_WINDOWS = [
  { key: "1d", label: "1D" },
  { key: "week", label: "1W" },
  { key: "month", label: "1M" },
  { key: "3m", label: "3M" },
  { key: "year", label: "1Y" },
  { key: "3y", label: "3Y" },
  { key: "5y", label: "5Y" },
];

export default function SymbolScreen() {
  const t = useTheme();
  const router = useRouter();
  const { ticker } = useLocalSearchParams<{ ticker: string }>();
  const symbol = (ticker ?? "").toUpperCase();
  const [activeTab, setActiveTab] = useState<SymbolTab>("overview");

  const q = useQuery({
    queryKey: ["analyst", "research", symbol],
    queryFn: () => analystResearch(symbol),
    enabled: !!symbol,
  });

  const data: AnalystResearchResponse | undefined = q.data;
  const r = data?.research ?? null;
  const view = viewTone(r?.view);

  return (
    <Screen edges={[]}>
      <Stack.Screen options={{ title: symbol }} />
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        {/* Header */}
        <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
          <Txt variant="display" weight="800">{symbol}</Txt>
          {r ? <Pill tone={view.tone}>{view.label}</Pill> : null}
        </View>

        {/* Price chart — always visible */}
        <HeroPriceChart symbol={symbol} />

        {/* Inner tabs */}
        <TabSelector
          tabs={SYMBOL_TABS}
          selected={activeTab}
          onSelect={setActiveTab as (k: string) => void}
        />

        {/* Tab content */}
        {activeTab === "overview" ? (
          <OverviewTab data={data} r={r} loading={q.isLoading} error={q.isError} errorObj={q.error} symbol={symbol} router={router} />
        ) : activeTab === "valuation" ? (
          <ValuationTab symbol={symbol} data={data} r={r} />
        ) : activeTab === "quality" ? (
          <QualityTab symbol={symbol} />
        ) : (
          <CatalystsTab data={data} />
        )}

        <Button
          title={`Ask the Analyst about ${symbol}`}
          variant="secondary"
          onPress={() => router.push(`/chat?ask=${encodeURIComponent(`What's your take on ${symbol}?`)}&symbol=${symbol}`)}
        />
      </ScrollView>
    </Screen>
  );
}

/* ── Hero Price Chart (victory-native) ────────────────────────────── */

function HeroPriceChart({ symbol }: { symbol: string }) {
  const t = useTheme();
  const [window, setWindow] = useState("year");
  const [showSpy, setShowSpy] = useState(false);

  const q = useQuery({
    queryKey: ["price-history", symbol, window],
    queryFn: () => stockPriceHistory(symbol, window),
    enabled: !!symbol,
  });

  const { state: pressState, isActive } = useChartPressState({
    x: 0,
    y: { price: 0, spy: 0 },
  });

  const { chartData, dates, hasSpy } = useMemo(() => {
    if (!q.data) return { chartData: [] as { idx: number; price: number; spy: number }[], dates: [] as string[], hasSpy: false };
    const prices = q.data.price_series ?? [];
    const spyRet = q.data.spy_return_series ?? [];
    const ds = q.data.dates ?? [];
    const hs = spyRet.some(v => v != null);
    const basePrice = prices[0] ?? 1;
    return {
      chartData: prices.map((p, i) => ({
        idx: i,
        price: p,
        spy: hs && spyRet[i] != null ? basePrice * (1 + (spyRet[i] ?? 0)) : p,
      })),
      dates: ds,
      hasSpy: hs,
    };
  }, [q.data]);

  const current = q.data?.current_price ?? null;
  const totalReturn = q.data?.total_return_pct ?? null;
  const up = typeof totalReturn === "number" ? totalReturn >= 0 : undefined;
  const activeIdx = isActive ? Math.round(pressState.matchedIndex.value) : -1;

  return (
    <Card>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
        <View>
          <Txt variant="caption" tone="muted">
            {isActive && activeIdx >= 0 && activeIdx < dates.length
              ? formatShortDate(dates[activeIdx])
              : "Price"}
          </Txt>
          <Txt variant="title" weight="800">
            {isActive && activeIdx >= 0 && activeIdx < chartData.length
              ? money(chartData[activeIdx]?.price)
              : money(current)}
          </Txt>
        </View>
        <View style={{ alignItems: "flex-end" }}>
          <Txt variant="caption" tone="muted">
            Return ({PRICE_WINDOWS.find(w => w.key === window)?.label})
          </Txt>
          <Txt variant="label" weight="800" tone={up === undefined ? "warn" : up ? "good" : "bad"}>
            {pctRaw(totalReturn)}
          </Txt>
        </View>
      </View>

      {q.isLoading ? (
        <View style={{ height: 160, alignItems: "center", justifyContent: "center" }}>
          <ActivityIndicator color={t.accent} />
        </View>
      ) : chartData.length >= 2 ? (
        <View style={{ height: 160 }}>
          <CartesianChart
            data={chartData}
            xKey="idx"
            yKeys={showSpy && hasSpy ? ["price", "spy"] : ["price"]}
            chartPressState={pressState}
            padding={{ left: 0, right: 0, top: 8, bottom: 0 }}
          >
            {({ points }) => (
              <>
                <Line points={points.price} color={up ? t.toneGood : t.toneBad} strokeWidth={2} curveType="natural" connectMissingData />
                {showSpy && hasSpy && points.spy ? (
                  <Line points={points.spy} color={t.muted} strokeWidth={1.5} curveType="natural" connectMissingData />
                ) : null}
                <Circle cx={pressState.x.position} cy={pressState.y.price.position} r={4} color={t.accent} />
              </>
            )}
          </CartesianChart>
        </View>
      ) : (
        <View style={{ height: 80, alignItems: "center", justifyContent: "center" }}>
          <Txt variant="caption" tone="muted">No price history</Txt>
        </View>
      )}

      {hasSpy ? (
        <Pressable
          onPress={() => setShowSpy(s => !s)}
          style={{ flexDirection: "row", alignItems: "center", gap: 6, marginTop: 8, marginBottom: 4 }}
        >
          <View style={{
            width: 10, height: 10, borderRadius: 5,
            backgroundColor: showSpy ? t.muted : "transparent",
            borderWidth: 1, borderColor: t.muted,
          }} />
          <Txt variant="caption" tone="muted">vs SPY</Txt>
        </Pressable>
      ) : null}

      <TabSelector
        tabs={PRICE_WINDOWS}
        selected={window}
        onSelect={setWindow}
      />
    </Card>
  );
}

/* ── Overview Tab ─────────────────────────────────────────────────── */

function OverviewTab({
  data, r, loading, error, errorObj, symbol, router,
}: {
  data: AnalystResearchResponse | undefined;
  r: any;
  loading: boolean;
  error: boolean;
  errorObj: unknown;
  symbol: string;
  router: ReturnType<typeof useRouter>;
}) {
  const upside = data?.upside_pct ?? r?.upside_pct ?? null;
  const thesis = data?.narrative?.thesis ?? r?.thesis ?? null;
  const whyNow = data?.why_now ?? r?.why_now ?? null;
  const scen = data?.scenarios ?? null;
  const tr = data?.target_range ?? r?.target_range ?? null;

  if (loading) {
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <ActivityIndicator color="#1A8FD4" />
        <Txt tone="muted" variant="small">Loading research…</Txt>
      </View>
    );
  }

  if (error || !r) {
    return (
      <Card>
        <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>
          {error ? "Couldn't load research" : "No research yet"}
        </Txt>
        <Txt tone="muted" variant="small">
          {error
            ? `Request failed — ${String((errorObj as Error)?.message ?? "error")}.`
            : "Dawo hasn't published a verdict for this symbol yet."}
        </Txt>
      </Card>
    );
  }

  return (
    <>
      <Section title="Verdict">
        <Card>
          <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
            <View>
              <Txt variant="caption" tone="muted">Conviction</Txt>
              <Txt variant="title" weight="800">{r.conviction ?? "—"}</Txt>
            </View>
            <View style={{ alignItems: "flex-end" }}>
              <Txt variant="caption" tone="muted">Upside</Txt>
              <Txt variant="title" weight="800" tone={typeof upside === "number" && upside >= 0 ? "good" : "bad"}>
                {pct(upside)}
              </Txt>
            </View>
          </View>
        </Card>
      </Section>

      {scen ? (
        <Section title="Scenario valuation">
          <Card>
            <ScenarioRow label="Bear" tone="bad" price={scen.bear?.price} triggers={scen.bear?.triggers} />
            <ScenarioRow label="Base" tone="warn" price={scen.base?.price} triggers={scen.base?.triggers} />
            <ScenarioRow label="Bull" tone="good" price={scen.bull?.price} triggers={scen.bull?.triggers} />
          </Card>
        </Section>
      ) : tr ? (
        <Section title="Targets">
          <Card>
            <Txt tone="muted" variant="small">
              Range {money(tr.target_low)} – {money(tr.target_high)} · base {money(tr.target_base)}
            </Txt>
          </Card>
        </Section>
      ) : null}

      {whyNow ? (
        <Section title="Why now">
          <Card><Txt variant="small">{whyNow}</Txt></Card>
        </Section>
      ) : null}

      {thesis ? (
        <Section title="Thesis">
          <Card><Txt variant="small" style={{ lineHeight: 21 }}>{thesis}</Txt></Card>
        </Section>
      ) : null}

      {data?.narrative?.catalysts?.length ? (
        <Section title="Catalysts">
          <Card>
            {data.narrative.catalysts.slice(0, 5).map((c, i) => (
              <Txt key={i} variant="small" tone="muted" style={{ marginBottom: 4 }}>• {c}</Txt>
            ))}
          </Card>
        </Section>
      ) : null}
    </>
  );
}

/* ── Valuation Tab ────────────────────────────────────────────────── */

function ValuationTab({
  symbol, data, r,
}: {
  symbol: string;
  data: AnalystResearchResponse | undefined;
  r: any;
}) {
  const t = useTheme();
  const fwdQ = useQuery({
    queryKey: ["forward-model", symbol],
    queryFn: () => stockForwardModel(symbol),
    enabled: !!symbol,
  });

  const scen = data?.scenarios ?? null;
  const current = data?.research?.target_range?.target_base ?? null;
  const fwd = fwdQ.data;

  return (
    <>
      {/* Scenario bars */}
      {scen ? (
        <Section title="Scenario range">
          <Card>
            <ScenarioBar scenarios={scen} current={current} theme={t} />
          </Card>
        </Section>
      ) : null}

      {/* Forward model */}
      {fwdQ.isLoading ? (
        <Card>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <ActivityIndicator size="small" color={t.accent} />
            <Txt tone="muted" variant="small">Loading valuation model…</Txt>
          </View>
        </Card>
      ) : fwd ? (
        <>
          {fwd.intrinsic_value_json ? (
            <Section title="Blended valuation">
              <Card>
                {Object.entries(fwd.intrinsic_value_json as Record<string, any>).slice(0, 5).map(([method, val]) => (
                  <View key={method} style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 6 }}>
                    <Txt variant="small" tone="muted">{humanizeMethod(method)}</Txt>
                    <Txt variant="small" weight="700">{typeof val === "number" ? money(val) : String(val ?? "—")}</Txt>
                  </View>
                ))}
              </Card>
            </Section>
          ) : null}

          {fwd.wacc != null ? (
            <Section title="Key assumptions">
              <Card>
                <KeyVal label="WACC" value={`${(fwd.wacc * 100).toFixed(1)}%`} />
                {(fwd as any).terminal_growth != null ? <KeyVal label="Terminal growth" value={`${((fwd as any).terminal_growth * 100).toFixed(1)}%`} /> : null}
                {(fwd as any).revenue_cagr_5y != null ? <KeyVal label="Revenue CAGR (5y)" value={`${((fwd as any).revenue_cagr_5y * 100).toFixed(1)}%`} /> : null}
              </Card>
            </Section>
          ) : null}
        </>
      ) : null}

      {/* Reverse DCF — what market implies */}
      {r?.thesis_json?.checklist?.reverse_dcf ? (
        <Section title="Reverse DCF">
          <Card>
            <Txt variant="small" style={{ lineHeight: 21 }}>
              {typeof r.thesis_json.checklist.reverse_dcf === "string"
                ? r.thesis_json.checklist.reverse_dcf
                : JSON.stringify(r.thesis_json.checklist.reverse_dcf)}
            </Txt>
          </Card>
        </Section>
      ) : null}
    </>
  );
}

/* ── Quality Tab ──────────────────────────────────────────────────── */

function QualityTab({ symbol }: { symbol: string }) {
  const t = useTheme();

  const forensicQ = useQuery({
    queryKey: ["forensic", symbol],
    queryFn: () => stockForensic(symbol),
    enabled: !!symbol,
  });
  const financialsQ = useQuery({
    queryKey: ["financials-history", symbol],
    queryFn: () => fetchFinancialsHistory(symbol),
    enabled: !!symbol,
  });
  const guidanceQ = useQuery({
    queryKey: ["guidance-trajectory", symbol],
    queryFn: () => fetchGuidanceTrajectory(symbol),
    enabled: !!symbol,
  });

  const forensic = forensicQ.data;

  return (
    <>
      {/* Forensic signals */}
      <Section title="Forensic quality">
        {forensicQ.isLoading ? (
          <Card>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <ActivityIndicator size="small" color={t.accent} />
              <Txt tone="muted" variant="small">Loading forensics…</Txt>
            </View>
          </Card>
        ) : forensic ? (
          <Card>
            <ForensicRow label="Beneish M-Score" value={forensic.beneish_m} flag={forensic.beneish_flag} />
            <ForensicRow label="Piotroski F-Score" value={forensic.piotroski_f} flag={null} good={typeof forensic.piotroski_f === "number" && forensic.piotroski_f >= 6} />
            <ForensicRow label="Accruals ratio" value={forensic.accruals_ratio} flag={typeof forensic.accruals_ratio === "number" && forensic.accruals_ratio > 0.1 ? true : null} />
            {forensic.fcf_conversion != null ? (
              <ForensicRow label="Cash conversion" value={forensic.fcf_conversion} flag={typeof forensic.fcf_conversion === "number" && forensic.fcf_conversion < 0.5 ? true : null} />
            ) : null}
          </Card>
        ) : (
          <Card><Txt tone="muted" variant="small">No forensic data available</Txt></Card>
        )}
      </Section>

      {/* Financials summary */}
      <Section title="Financials">
        {financialsQ.isLoading ? (
          <Card>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <ActivityIndicator size="small" color={t.accent} />
              <Txt tone="muted" variant="small">Loading financials…</Txt>
            </View>
          </Card>
        ) : financialsQ.data ? (
          <FinancialsSummary data={financialsQ.data} />
        ) : (
          <Card><Txt tone="muted" variant="small">No financials history</Txt></Card>
        )}
      </Section>

      {/* Guidance track record */}
      <Section title="Guidance track record">
        {guidanceQ.isLoading ? (
          <Card>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <ActivityIndicator size="small" color={t.accent} />
              <Txt tone="muted" variant="small">Loading guidance…</Txt>
            </View>
          </Card>
        ) : guidanceQ.data ? (
          <GuidanceSummary data={guidanceQ.data} />
        ) : (
          <Card><Txt tone="muted" variant="small">No guidance data</Txt></Card>
        )}
      </Section>
    </>
  );
}

/* ── Catalysts Tab ────────────────────────────────────────────────── */

function CatalystsTab({ data }: { data: AnalystResearchResponse | undefined }) {
  const catalysts = data?.narrative?.catalysts ?? [];
  const risksRaw = data?.research?.risks;
  const bearCases: Array<{ title?: string; body?: string }> = data?.narrative?.bear_cases ?? data?.research?.bear_cases ?? [];
  const redFlags = data?.narrative?.red_flags ?? [];

  return (
    <>
      {catalysts.length > 0 ? (
        <Section title="Upcoming catalysts">
          <Card>
            {catalysts.map((c: string, i: number) => (
              <View key={i} style={{ flexDirection: "row", gap: 8, marginBottom: 8 }}>
                <Txt tone="accent" weight="700" style={{ width: 20 }}>{i + 1}</Txt>
                <Txt variant="small" style={{ flex: 1, lineHeight: 20 }}>{c}</Txt>
              </View>
            ))}
          </Card>
        </Section>
      ) : (
        <Card><Txt tone="muted" variant="small">No catalyst data available</Txt></Card>
      )}

      {typeof risksRaw === "string" && risksRaw.length > 0 ? (
        <Section title="Key risks">
          <Card>
            <Txt variant="small" style={{ lineHeight: 21 }}>{risksRaw}</Txt>
          </Card>
        </Section>
      ) : null}

      {redFlags.length > 0 ? (
        <Section title="Red flags">
          <Card>
            {redFlags.slice(0, 5).map((f: string, i: number) => (
              <Txt key={i} variant="small" tone="bad" style={{ marginBottom: 4 }}>• {f}</Txt>
            ))}
          </Card>
        </Section>
      ) : null}

      {bearCases.length > 0 ? (
        <Section title="Bear cases">
          <Card>
            {bearCases.slice(0, 5).map((b, i: number) => (
              <Txt key={i} variant="small" tone="muted" style={{ marginBottom: 4 }}>
                • {b.title ? `${b.title}: ${b.body ?? ""}` : b.body ?? "—"}
              </Txt>
            ))}
          </Card>
        </Section>
      ) : null}
    </>
  );
}

/* ── Shared sub-components ────────────────────────────────────────── */

function ScenarioRow({ label, tone, price, triggers }: { label: string; tone: Tone; price?: number; triggers?: string[] }) {
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", gap: 12, marginBottom: 8 }}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Pill tone={tone}>{label}</Pill>
        {triggers?.length ? (
          <Txt variant="caption" tone="muted" numberOfLines={2} style={{ marginTop: 4 }}>{triggers[0]}</Txt>
        ) : null}
      </View>
      <Txt weight="800">{money(price)}</Txt>
    </View>
  );
}

function ScenarioBar({ scenarios, current, theme }: { scenarios: any; current: number | null; theme: ReturnType<typeof useTheme> }) {
  const bear = scenarios.bear?.price ?? 0;
  const base = scenarios.base?.price ?? 0;
  const bull = scenarios.bull?.price ?? 0;
  const min = Math.min(bear, base, bull) * 0.9;
  const max = Math.max(bear, base, bull) * 1.1;
  const range = max - min || 1;

  const pos = (v: number) => ((v - min) / range) * 100;

  return (
    <View>
      <View style={{ height: 32, borderRadius: radius.md, overflow: "hidden", flexDirection: "row", marginBottom: 8 }}>
        <View style={{ width: `${pos(bear)}%`, backgroundColor: theme.toneBadBg }} />
        <View style={{ width: `${pos(base) - pos(bear)}%`, backgroundColor: theme.toneWarnBg }} />
        <View style={{ flex: 1, backgroundColor: theme.toneGoodBg }} />
      </View>
      <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
        <Txt variant="caption" tone="bad">{money(bear)}</Txt>
        <Txt variant="caption" tone="warn">{money(base)}</Txt>
        <Txt variant="caption" tone="good">{money(bull)}</Txt>
      </View>
      {current != null ? (
        <Txt variant="caption" weight="700" style={{ marginTop: 4, textAlign: "center" }}>
          Current: {money(current)}
        </Txt>
      ) : null}
    </View>
  );
}

function ForensicRow({ label, value, flag, good }: { label: string; value: any; flag: any; good?: boolean }) {
  const formatted = typeof value === "number" ? value.toFixed(2) : "—";
  const tone = flag ? "bad" : good ? "good" : undefined;
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
      <Txt variant="small">{label}</Txt>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
        <Txt variant="small" weight="700" tone={tone}>{formatted}</Txt>
        {flag ? <Pill tone="bad">Flag</Pill> : good ? <Pill tone="good">Pass</Pill> : null}
      </View>
    </View>
  );
}

function FinancialsSummary({ data }: { data: any }) {
  const years = data?.years ?? data?.history ?? [];
  if (!Array.isArray(years) || years.length === 0) {
    return <Card><Txt tone="muted" variant="small">No financials history</Txt></Card>;
  }
  const latest = years[years.length - 1];
  return (
    <Card>
      {latest?.revenue != null ? <KeyVal label="Revenue" value={money(latest.revenue)} /> : null}
      {latest?.ebitda_margin != null ? <KeyVal label="EBITDA margin" value={`${(latest.ebitda_margin * 100).toFixed(1)}%`} /> : null}
      {latest?.net_income != null ? <KeyVal label="Net income" value={money(latest.net_income)} /> : null}
      {latest?.fcf != null ? <KeyVal label="Free cash flow" value={money(latest.fcf)} /> : null}
      <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>{years.length} years of data</Txt>
    </Card>
  );
}

function GuidanceSummary({ data }: { data: any }) {
  const trajectory = data?.trajectory ?? data?.quarters ?? [];
  if (!Array.isArray(trajectory) || trajectory.length === 0) {
    return <Card><Txt tone="muted" variant="small">No guidance trajectory</Txt></Card>;
  }
  return (
    <Card>
      {trajectory.slice(-4).map((q: any, i: number) => {
        const beat = q.beat ?? (q.actual_eps != null && q.est_eps != null ? q.actual_eps > q.est_eps : null);
        return (
          <View key={i} style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 4 }}>
            <Txt variant="small" tone="muted">{q.period ?? q.quarter ?? `Q${i + 1}`}</Txt>
            <Pill tone={beat === true ? "good" : beat === false ? "bad" : "warn"}>
              {beat === true ? "Beat" : beat === false ? "Miss" : "—"}
            </Pill>
          </View>
        );
      })}
    </Card>
  );
}

function KeyVal({ label, value }: { label: string; value: string }) {
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 4 }}>
      <Txt variant="small" tone="muted">{label}</Txt>
      <Txt variant="small" weight="700">{value}</Txt>
    </View>
  );
}

function humanizeMethod(key: string): string {
  const map: Record<string, string> = {
    dcf: "DCF",
    forward_pe: "Forward P/E",
    peg: "PEG",
    sell_side_consensus: "Sell-side consensus",
    peer_regression: "Peer regression",
    blended: "Blended",
    ev_ebitda: "EV/EBITDA",
    ps_ratio: "P/S",
  };
  return map[key] ?? key.replace(/_/g, " ");
}

function formatShortDate(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}
