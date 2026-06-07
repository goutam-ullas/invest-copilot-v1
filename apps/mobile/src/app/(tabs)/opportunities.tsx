import { ScrollView, View, ActivityIndicator } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { ideasToday } from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, useTheme } from "../../ui";
import { OpportunityCard } from "../../components/OpportunityCard";

export default function OpportunitiesScreen() {
  const t = useTheme();
  const ideas = useQuery({
    queryKey: ["ideas", "today"],
    queryFn: () => ideasToday(20),
  });

  const list = ideas.data?.ideas ?? [];

  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <Txt variant="title" weight="800">Opportunities</Txt>

        <Section title="Ideas">
          {ideas.isLoading ? (
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <ActivityIndicator color={t.accent} />
              <Txt tone="muted" variant="small">Loading ideas…</Txt>
            </View>
          ) : ideas.isError ? (
            <Card>
              <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>Not signed in yet</Txt>
              <Txt tone="muted" variant="small">
                The ideas feed loads from @dawo/core once auth is wired (P2).
              </Txt>
            </Card>
          ) : list.length === 0 ? (
            <Card><Txt tone="muted" variant="small">No ideas right now.</Txt></Card>
          ) : (
            list.map((idea) => <OpportunityCard key={idea.symbol} idea={idea} />)
          )}
        </Section>
      </ScrollView>
    </Screen>
  );
}
