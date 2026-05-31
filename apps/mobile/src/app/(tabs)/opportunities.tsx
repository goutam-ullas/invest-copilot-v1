import { ScrollView, View } from "react-native";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill } from "../../ui";

export default function OpportunitiesScreen() {
  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <Txt variant="title" weight="800">Opportunities</Txt>

        <Section title="Ideas · Saved · Market backdrop">
          <Card>
            <View style={{ flexDirection: "row", gap: 8, marginBottom: 8 }}>
              <Pill tone="good">Undervalued</Pill>
              <Pill tone="info">Deep research</Pill>
            </View>
            <Txt tone="muted" variant="small">
              The ideas feed, saved watchlist and macro backdrop will render here using the
              shared OpportunityCard data + the ScenarioDistribution chart (P5).
            </Txt>
          </Card>
        </Section>
      </ScrollView>
    </Screen>
  );
}
