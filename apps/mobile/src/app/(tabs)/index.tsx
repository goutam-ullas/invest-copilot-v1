import { useMemo } from "react";
import { ScrollView, View, ActivityIndicator, Pressable, RefreshControl } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { portfolioMetrics, enrichedHoldings, portfolioRiskAnalytics, type EnrichedHolding } from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, useTheme } from "../../ui";
import { useAuth } from "../../auth/AuthProvider";
import { HoldingRow } from "../../components/HoldingRow";
import { RiskCard } from "../../components/RiskCard";
import { ImportPortfolioButton } from "../../components/ImportPortfolioButton";
import { money, pctValue, pnlTone } from "../../lib/verdict";

export default function PortfolioScreen() {
  const t = useTheme();
  const { session, signOut } = useAuth();
  const email = session?.user?.email ?? "";

  // Live, authenticated data via @dawo/core → adapter → backend (P2 token).
  const metrics = useQuery({
    queryKey: ["portfolio", "metrics", "year"],
    queryFn: () => portfolioMetrics("year"),
  });
  const holdingsQ = useQuery({
    queryKey: ["portfolio", "enriched-holdings"],
    queryFn: () => enrichedHoldings("us"),
  });

  const holdings = useMemo(() => {
    const list = holdingsQ.data?.holdings ?? [];
    return [...list].sort((a, b) => (b.mkt_value ?? 0) - (a.mkt_value ?? 0));
  }, [holdingsQ.data]);

  const riskQ = useQuery({
    queryKey: ["portfolio", "risk-analytics"],
    queryFn: () => portfolioRiskAnalytics(),
    enabled: holdings.length > 1,
  });

  const diag = useMemo(() => computeDiagnostics(holdings), [holdings]);

  const m = metrics.data;
  const refreshing = metrics.isFetching || holdingsQ.isFetching;
  const onRefresh = () => {
    metrics.refetch();
    holdingsQ.refetch();
  };

  return (
    <Screen edges={["top"]}>
      <ScrollView
        contentContainerStyle={{ padding: space.lg, gap: space.md }}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={t.accent} />
        }
      >
        {/* Header */}
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <Txt variant="title" weight="800">Portfolio</Txt>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
            <Pill tone="accent">PRO</Pill>
            <Pressable onPress={signOut} hitSlop={8}>
              <Txt variant="caption" tone="muted" weight="700">Sign out</Txt>
            </Pressable>
          </View>
        </View>
        {email ? <Txt variant="caption" tone="muted">{email}</Txt> : null}

        {/* Totals */}
        <Card>
          {metrics.isLoading ? (
            <Row spinner t={t} label="Loading portfolio…" />
          ) : metrics.isError ? (
            <ErrorBlock error={metrics.error} />
          ) : (
            <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
              <View>
                <Txt variant="caption" tone="muted">Total value</Txt>
                <Txt variant="title" weight="800">{money(m?.total_value)}</Txt>
              </View>
              <View style={{ alignItems: "flex-end" }}>
                <Txt variant="caption" tone="muted">Total P&amp;L</Txt>
                <Txt variant="label" weight="800" tone={pnlTone(m?.total_pnl_pct)}>
                  {money(m?.total_pnl)} ({pctValue(typeof m?.total_pnl_pct === "number" ? m.total_pnl_pct * 100 : null)})
                </Txt>
              </View>
            </View>
          )}
        </Card>

        {/* Diagnostics strip */}
        {holdings.length > 0 ? (
          <View style={{ flexDirection: "row", gap: space.sm }}>
            <Stat t={t} label="Holdings" value={String(diag.count)} />
            <Stat t={t} label="Covered" value={`${diag.covered}/${diag.count}`} />
            <Stat
              t={t}
              label="Verdict mix"
              value={`${diag.positive}+ / ${diag.negative}−`}
            />
            <Stat
              t={t}
              label="Flags"
              value={String(diag.flags)}
              tone={diag.flags > 0 ? "bad" : undefined}
            />
          </View>
        ) : null}

        {/* Risk analytics */}
        {holdings.length > 1 ? (
          <Section title="Risk">
            {riskQ.isLoading ? (
              <Card><Row spinner t={t} label="Computing risk…" /></Card>
            ) : riskQ.isError || !riskQ.data ? null : (
              <RiskCard data={riskQ.data} />
            )}
          </Section>
        ) : null}

        {/* Holdings */}
        <Section title="Holdings · verdict lens">
          {holdingsQ.isLoading ? (
            <Card><Row spinner t={t} label="Loading holdings…" /></Card>
          ) : holdingsQ.isError ? (
            <Card><ErrorBlock error={holdingsQ.error} /></Card>
          ) : holdings.length === 0 ? (
            <Card>
              <Txt weight="700" style={{ marginBottom: 4 }}>No holdings yet</Txt>
              <Txt tone="muted" variant="small" style={{ marginBottom: 10 }}>
                Import a CSV (symbol, quantity, avg cost) to populate your holdings — they&apos;ll
                appear here with Dawo&apos;s verdict and conviction. You can also connect a broker on the web.
              </Txt>
              <ImportPortfolioButton onImported={onRefresh} />
            </Card>
          ) : (
            <>
              {holdings.map((h) => <HoldingRow key={`${h.symbol}-${h.account_id ?? ""}`} h={h} />)}
              <View style={{ marginTop: space.sm }}>
                <ImportPortfolioButton onImported={onRefresh} />
              </View>
            </>
          )}
        </Section>
      </ScrollView>
    </Screen>
  );
}

/* ── helpers ───────────────────────────────────────────────────────── */

function computeDiagnostics(holdings: EnrichedHolding[]) {
  let covered = 0, positive = 0, negative = 0, flags = 0;
  for (const h of holdings) {
    if (h.analyst_view_raw != null) covered += 1;
    const v = (h.analyst_view_raw ?? "").toUpperCase();
    if (v === "POSITIVE") positive += 1;
    else if (v === "NEGATIVE") negative += 1;
    if (h.forensic_flag) flags += 1;
  }
  return { count: holdings.length, covered, positive, negative, flags };
}

function Stat({
  t, label, value, tone,
}: {
  t: ReturnType<typeof useTheme>;
  label: string;
  value: string;
  tone?: "bad";
}) {
  return (
    <View
      style={{
        flex: 1,
        backgroundColor: t.card,
        borderColor: t.border,
        borderWidth: 0.5,
        borderRadius: 10,
        paddingVertical: 8,
        paddingHorizontal: 10,
        gap: 2,
      }}
    >
      <Txt variant="caption" tone="muted" numberOfLines={1}>{label}</Txt>
      <Txt variant="label" weight="800" tone={tone === "bad" ? "bad" : undefined}>{value}</Txt>
    </View>
  );
}

function Row({ t, label, spinner }: { t: ReturnType<typeof useTheme>; label: string; spinner?: boolean }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
      {spinner ? <ActivityIndicator color={t.accent} /> : null}
      <Txt tone="muted" variant="small">{label}</Txt>
    </View>
  );
}

function ErrorBlock({ error }: { error: unknown }) {
  return (
    <>
      <Txt tone="bad" weight="700" style={{ marginBottom: 4 }}>Couldn&apos;t load</Txt>
      <Txt tone="muted" variant="small">
        Signed in, but the request failed — likely an empty portfolio or a backend hiccup.
        ({String((error as Error)?.message ?? "error")})
      </Txt>
    </>
  );
}
