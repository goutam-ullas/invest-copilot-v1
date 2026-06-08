import { useState } from "react";
import { ScrollView, View, ActivityIndicator, Pressable, StyleSheet } from "react-native";
import { useLocalSearchParams, useRouter, Stack } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import {
  analystResearch,
  stockPriceHistory,
  type AnalystResearchResponse,
} from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button, useTheme } from "../../ui";
import { Sparkline } from "../../components/Sparkline";

type Tone = "good" | "warn" | "bad";
function viewTone(view?: string | null): { tone: Tone; label: string } {
  const v = (view ?? "").toUpperCase();
  if (v === "POSITIVE") return { tone: "good", label: "Undervalued" };
  if (v === "NEGATIVE") return { tone: "bad", label: "Overvalued" };
  return { tone: "warn", label: "Fair value" };
}
const money = (v?: number | null) => (typeof v === "number" ? `$${v.toFixed(v < 10 ? 2 : 0)}` : "—");
const pct = (v?: number | null) =>
  typeof v === "number" ? `${v * 100 >= 0 ? "+" : ""}${(v * 100).toFixed(0)}%` : "—";
const pctRaw = (v?: number | null) =>
  typeof v === "number" ? `${v >= 0 ? "+" : ""}${v.toFixed(1)}%` : "—";

const WINDOWS: { key: string; label: string }[] = [
  { key: "month", label: "1M" },
  { key: "year", label: "1Y" },
  { key: "3y", label: "3Y" },
  { key: "5y", label: "5Y" },
];

function PriceChart({ symbol }: { symbol: string }) {
  const t = useTheme();
  const [window, setWindow] = useState("year");
  const q = useQuery({
    queryKey: ["price-history", symbol, window],
    queryFn: () => stockPriceHistory(symbol, window),
    enabled: !!symbol,
  });
  const series = q.data?.price_series ?? [];
  const totalReturn = q.data?.total_return_pct ?? null;
  const current = q.data?.current_price ?? null;
  const up = typeof totalReturn === "number" ? totalReturn >= 0 : undefined;

  return (
    <Card>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
        <View>
          <Txt variant="caption" tone="muted">Price</Txt>
          <Txt variant="title" weight="800">{money(current)}</Txt>
        </View>
        <View style={{ alignItems: "flex-end" }}>
          <Txt variant="caption" tone="muted">Return ({WINDOWS.find((w) => w.key === window)?.label})</Txt>
          <Txt variant="label" weight="800" tone={up === undefined ? "warn" : up ? "good" : "bad"}>
            {pctRaw(totalReturn)}
          </Txt>
        </View>
      </View>

      {q.isLoading ? (
        <View style={{ height: 120, alignItems: "center", justifyContent: "center" }}>
          <ActivityIndicator color={t.accent} />
        </View>
      ) : series.length >= 2 ? (
        <Sparkline data={series} height={120} trendUp={up} />
      ) : (
        <View style={{ height: 80, alignItems: "center", justifyContent: "center" }}>
          <Txt variant="caption" tone="muted">No price history</Txt>
        </View>
      )}

      <View style={{ flexDirection: "row", gap: 6, marginTop: 12 }}>
        {WINDOWS.map((w) => {
          const active = w.key === window;
          return (
            <Pressable
              key={w.key}
              onPress={() => setWindow(w.key)}
              style={{
                flex: 1,
                alignItems: "center",
                paddingVertical: 6,
                borderRadius: radius.md,
                backgroundColor: active ? t.accentBg : "transparent",
                borderColor: active ? t.accentBorder : t.border,
                borderWidth: StyleSheet.hairlineWidth,
              }}
            >
              <Txt variant="caption" weight="700" tone={active ? "accent" : "muted"}>{w.label}</Txt>
            </Pressable>
          );
        })}
      </View>
    </Card>
  );
}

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

export default function SymbolScreen() {
  const t = useTheme();
  const { ticker } = useLocalSearchParams<{ ticker: string }>();
  const symbol = (ticker ?? "").toUpperCase();

  const q = useQuery({
    queryKey: ["analyst", "research", symbol],
    queryFn: () => analystResearch(symbol),
    enabled: !!symbol,
  });

  const data: AnalystResearchResponse | undefined = q.data;
  const r = data?.research ?? null;
  const view = viewTone(r?.view);
  const thesis = data?.narrative?.thesis ?? r?.thesis ?? null;
  const whyNow = data?.why_now ?? r?.why_now ?? null;
  const scen = data?.scenarios ?? null;
  const tr = data?.target_range ?? r?.target_range ?? null;
  const upside = data?.upside_pct ?? r?.upside_pct ?? null;
  const router = useRouter();

  return (
    <Screen edges={[]}>
      <Stack.Screen options={{ title: symbol }} />
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
          <Txt variant="display" weight="800">{symbol}</Txt>
          {r ? <Pill tone={view.tone}>{view.label}</Pill> : null}
        </View>

        {/* Price chart renders independently of the research verdict. */}
        <Section title="Price">
          <PriceChart symbol={symbol} />
        </Section>

        {q.isLoading ? (
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <ActivityIndicator color={t.accent} />
            <Txt tone="muted" variant="small">Loading research…</Txt>
          </View>
        ) : q.isError || !r ? (
          <Card>
            <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>
              {q.isError ? "Couldn’t load research" : "No research yet"}
            </Txt>
            <Txt tone="muted" variant="small">
              {q.isError
                ? `The request failed — ${String((q.error as Error)?.message ?? "error")}.`
                : "Dawo hasn’t published a verdict for this symbol yet. Pull to refresh shortly."}
            </Txt>
          </Card>
        ) : (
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
