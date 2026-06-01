import { ScrollView, View, ActivityIndicator } from "react-native";
import { useLocalSearchParams, Stack } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { analystResearch, type AnalystResearchResponse } from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, useTheme } from "../../ui";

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

  return (
    <Screen edges={[]}>
      <Stack.Screen options={{ title: symbol }} />
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
          <Txt variant="display" weight="800">{symbol}</Txt>
          {r ? <Pill tone={view.tone}>{view.label}</Pill> : null}
        </View>

        {q.isLoading ? (
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <ActivityIndicator color={t.accent} />
            <Txt tone="muted" variant="small">Loading research…</Txt>
          </View>
        ) : q.isError || !r ? (
          <Card>
            <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>
              {q.isError ? "Not signed in yet" : "No research yet"}
            </Txt>
            <Txt tone="muted" variant="small">
              The full deep-dive (verdict, scenario valuation, thesis, charts) loads from
              @dawo/core once auth is wired (P2).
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
      </ScrollView>
    </Screen>
  );
}
