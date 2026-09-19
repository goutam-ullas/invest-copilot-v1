import { useState, useMemo, type ReactNode } from "react";
import { ScrollView, View, ActivityIndicator, Pressable, StyleSheet, Linking } from "react-native";
import { useLocalSearchParams, useRouter, Stack } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import {
  analystResearch, stockPriceHistory, stockForensic, stockForwardModel,
  fetchFinancialsHistory, fetchGuidanceTrajectory, fetchSegments,
  consensusTrend, symbolTrackRecord,
  stockComps, stockInsider, stockChartNarrative,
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
          title={`Ask Dawo about ${symbol}`}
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
  const narrativeQ = useQuery({
    queryKey: ["chart-narrative", symbol, window],
    queryFn: () => stockChartNarrative(symbol, window),
    enabled: !!symbol,
    retry: false,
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

      {narrativeQ.data?.summary ? (
        <Txt variant="caption" tone="muted" style={{ marginTop: 10, lineHeight: 17 }}>{narrativeQ.data.summary}</Txt>
      ) : null}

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
  const checklist = r?.thesis_json?.checklist ?? {};
  const variant: string | null = checklist.variant_perception ?? r?.variant_perception ?? null;
  const rr: number | null = typeof checklist.risk_reward_ratio === "number"
    ? checklist.risk_reward_ratio
    : typeof r?.risk_reward_ratio === "number" ? r.risk_reward_ratio : null;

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
            : "Dawo does not have a sourced read for this symbol yet."}
        </Txt>
      </Card>
    );
  }

  return (
    <>
      <Section title="Model gap">
        <Card>
          <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
            <View>
              <Txt variant="caption" tone="muted">Evidence confidence</Txt>
              <Txt variant="title" weight="800">{r.conviction ?? "—"}</Txt>
            </View>
            {typeof rr === "number" ? (
              <View style={{ alignItems: "center" }}>
                <Txt variant="caption" tone="muted">Risk / reward</Txt>
                <Txt variant="title" weight="800" tone={rr >= 2 ? "good" : rr >= 1 ? "warn" : "bad"}>{rr.toFixed(1)}x</Txt>
              </View>
            ) : null}
            <View style={{ alignItems: "flex-end" }}>
              <Txt variant="caption" tone="muted">Price gap</Txt>
              <Txt variant="title" weight="800" tone={typeof upside === "number" && upside >= 0 ? "good" : "bad"}>
                {pct(upside)}
              </Txt>
            </View>
          </View>
          <TrackRecordLine symbol={symbol} />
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

      {/* Wall Street consensus, beside Dawo's view */}
      <ConsensusCard symbol={symbol} dawoUpside={typeof upside === "number" ? upside : null} />

      {variant ? (
        <Section title="What the market's missing">
          <Card><Txt variant="small" style={{ lineHeight: 21 }}>{variant}</Txt></Card>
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
  const checklist = r?.thesis_json?.checklist ?? {};
  const stress = checklist.stress_summary ?? null;
  const sensitivity = checklist.sensitivity_analysis ?? null;
  const reverseDcf = checklist.reverse_dcf ?? null;
  const scenarioDetail: any = (data as any)?.scenario_detail ?? null;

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

      {/* Per-scenario assumptions (what each price assumes) */}
      {scenarioDetail ? <ScenarioAssumptionsCard detail={scenarioDetail} /> : null}

      {/* Peer comps — relative valuation */}
      <PeerComps symbol={symbol} theme={t} />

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
            <Section title="Model-implied value by scenario">
              <Card>
                {([
                  ["Bear", "bear_iv", "upside_bear", "bad"],
                  ["Base", "base_iv", "upside_base", "warn"],
                  ["Bull", "bull_iv", "upside_bull", "good"],
                ] as const).map(([label, ivKey, upKey, tone]) => {
                  const iv = (fwd.intrinsic_value_json as any)?.[ivKey];
                  const up = (fwd.intrinsic_value_json as any)?.[upKey];
                  if (typeof iv !== "number") return null;
                  return (
                    <View key={label} style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                      <Txt variant="small" tone="muted">{label}</Txt>
                      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                        <Txt variant="small" weight="700">{money(iv)}</Txt>
                        {typeof up === "number" ? (
                          <Txt variant="small" tone={tone}>{up >= 0 ? "+" : ""}{(up * 100).toFixed(0)}%</Txt>
                        ) : null}
                      </View>
                    </View>
                  );
                })}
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

      {/* Scenario distribution — probability-weighted expected value */}
      {stress && (stress.expected_price != null || stress.probability_weights) ? (
        <Section title="Scenario distribution">
          <Card>
            <ScenarioDistribution stress={stress} theme={t} />
          </Card>
        </Section>
      ) : null}

      {/* Sensitivity — which assumptions move the price most */}
      {sensitivity && Array.isArray(sensitivity.ranked) && sensitivity.ranked.length ? (
        <Section title="What moves the price">
          <Card>
            <SensitivityList data={sensitivity} theme={t} />
          </Card>
        </Section>
      ) : null}

      {/* Reverse DCF — what the market is implying */}
      {reverseDcf ? (
        <Section title="What the market implies">
          <Card>
            <ReverseDcfCard data={reverseDcf} />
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
  const segmentsQ = useQuery({
    queryKey: ["segments", symbol],
    queryFn: () => fetchSegments(symbol),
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
            <ForensicRow label="Beneish M-Score" value={forensic.beneish_m} flag={forensic.beneish_flag} note={beneishRead(forensic.beneish_m)} />
            <ForensicRow label="Piotroski F-Score" value={forensic.piotroski_f} flag={null} good={typeof forensic.piotroski_f === "number" && forensic.piotroski_f >= 6} note={piotroskiRead(forensic.piotroski_f)} />
            <ForensicRow label="Accruals ratio" value={forensic.accruals_ratio} flag={typeof forensic.accruals_ratio === "number" && forensic.accruals_ratio > 0.1 ? true : null} note={typeof forensic.accruals_ratio === "number" && forensic.accruals_ratio > 0.1 ? "elevated — earnings outpacing cash" : null} />
            {forensic.fcf_conversion != null ? (
              <ForensicRow label="Cash conversion" value={forensic.fcf_conversion} flag={typeof forensic.fcf_conversion === "number" && forensic.fcf_conversion < 0.5 ? true : null} />
            ) : null}
          </Card>
        ) : (
          <Card><Txt tone="muted" variant="small">No forensic data available</Txt></Card>
        )}
      </Section>

      {/* Capital allocation — how management deploys cash */}
      {forensic && (forensic.buyback_yield != null || forensic.shareholder_yield != null
        || forensic.capex_intensity != null || forensic.rd_intensity != null
        || forensic.dividend_sustainability != null || forensic.roic != null) ? (
        <Section title="Capital allocation">
          <Card>
            <Txt variant="small" style={{ marginBottom: 8 }}>{capAllocRead(forensic)}</Txt>
            {forensic.shareholder_yield != null ? <KeyVal label="Shareholder yield" value={`${(forensic.shareholder_yield * 100).toFixed(1)}%`} /> : null}
            {forensic.buyback_yield != null ? <KeyVal label="Buyback yield" value={`${(forensic.buyback_yield * 100).toFixed(1)}%`} /> : null}
            {forensic.capex_intensity != null ? <KeyVal label="Capex intensity" value={`${(forensic.capex_intensity * 100).toFixed(1)}% of rev`} /> : null}
            {forensic.rd_intensity != null ? <KeyVal label="R&D intensity" value={`${(forensic.rd_intensity * 100).toFixed(1)}% of rev`} /> : null}
            {forensic.roic != null ? <KeyVal label="ROIC" value={`${(forensic.roic * 100).toFixed(1)}%`} /> : null}
            {forensic.dividend_sustainability ? <KeyVal label="Dividend" value={String(forensic.dividend_sustainability)} /> : null}
          </Card>
        </Section>
      ) : null}

      {/* Insider activity (Pro-gated) */}
      <InsiderActivity symbol={symbol} theme={t} />

      {/* Revenue & margins trajectory */}
      <Section title="Revenue & margins">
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

      {/* Segment revenue mix */}
      {segmentsQ.isLoading ? null : Array.isArray((segmentsQ.data as any)?.latest) && (segmentsQ.data as any).latest.length ? (
        <Section title="Segment mix">
          <Card>
            <SegmentMix segments={(segmentsQ.data as any).latest} theme={t} />
          </Card>
        </Section>
      ) : null}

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
  const ttc = (data?.research as any)?.thesis_json?.checklist?.time_to_catalyst_days;

  return (
    <>
      {catalysts.length > 0 ? (
        <Section title="Upcoming catalysts">
          <Card>
            {typeof ttc === "number" && ttc > 0 ? (
              <Txt variant="caption" tone="accent" weight="700" style={{ marginBottom: 8 }}>Next catalyst in ~{Math.round(ttc)} days</Txt>
            ) : null}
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

function ForensicRow({ label, value, flag, good, note }: { label: string; value: any; flag: any; good?: boolean; note?: string | null }) {
  const formatted = typeof value === "number" ? value.toFixed(2) : "—";
  const tone = flag ? "bad" : good ? "good" : undefined;
  return (
    <View style={{ marginBottom: 8 }}>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
        <Txt variant="small">{label}</Txt>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
          <Txt variant="small" weight="700" tone={tone}>{formatted}</Txt>
          {flag ? <Pill tone="bad">Flag</Pill> : good ? <Pill tone="good">Pass</Pill> : null}
        </View>
      </View>
      {note ? <Txt variant="caption" tone="muted" style={{ marginTop: 1 }}>{note}</Txt> : null}
    </View>
  );
}

function FinancialsSummary({ data }: { data: any }) {
  // The route returns { annual: [{ fy, period_end, revenue, op_income, gross_profit, net_income, ... }] }.
  const rowsRaw: any[] = Array.isArray(data?.annual) ? data.annual
    : Array.isArray(data?.years) ? data.years
    : Array.isArray(data?.history) ? data.history : [];
  if (rowsRaw.length === 0) {
    return <Card><Txt tone="muted" variant="small">No financials history</Txt></Card>;
  }
  const rows = [...rowsRaw].sort((a, b) =>
    String(a.period_end ?? a.fy ?? "").localeCompare(String(b.period_end ?? b.fy ?? "")));
  const latest = rows[rows.length - 1];
  const revSeries = rows.map((y) => Number(y.revenue)).filter((v) => Number.isFinite(v));
  const rev = Number(latest?.revenue);
  const margin = (num: any) =>
    Number.isFinite(rev) && rev > 0 && num != null && Number.isFinite(Number(num))
      ? `${((Number(num) / rev) * 100).toFixed(1)}%` : null;
  const gross = margin(latest?.gross_profit);
  const op = margin(latest?.operating_income ?? latest?.op_income);
  const net = margin(latest?.net_income);
  return (
    <Card>
      {revSeries.length >= 2 ? (
        <View style={{ marginBottom: 10 }}>
          <Txt variant="caption" tone="muted" style={{ marginBottom: 4 }}>Revenue · {rows.length}y</Txt>
          <Sparkline data={revSeries} height={48} />
        </View>
      ) : null}
      {Number.isFinite(rev) ? <KeyVal label="Revenue (latest)" value={money(rev)} /> : null}
      {gross ? <KeyVal label="Gross margin" value={gross} /> : null}
      {op ? <KeyVal label="Operating margin" value={op} /> : null}
      {net ? <KeyVal label="Net margin" value={net} /> : null}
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

function formatShortDate(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function humanizeAssumption(k: string): string {
  const map: Record<string, string> = {
    base_growth: "Revenue growth",
    wacc: "Discount rate (WACC)",
    margin_y5: "Year-5 margin",
    terminal_growth: "Terminal growth",
    exit_multiple: "Exit multiple",
  };
  return map[k] ?? String(k).replace(/_/g, " ");
}

/* span/band values may arrive as a fraction (0.15) or already a percent (15). */
function fmtSpanPct(v: number): string {
  const pctVal = v <= 1 ? v * 100 : v;
  return `±${pctVal.toFixed(0)}%`;
}

/* ── Track record trust line (per-symbol "X of Y right") ──────────── */
function TrackRecordLine({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["track-record", symbol],
    queryFn: () => symbolTrackRecord(symbol),
    enabled: !!symbol,
    retry: false,
  });
  const tr = q.data;
  if (!tr) return null;
  if ((tr.evaluated_count ?? 0) < 1) {
    return (
      <Txt variant="caption" tone="muted" style={{ marginTop: 10 }}>
        Track record building — Dawo scores each call at 3 / 6 / 12 months.
      </Txt>
    );
  }
  const hits = tr.hits ?? Math.round((tr.hit_rate ?? 0) * (tr.evaluated_count ?? 0));
  const rate = typeof tr.hit_rate === "number" ? Math.round(tr.hit_rate * 100) : null;
  return (
    <Txt variant="caption" tone="muted" style={{ marginTop: 10 }}>
      Dawo's {symbol} calls:{" "}
      <Txt variant="caption" weight="800" tone={rate != null && rate >= 50 ? "good" : "warn"}>
        {hits} of {tr.evaluated_count} right
      </Txt>
      {rate != null ? ` · ${rate}% hit rate` : ""}
    </Txt>
  );
}

/* ── Sell-side consensus (Wall Street) ────────────────────────────── */
function ConsensusCard({ symbol, dawoUpside }: { symbol: string; dawoUpside?: number | null }) {
  const q = useQuery({
    queryKey: ["consensus", symbol],
    queryFn: () => consensusTrend(symbol),
    enabled: !!symbol,
    retry: false,
  });
  const d = q.data;
  if (!d || !d.ok) return null;
  const slots = d.rating_history_full?.length ? d.rating_history_full : d.rating_history ?? [];
  const slot: any = slots.length ? slots[slots.length - 1] : null;
  const pt = d.price_target ?? null;
  const target = pt?.average ?? pt?.median ?? slot?.target_mean ?? null;
  if (!slot && target == null) return null;

  const buys = slot ? (slot.strong_buy ?? 0) + (slot.buy ?? 0) : 0;
  const sells = slot ? (slot.sell ?? 0) + (slot.strong_sell ?? 0) : 0;
  const holds = slot ? (slot.hold ?? 0) : 0;
  const count = buys + holds + sells;
  const label = buys >= holds && buys >= sells ? "Buy" : sells > buys ? "Sell" : "Hold";
  const tone: Tone = label === "Buy" ? "good" : label === "Sell" ? "bad" : "warn";

  // Dawo-vs-Street gap (Street upside = avg target vs current price).
  const cur = pt?.current_price ?? null;
  const streetUpside = typeof target === "number" && typeof cur === "number" && cur > 0 ? (target - cur) / cur : null;

  // Estimate revision momentum + beat/miss cadence (already in the payload).
  const trends = Array.isArray(d.estimate_trends) ? d.estimate_trends : [];
  const raising = trends.filter((x) => x.trend === "raising").length;
  const cutting = trends.filter((x) => x.trend === "cutting").length;
  const revisionLine = trends.length
    ? raising > cutting ? "Estimates rising" : cutting > raising ? "Estimates being cut" : "Estimates stable"
    : null;
  const scored = (Array.isArray(d.quarterly_history) ? d.quarterly_history : []).filter((x) => typeof x.surprise_pct === "number");
  const beats = scored.filter((x) => (x.surprise_pct as number) > 0).length;

  return (
    <Section title="Wall Street consensus">
      <Card>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            {count > 0 ? <Pill tone={tone}>{label}</Pill> : null}
            {count > 0 ? <Txt variant="caption" tone="muted">{count} analyst{count === 1 ? "" : "s"}</Txt> : null}
          </View>
          {target != null ? (
            <View style={{ alignItems: "flex-end" }}>
              <Txt variant="caption" tone="muted">Avg target</Txt>
              <Txt variant="small" weight="800">{money(target)}</Txt>
            </View>
          ) : null}
        </View>
        {typeof dawoUpside === "number" && streetUpside != null ? (
          <Txt variant="caption" tone="muted" style={{ marginTop: 8 }}>
            Dawo model gap <Txt variant="caption" weight="800" tone={dawoUpside >= 0 ? "good" : "bad"}>{pct(dawoUpside)}</Txt>
            {" vs Street target gap "}
            <Txt variant="caption" weight="800" tone={streetUpside >= 0 ? "good" : "bad"}>{pct(streetUpside)}</Txt>.
          </Txt>
        ) : null}
        {revisionLine || scored.length ? (
          <Txt variant="caption" tone="muted" style={{ marginTop: 6 }}>
            {revisionLine ?? ""}{revisionLine && scored.length ? " · " : ""}{scored.length ? `beat ${beats} of last ${scored.length}` : ""}
          </Txt>
        ) : null}
        {d.next_report_date ? (
          <Txt variant="caption" tone="muted" style={{ marginTop: 6 }}>Next report {d.next_report_date}</Txt>
        ) : null}
      </Card>
    </Section>
  );
}

/* ── Scenario distribution (probability-weighted) ─────────────────── */
function ScenarioDistribution({ stress, theme }: { stress: any; theme: ReturnType<typeof useTheme> }) {
  const pw = stress.probability_weights ?? null;
  const expected = stress.expected_price ?? null;
  const cur = stress.current_price ?? null;
  const up = stress.upside_pct;
  const down = stress.downside_pct;
  return (
    <View>
      {pw ? (
        <>
          <View style={{ height: 26, borderRadius: radius.md, overflow: "hidden", flexDirection: "row", marginBottom: 8 }}>
            <View style={{ flex: Math.max(0, (pw.bear ?? 0) * 100), backgroundColor: theme.toneBadBg }} />
            <View style={{ flex: Math.max(0, (pw.base ?? 0) * 100), backgroundColor: theme.toneWarnBg }} />
            <View style={{ flex: Math.max(0, (pw.bull ?? 0) * 100), backgroundColor: theme.toneGoodBg }} />
          </View>
          <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 8 }}>
            <Txt variant="caption" tone="bad">Bear {Math.round((pw.bear ?? 0) * 100)}%</Txt>
            <Txt variant="caption" tone="warn">Base {Math.round((pw.base ?? 0) * 100)}%</Txt>
            <Txt variant="caption" tone="good">Bull {Math.round((pw.bull ?? 0) * 100)}%</Txt>
          </View>
        </>
      ) : null}
      {expected != null ? <KeyVal label="Expected value" value={money(expected)} /> : null}
      {cur != null ? <KeyVal label="Current price" value={money(cur)} /> : null}
      {typeof up === "number" ? <KeyVal label="Price gap to expected" value={pct(up)} /> : null}
      {typeof down === "number" ? <KeyVal label="Downside risk" value={pct(down)} /> : null}
    </View>
  );
}

/* ── Sensitivity (tornado) ────────────────────────────────────────── */
function SensitivityList({ data, theme }: { data: any; theme: ReturnType<typeof useTheme> }) {
  const ranked = (Array.isArray(data.ranked) ? data.ranked : [])
    .filter((r: any) => typeof r?.span_pct === "number")
    .sort((a: any, b: any) => (b.span_pct ?? 0) - (a.span_pct ?? 0))
    .slice(0, 5);
  const maxSpan = ranked.length ? Math.max(...ranked.map((r: any) => r.span_pct)) : 1;
  return (
    <View>
      {data.top_sensitivity ? (
        <Txt variant="caption" tone="muted" style={{ marginBottom: 8 }}>
          Most sensitive to {humanizeAssumption(data.top_sensitivity)}
          {typeof data.confidence_band_pct === "number" ? ` · ${fmtSpanPct(data.confidence_band_pct)} band` : ""}.
        </Txt>
      ) : null}
      {ranked.map((r: any, i: number) => {
        const frac = maxSpan > 0 ? r.span_pct / maxSpan : 0;
        const w = Math.max(1, Math.round(frac * 100));
        return (
          <View key={`${r.assumption}-${i}`} style={{ marginBottom: 8 }}>
            <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 3 }}>
              <Txt variant="caption" numberOfLines={1} style={{ flex: 1, marginRight: 8 }}>{humanizeAssumption(r.assumption)}</Txt>
              <Txt variant="caption" tone="muted">{fmtSpanPct(r.span_pct)}</Txt>
            </View>
            <View style={{ height: 6, borderRadius: 3, backgroundColor: theme.bgInset, overflow: "hidden", flexDirection: "row" }}>
              <View style={{ flex: w, backgroundColor: theme.accent }} />
              <View style={{ flex: Math.max(0, 100 - w) }} />
            </View>
          </View>
        );
      })}
      {typeof data.interpretation === "string" && data.interpretation ? (
        <Txt variant="caption" tone="muted" style={{ marginTop: 4, lineHeight: 18 }}>{data.interpretation}</Txt>
      ) : null}
    </View>
  );
}

/* ── Reverse DCF (market-implied growth) ──────────────────────────── */
function ReverseDcfCard({ data }: { data: any }) {
  const fmtG = (v: any) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : "—");
  const impl = data.implied_growth_5y;
  const cons = data.consensus_growth_ntm;
  return (
    <View>
      {typeof impl === "number" ? <KeyVal label="Market-implied 5y growth" value={fmtG(impl)} /> : null}
      {typeof cons === "number" ? <KeyVal label="Consensus growth (NTM)" value={fmtG(cons)} /> : null}
      {typeof data.wacc_used === "number" ? <KeyVal label="WACC used" value={fmtG(data.wacc_used)} /> : null}
      {typeof data.interpretation === "string" && data.interpretation ? (
        <Txt variant="small" tone="muted" style={{ marginTop: 6, lineHeight: 20 }}>{data.interpretation}</Txt>
      ) : null}
    </View>
  );
}

/* ── Segment revenue mix ──────────────────────────────────────────── */
function SegmentMix({ segments, theme }: { segments: any[]; theme: ReturnType<typeof useTheme> }) {
  // segment rows carry revenue under `current_revenue` (legacy: `revenue`).
  const revOf = (s: any) => Number(s?.current_revenue ?? s?.revenue);
  const valid = segments.filter((s) => Number.isFinite(revOf(s)) && revOf(s) > 0);
  const total = valid.reduce((sum, s) => sum + revOf(s), 0);
  if (!valid.length || total <= 0) {
    return <Txt tone="muted" variant="small">No segment breakdown available</Txt>;
  }
  const sorted = [...valid].sort((a, b) => revOf(b) - revOf(a)).slice(0, 6);
  return (
    <View style={{ gap: 8 }}>
      {sorted.map((s, i) => {
        const share = (revOf(s) / total) * 100;
        const w = Math.max(1, Math.round(share));
        return (
          <View key={`${s.name}-${i}`}>
            <View style={{ flexDirection: "row", justifyContent: "space-between", marginBottom: 3 }}>
              <Txt variant="caption" numberOfLines={1} style={{ flex: 1, marginRight: 8 }}>{String(s.name ?? "—")}</Txt>
              <Txt variant="caption" weight="700">{share.toFixed(0)}% · {money(revOf(s))}</Txt>
            </View>
            <View style={{ height: 6, borderRadius: 3, backgroundColor: theme.bgInset, overflow: "hidden", flexDirection: "row" }}>
              <View style={{ flex: w, backgroundColor: theme.accent }} />
              <View style={{ flex: Math.max(0, 100 - w) }} />
            </View>
          </View>
        );
      })}
    </View>
  );
}

/* ── Progressive-disclosure card: summary line always visible, detail on tap ── */
function Collapsible({
  title, summary, children, defaultOpen = false,
}: { title?: string; summary?: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Card>
      <Pressable onPress={() => setOpen((o) => !o)} accessibilityRole="button">
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", gap: 10 }}>
          <View style={{ flex: 1 }}>
            {title ? (
              <Txt variant="caption" tone="muted" weight="700" style={{ textTransform: "uppercase", letterSpacing: 0.5, marginBottom: summary ? 4 : 0 }}>{title}</Txt>
            ) : null}
            {typeof summary === "string" ? <Txt variant="small">{summary}</Txt> : summary}
          </View>
          <Txt variant="caption" tone="accent" weight="700">{open ? "Hide" : "Details ›"}</Txt>
        </View>
      </Pressable>
      {open ? <View style={{ marginTop: 12 }}>{children}</View> : null}
    </Card>
  );
}

/* ── Peer comps — relative valuation vs peer median ───────────────── */
function PeerComps({ symbol, theme }: { symbol: string; theme: ReturnType<typeof useTheme> }) {
  const t = theme;
  const q = useQuery({ queryKey: ["comps", symbol], queryFn: () => stockComps(symbol), enabled: !!symbol, retry: false });
  const comps = q.data?.comps;
  if (q.isLoading || !comps?.target || !comps.peers?.length) return null;
  const { target, peers, medians, peer_count } = comps;
  const num = (v?: number | null) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const metricKey: "ev_ebitda" | "pe_fwd" | null =
    num(target.ev_ebitda) != null && num(medians?.ev_ebitda) != null ? "ev_ebitda"
    : num(target.pe_fwd) != null && num(medians?.pe_fwd) != null ? "pe_fwd" : null;
  let verdict = `Compared against ${peer_count} peer${peer_count === 1 ? "" : "s"}.`;
  if (metricKey) {
    const tv = (target as any)[metricKey] as number;
    const mv = medians![metricKey] as number;
    if (mv > 0) {
      const diff = (tv - mv) / mv;
      const dir = diff < 0 ? "below" : "above";
      const name = metricKey === "ev_ebitda" ? "EV/EBITDA" : "forward P/E";
      verdict = `${name} ${tv.toFixed(1)}× — ${Math.abs(diff * 100).toFixed(0)}% ${dir} the ${mv.toFixed(1)}× peer median.`;
    }
  }
  const fmt = (v?: number | null) => (num(v) != null ? (v as number).toFixed(1) : "—");
  // ebitda_margin from screen_results is stored as percentage points (25 = 25%);
  // tolerate a fractional encoding too (<2 → ×100).
  const pctf = (v?: number | null) => {
    if (num(v) == null) return "—";
    const m = Math.abs(v as number) < 2 ? (v as number) * 100 : (v as number);
    return `${m.toFixed(0)}%`;
  };
  const HCell = ({ children, flex = 1 }: { children: ReactNode; flex?: number }) => (
    <Txt variant="caption" tone="muted" style={{ flex, textAlign: "right" }}>{children}</Txt>
  );
  return (
    <Section title="Vs peers">
      <Collapsible summary={verdict}>
        <View style={{ flexDirection: "row", marginBottom: 6 }}>
          <Txt variant="caption" tone="muted" style={{ flex: 1.4 }}>Symbol</Txt>
          <HCell>P/E</HCell><HCell>EV/EBITDA</HCell><HCell>Margin</HCell>
        </View>
        {[target, ...peers.slice(0, 6)].map((row, i) => {
          const isTarget = row.symbol === target.symbol;
          return (
            <View key={`${row.symbol}-${i}`} style={{ flexDirection: "row", marginBottom: 4 }}>
              <Txt variant="caption" weight={isTarget ? "800" : "500"} tone={isTarget ? "accent" : undefined} style={{ flex: 1.4 }}>{row.symbol}</Txt>
              <Txt variant="caption" style={{ flex: 1, textAlign: "right", fontVariant: ["tabular-nums"] }}>{fmt(row.pe_fwd)}</Txt>
              <Txt variant="caption" style={{ flex: 1, textAlign: "right", fontVariant: ["tabular-nums"] }}>{fmt(row.ev_ebitda)}</Txt>
              <Txt variant="caption" style={{ flex: 1, textAlign: "right", fontVariant: ["tabular-nums"] }}>{pctf(row.ebitda_margin)}</Txt>
            </View>
          );
        })}
        {medians ? (
          <View style={{ flexDirection: "row", marginTop: 6, paddingTop: 6, borderTopWidth: StyleSheet.hairlineWidth, borderColor: t.border }}>
            <Txt variant="caption" tone="muted" weight="700" style={{ flex: 1.4 }}>Median</Txt>
            <HCell>{fmt(medians.pe_fwd)}</HCell><HCell>{fmt(medians.ev_ebitda)}</HCell><HCell>{pctf(medians.ebitda_margin)}</HCell>
          </View>
        ) : null}
      </Collapsible>
    </Section>
  );
}

/* ── Insider activity (Pro-gated) ─────────────────────────────────── */
function InsiderActivity({ symbol, theme }: { symbol: string; theme: ReturnType<typeof useTheme> }) {
  const t = theme;
  const q = useQuery({ queryKey: ["insider", symbol], queryFn: () => stockInsider(symbol), enabled: !!symbol, retry: false });
  if (q.isLoading) return null;
  const status = (q.error as { status?: number } | null)?.status;
  if (status === 403) {
    return (
      <Section title="Insider activity">
        <Card style={{ borderColor: t.accentBorder }}>
          <Txt variant="small" weight="800" style={{ marginBottom: 4 }}>Pro feature</Txt>
          <Txt variant="caption" tone="muted" style={{ marginBottom: 10 }}>
            See exec &amp; director buying/selling — a read on management alignment.
          </Txt>
          <Button title="Upgrade" onPress={() => Linking.openURL("https://dawo.ai/#upgrade")} />
        </Card>
      </Section>
    );
  }
  const d = q.data;
  if (!d) return null;
  const fmtUsd = (n?: number | null) => {
    if (typeof n !== "number" || !Number.isFinite(n)) return "—";
    const s = n < 0 ? "−" : "+";
    const a = Math.abs(n);
    if (a >= 1e9) return `${s}$${(a / 1e9).toFixed(1)}B`;
    if (a >= 1e6) return `${s}$${(a / 1e6).toFixed(1)}M`;
    if (a >= 1e3) return `${s}$${(a / 1e3).toFixed(0)}K`;
    return `${s}$${Math.round(a)}`;
  };
  const n90 = d.net_buy_90d_usd;
  const hasAny = n90 != null || d.net_buy_180d_usd != null || d.exec_buy_count != null || d.director_buy_count != null;
  if (!hasAny) return null;
  const verdict = typeof n90 === "number"
    ? n90 > 0 ? `Net insider buying — ${fmtUsd(n90)} over 90 days.`
      : n90 < 0 ? `Net insider selling — ${fmtUsd(n90)} over 90 days.`
      : "Flat insider activity over 90 days."
    : "Recent insider transactions";
  return (
    <Section title="Insider activity">
      <Collapsible summary={verdict}>
        <KeyVal label="Net buy (90d)" value={fmtUsd(d.net_buy_90d_usd)} />
        <KeyVal label="Net buy (180d)" value={fmtUsd(d.net_buy_180d_usd)} />
        {d.exec_buy_count != null ? <KeyVal label="Exec buys / sells" value={`${d.exec_buy_count ?? 0} / ${d.exec_sell_count ?? 0}`} /> : null}
        {d.director_buy_count != null ? <KeyVal label="Director buys" value={String(d.director_buy_count)} /> : null}
      </Collapsible>
    </Section>
  );
}

/* ── Per-scenario assumptions (from data.scenario_detail) ─────────── */
function ScenarioAssumptionsCard({ detail }: { detail: any }) {
  const psa = detail?.per_scenario_assumptions;
  if (!psa || (!psa.bear && !psa.base && !psa.bull)) return null;
  const order: [string, string, Tone][] = [["bear", "Bear", "bad"], ["base", "Base", "warn"], ["bull", "Bull", "good"]];
  const fmtPct = (v: any) => (typeof v === "number" ? `${(v * 100).toFixed(1)}%` : null);
  return (
    <Section title="Scenario assumptions">
      <Collapsible summary="What each scenario's price assumes">
        {order.map(([key, label, tone]) => {
          const a = psa[key];
          if (!a) return null;
          const rows: [string, string][] = ([
            ["Revenue CAGR", fmtPct(a.growth_cagr)],
            ["Yr-5 margin", fmtPct(a.margin_y5)],
            ["Terminal growth", fmtPct(a.terminal_growth)],
            ["Exit multiple", typeof a.exit_multiple === "number" ? `${a.exit_multiple.toFixed(1)}×` : null],
          ].filter(([, v]) => v != null) as [string, string][]);
          if (!rows.length && !a.catalyst) return null;
          return (
            <View key={key} style={{ marginBottom: 12 }}>
              <Txt variant="caption" weight="800" tone={tone} style={{ marginBottom: 4 }}>{label}</Txt>
              {rows.map(([k, v]) => <KeyVal key={k} label={k} value={v} />)}
              {a.catalyst ? <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>{a.catalyst}</Txt> : null}
            </View>
          );
        })}
      </Collapsible>
    </Section>
  );
}

/* ── interpretation helpers (the "what this means" lines) ─────────── */
function beneishRead(m?: number | null): string | null {
  if (typeof m !== "number") return null;
  return m > -1.78 ? "above the −1.78 line — watch earnings quality" : "below the −1.78 manipulation line (clean)";
}
function piotroskiRead(f?: number | null): string | null {
  if (typeof f !== "number") return null;
  return f >= 7 ? "strong financial health (7–9)" : f >= 4 ? "middling (4–6)" : "weak (0–3)";
}
function capAllocRead(f: any): string {
  const sy = typeof f?.shareholder_yield === "number" ? f.shareholder_yield * 100 : null;
  const rd = typeof f?.rd_intensity === "number" ? f.rd_intensity * 100 : null;
  if (sy != null && sy >= 4) return "Return-heavy — prioritising buybacks/dividends over reinvestment.";
  if (rd != null && rd >= 10) return "Reinvestment-heavy — large R&D spend over shareholder returns.";
  return "Balanced between shareholder returns and reinvestment.";
}
