import { ScrollView, View } from "react-native";
import { useRouter } from "expo-router";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button } from "../../ui";

export default function PortfolioScreen() {
  const router = useRouter();
  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Txt variant="title" weight="800">Portfolio</Txt>
          <Pill tone="accent">PRO</Pill>
        </View>

        <Section title="Coming together">
          <Card>
            <Txt weight="700" style={{ marginBottom: 4 }}>Holdings + verdict lens</Txt>
            <Txt tone="muted" variant="small">
              The holdings table with verdict/conviction, diagnostics and risk will render
              here from the shared @dawo/core API once auth is wired (P2).
            </Txt>
          </Card>
        </Section>

        <Section title="Try the symbol deep-dive">
          <Button title="Open NVDA →" onPress={() => router.push("/symbol/NVDA")} />
        </Section>
      </ScrollView>
    </Screen>
  );
}
