import { ScrollView, View, ActivityIndicator, Pressable } from "react-native";
import { useRouter } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { portfolioMetrics } from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button, useTheme } from "../../ui";
import { useAuth } from "../../auth/AuthProvider";

export default function PortfolioScreen() {
  const router = useRouter();
  const t = useTheme();
  const { session, signOut } = useAuth();

  // Live data path through @dawo/core → adapter → backend, now authenticated
  // with the Supabase session token (P2).
  const metrics = useQuery({
    queryKey: ["portfolio", "metrics", "year"],
    queryFn: () => portfolioMetrics("year"),
  });

  const email = session?.user?.email ?? "";

  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Txt variant="title" weight="800">Portfolio</Txt>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
            <Pill tone="accent">PRO</Pill>
            <Pressable onPress={signOut} hitSlop={8}>
              <Txt variant="caption" tone="muted" weight="700">Sign out</Txt>
            </Pressable>
          </View>
        </View>
        {email ? (
          <Txt variant="caption" tone="muted">{email}</Txt>
        ) : null}

        <Section title="Live data (via @dawo/core)">
          <Card>
            {metrics.isLoading ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator color={t.accent} />
                <Txt tone="muted" variant="small">Loading portfolio metrics…</Txt>
              </View>
            ) : metrics.isError ? (
              <>
                <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>Couldn&apos;t load metrics</Txt>
                <Txt tone="muted" variant="small">
                  Signed in, but the request failed — likely an empty portfolio or a backend
                  hiccup. ({String((metrics.error as Error)?.message ?? "error")})
                </Txt>
              </>
            ) : (
              <>
                <Txt tone="good" weight="700" style={{ marginBottom: 4 }}>Metrics loaded ✓</Txt>
                <Txt tone="muted" variant="small">
                  {Object.keys(metrics.data ?? {}).length} top-level fields from /portfolio/metrics.
                </Txt>
              </>
            )}
          </Card>
        </Section>

        <Section title="Coming together">
          <Card>
            <Txt weight="700" style={{ marginBottom: 4 }}>Holdings + verdict lens</Txt>
            <Txt tone="muted" variant="small">
              The holdings table with verdict/conviction, diagnostics and risk renders here
              from this same data layer (P4).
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
