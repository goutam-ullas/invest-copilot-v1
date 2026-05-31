import { ScrollView, View } from "react-native";
import { useLocalSearchParams, Stack } from "expo-router";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill } from "../../ui";

export default function SymbolScreen() {
  const { ticker } = useLocalSearchParams<{ ticker: string }>();
  const symbol = (ticker ?? "").toUpperCase();
  return (
    <Screen edges={[]}>
      <Stack.Screen options={{ title: symbol }} />
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
          <Txt variant="display" weight="800">{symbol}</Txt>
          <Pill tone="good">Positive</Pill>
        </View>

        <Section title="Overview · Valuation · Conviction · Technicals">
          <Card>
            <Txt tone="muted" variant="small">
              The tabbed deep-dive — HeroPriceChart, scenario valuation, thesis, financials and
              the full chart fleet — renders here in P6, reusing core enrichment fetchers +
              symbolTypes narrowing.
            </Txt>
          </Card>
        </Section>
      </ScrollView>
    </Screen>
  );
}
