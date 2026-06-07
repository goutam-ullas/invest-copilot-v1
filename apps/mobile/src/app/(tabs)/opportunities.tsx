/**
 * Opportunities (mobile) — Ideas feed + Saved (watchlist) segments. Mirrors the
 * web Opportunities tabs (Ideas / Saved). Phase: mobile parity v2.
 */
import { useState } from "react";
import { ScrollView, View, Pressable, ActivityIndicator } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { ideasToday, watchlistGet } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, useTheme } from "../../ui";
import { OpportunityCard } from "../../components/OpportunityCard";
import { WatchlistRow } from "../../components/WatchlistRow";

type Tab = "ideas" | "saved";

export default function OpportunitiesScreen() {
  const t = useTheme();
  const [tab, setTab] = useState<Tab>("ideas");
  const ideas = useQuery({ queryKey: ["ideas", "today"], queryFn: () => ideasToday(20) });
  const saved = useQuery({ queryKey: ["watchlist"], queryFn: () => watchlistGet("us"), enabled: tab === "saved" });

  const ideaList = ideas.data?.ideas ?? [];
  const savedList = saved.data?.items ?? [];

  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <Txt variant="title" weight="800">Opportunities</Txt>

        {/* Segment toggle */}
        <View style={{ flexDirection: "row", gap: 8 }}>
          {(["ideas", "saved"] as const).map((k) => {
            const active = tab === k;
            return (
              <Pressable
                key={k}
                onPress={() => setTab(k)}
                style={{
                  flex: 1, alignItems: "center", paddingVertical: 9, borderRadius: radius.md,
                  backgroundColor: active ? t.accent : t.card2,
                  borderWidth: 1, borderColor: active ? t.accent : t.border,
                }}
              >
                <Txt weight="700" style={{ color: active ? "#fff" : t.text }}>{k === "ideas" ? "Ideas" : "Saved"}</Txt>
              </Pressable>
            );
          })}
        </View>

        {tab === "ideas" ? (
          <Section title="Ideas">
            {ideas.isLoading ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator color={t.accent} />
                <Txt tone="muted" variant="small">Loading ideas…</Txt>
              </View>
            ) : ideas.isError ? (
              <Card>
                <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>Couldn&apos;t load ideas</Txt>
                <Txt tone="muted" variant="small">Pull to retry, or check your connection.</Txt>
              </Card>
            ) : ideaList.length === 0 ? (
              <Card><Txt tone="muted" variant="small">No ideas right now.</Txt></Card>
            ) : (
              ideaList.map((idea) => <OpportunityCard key={idea.symbol} idea={idea} />)
            )}
          </Section>
        ) : (
          <Section title="Saved">
            {saved.isLoading ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator color={t.accent} />
                <Txt tone="muted" variant="small">Loading…</Txt>
              </View>
            ) : saved.isError ? (
              <Card><Txt tone="bad" weight="700">Couldn&apos;t load your watchlist</Txt></Card>
            ) : savedList.length === 0 ? (
              <Card><Txt tone="muted" variant="small">Nothing saved yet. Open a symbol and save it to track it here.</Txt></Card>
            ) : (
              savedList.map((it) => <WatchlistRow key={it.watchlist_id} item={it} onRemoved={() => saved.refetch()} />)
            )}
          </Section>
        )}
      </ScrollView>
    </Screen>
  );
}
