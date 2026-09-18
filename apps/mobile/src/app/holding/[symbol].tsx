/**
 * Holding Detail + Actions (mobile) — a modal opened by tapping a Portfolio
 * HoldingRow. Reads from the SAME enriched-holdings react-query cache the
 * Portfolio tab populates (zero new backend, warm cache → no spinner). Shows
 * the model-gap read, position P&L, the suggested path (the "what do I do about
 * this holding" loop), any quality flag, thesis, why-now, and a doorway to the
 * full research deep-dive. Phase: mobile parity v1 (closes the #1 gap).
 */
import { ScrollView, View, ActivityIndicator } from "react-native";
import { useLocalSearchParams, useRouter, Stack } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { enrichedHoldings, type EnrichedHolding } from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button, useTheme } from "../../ui";
import { ActionRow } from "../../components/ActionRow";
import { viewTone, money, pctValue, pctRatio, pnlTone } from "../../lib/verdict";

export default function HoldingDetail() {
  const t = useTheme();
  const router = useRouter();
  const { symbol } = useLocalSearchParams<{ symbol: string }>();
  const sym = (symbol || "").toUpperCase();

  // Same queryKey as the Portfolio tab → served instantly from the warm cache.
  const q = useQuery({
    queryKey: ["portfolio", "enriched-holdings"],
    queryFn: () => enrichedHoldings("us"),
  });
  const h: EnrichedHolding | undefined = (q.data?.holdings || []).find(
    (x: EnrichedHolding) => (x.symbol || "").toUpperCase() === sym,
  );

  if (q.isLoading && !h) {
    return (
      <Screen edges={[]}>
        <Stack.Screen options={{ title: sym }} />
        <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}>
          <ActivityIndicator color={t.accent} />
        </View>
      </Screen>
    );
  }

  if (!h) {
    return (
      <Screen edges={[]}>
        <Stack.Screen options={{ title: sym }} />
        <View style={{ padding: space.lg }}>
          <Txt tone="muted">Couldn&apos;t find {sym} in your portfolio.</Txt>
        </View>
      </Screen>
    );
  }

  const view = viewTone(h.analyst_view_raw ?? h.analyst_action);
  const covered = h.covered !== false && h.analyst_view_raw != null;

  return (
    <Screen edges={[]}>
      <Stack.Screen options={{ title: sym }} />
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        {/* Header */}
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flexShrink: 1 }}>
            <Txt variant="title" weight="800">{sym}</Txt>
            {h.forensic_flag ? <Pill tone="bad">⚑ flag</Pill> : null}
          </View>
          {covered ? <Pill tone={view.tone}>{view.label}</Pill> : <Txt variant="caption" tone="muted">Uncovered</Txt>}
        </View>
        {h.sector ? <Txt variant="caption" tone="muted">{h.sector}</Txt> : null}

        {/* Position */}
        <Section title="Your position">
          <Card>
            <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
              <View><Txt variant="caption" tone="muted">Value</Txt><Txt weight="700">{money(h.mkt_value)}</Txt></View>
              <View style={{ alignItems: "center" }}><Txt variant="caption" tone="muted">P&amp;L</Txt><Txt weight="700" tone={pnlTone(h.unrealized_pnl_pct)}>{pctValue(h.unrealized_pnl_pct)}</Txt></View>
              <View style={{ alignItems: "flex-end" }}><Txt variant="caption" tone="muted">Price gap</Txt><Txt weight="700" tone={pnlTone(h.upside_pct)}>{pctRatio(h.upside_pct)}</Txt></View>
            </View>
            <View style={{ flexDirection: "row", gap: 12, marginTop: 8, flexWrap: "wrap" }}>
              {typeof h.qty === "number" ? <Txt variant="caption" tone="muted">{h.qty} sh</Txt> : null}
              {typeof h.avg_cost === "number" ? <Txt variant="caption" tone="muted">· avg {money(h.avg_cost)}</Txt> : null}
              {typeof h.conviction === "number" ? <Txt variant="caption" tone="muted">· confidence {h.conviction}</Txt> : null}
            </View>
          </Card>
        </Section>

        {/* Decision path — the core "what do I do" loop */}
        <Section title="Decision path"><ActionRow h={h} /></Section>

        {/* Quality flag (only genuine risk) */}
        {h.forensic_flag && h.forensic_detail ? (
          <Section title="Quality flag"><Card><Txt tone="bad">{h.forensic_detail}</Txt></Card></Section>
        ) : null}

        {h.thesis ? <Section title="Thesis"><Card><Txt>{h.thesis}</Txt></Card></Section> : null}
        {h.why_now ? <Section title="Why now"><Card><Txt>{h.why_now}</Txt></Card></Section> : null}

        <Button
          title={`Ask Dawo about ${sym}`}
          variant="secondary"
          onPress={() => router.push(`/chat?ask=${encodeURIComponent(`What's your take on ${sym}?`)}&symbol=${sym}`)}
        />
        <Button title="Open full research →" onPress={() => router.push(`/symbol/${sym}`)} />
      </ScrollView>
    </Screen>
  );
}
