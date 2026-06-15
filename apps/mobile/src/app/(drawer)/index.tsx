import { useMemo, useState, useCallback } from "react";
import { ScrollView, View, ActivityIndicator, Pressable, RefreshControl } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { portfolioMetrics, enrichedHoldings, portfolioRiskAnalytics, portfolioAccounts, type EnrichedHolding } from "@dawo/core";
import { space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, useTheme, SearchBar, SegmentedControl, SwipeAction } from "../../ui";
import { useAuth } from "../../auth/AuthProvider";
import { HoldingRow } from "../../components/HoldingRow";
import { RiskCard } from "../../components/RiskCard";
import { PerformanceChart } from "../../components/PerformanceChart";
import { AllocationCharts } from "../../components/AllocationCharts";
import { ImportPortfolioButton } from "../../components/ImportPortfolioButton";
import { ActionsCard } from "../../components/ActionsCard";
import { money, pctValue, pnlTone } from "../../lib/verdict";

type SortKey = "value" | "pnl" | "upside" | "weight" | "alpha";
type VerdictFilter = "all" | "positive" | "neutral" | "negative";

const SORT_OPTIONS: { key: SortKey; label: string }[] = [
  { key: "value", label: "Value" },
  { key: "pnl", label: "P&L" },
  { key: "upside", label: "Upside" },
  { key: "weight", label: "Weight" },
];

const VERDICT_SEGMENTS = [
  { key: "all" as const, label: "All" },
  { key: "positive" as const, label: "Positive" },
  { key: "neutral" as const, label: "Neutral" },
  { key: "negative" as const, label: "Negative" },
];

export default function PortfolioScreen() {
  const t = useTheme();
  const router = useRouter();
  const { session, signOut } = useAuth();
  const email = session?.user?.email ?? "";

  const [searchQ, setSearchQ] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("value");
  const [verdictFilter, setVerdictFilter] = useState<VerdictFilter>("all");
  const [accountId, setAccountId] = useState<string | null>(null);

  const accountsQ = useQuery({
    queryKey: ["portfolio", "accounts"],
    queryFn: () => portfolioAccounts(),
  });
  const accounts = accountsQ.data?.accounts ?? [];
  const multiAccount = accounts.length > 1;

  const metrics = useQuery({
    queryKey: ["portfolio", "metrics", "year", accountId ?? "all"],
    queryFn: () => portfolioMetrics("year", accountId),
  });
  const holdingsQ = useQuery({
    queryKey: ["portfolio", "enriched-holdings", accountId ?? "all"],
    queryFn: () => enrichedHoldings("us", accountId),
  });

  const allHoldings = useMemo(() => {
    const list = holdingsQ.data?.holdings ?? [];
    return [...list].sort((a, b) => (b.mkt_value ?? 0) - (a.mkt_value ?? 0));
  }, [holdingsQ.data]);

  const holdings = useMemo(() => {
    let list = allHoldings;
    if (searchQ.trim()) {
      const q = searchQ.trim().toUpperCase();
      list = list.filter(h =>
        h.symbol.toUpperCase().includes(q) ||
        (h.sector ?? "").toUpperCase().includes(q)
      );
    }
    if (verdictFilter !== "all") {
      list = list.filter(h => {
        const v = (h.analyst_view_raw ?? "").toUpperCase();
        if (verdictFilter === "positive") return v === "POSITIVE";
        if (verdictFilter === "negative") return v === "NEGATIVE";
        return v !== "POSITIVE" && v !== "NEGATIVE";
      });
    }
    return [...list].sort((a, b) => {
      switch (sortBy) {
        case "pnl": return (b.unrealized_pnl_pct ?? 0) - (a.unrealized_pnl_pct ?? 0);
        case "upside": return (b.upside_pct ?? 0) - (a.upside_pct ?? 0);
        case "weight": return (b.current_weight ?? 0) - (a.current_weight ?? 0);
        default: return (b.mkt_value ?? 0) - (a.mkt_value ?? 0);
      }
    });
  }, [allHoldings, searchQ, sortBy, verdictFilter]);

  const riskQ = useQuery({
    queryKey: ["portfolio", "risk-analytics", accountId ?? "all"],
    queryFn: () => portfolioRiskAnalytics(accountId),
    enabled: allHoldings.length > 1,
  });

  const diag = useMemo(() => computeDiagnostics(allHoldings), [allHoldings]);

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
        {/* Account row (title now lives in the top bar) */}
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          {email ? <Txt variant="caption" tone="muted" numberOfLines={1} style={{ flex: 1, marginRight: 8 }}>{email}</Txt> : <View style={{ flex: 1 }} />}
          <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
            <Pill tone="accent">PRO</Pill>
            <Pressable onPress={signOut} hitSlop={8}>
              <Txt variant="caption" tone="muted" weight="700">Sign out</Txt>
            </Pressable>
          </View>
        </View>

        {/* Account filter */}
        {multiAccount ? (
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 6 }}>
            <Pressable
              onPress={() => setAccountId(null)}
              style={{
                paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16,
                backgroundColor: accountId === null ? t.accentBg : "transparent",
                borderWidth: 0.5,
                borderColor: accountId === null ? t.accentBorder : t.border,
              }}
            >
              <Txt variant="caption" weight="700" tone={accountId === null ? "accent" : "muted"}>All</Txt>
            </Pressable>
            {accounts.map(a => (
              <Pressable
                key={a.account_id}
                onPress={() => setAccountId(a.account_id)}
                style={{
                  paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16,
                  backgroundColor: accountId === a.account_id ? t.accentBg : "transparent",
                  borderWidth: 0.5,
                  borderColor: accountId === a.account_id ? t.accentBorder : t.border,
                }}
              >
                <Txt variant="caption" weight="700" tone={accountId === a.account_id ? "accent" : "muted"}>
                  {a.client_name || a.portfolio_type || a.account_id.slice(0, 8)}
                </Txt>
              </Pressable>
            ))}
          </ScrollView>
        ) : null}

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

        {/* Performance chart */}
        {holdings.length > 0 ? (
          <Section title="Performance">
            <PerformanceChart accountId={accountId} />
          </Section>
        ) : null}

        {/* Allocation charts */}
        {holdings.length > 0 ? (
          <Section title="Allocation">
            <AllocationCharts accountId={accountId} />
          </Section>
        ) : null}

        {/* Risk analytics */}
        {holdings.length > 1 ? (
          <Section title="Risk">
            {riskQ.isLoading ? (
              <Card><Row spinner t={t} label="Computing risk…" /></Card>
            ) : riskQ.isError || !riskQ.data ? null : (
              <RiskCard data={riskQ.data} holdings={allHoldings} />
            )}
          </Section>
        ) : null}

        {/* Actions / recommendations */}
        {allHoldings.length > 0 ? (
          <Section title="Actions">
            <ActionsCard accountId={accountId} />
            <Pressable onPress={() => router.push("/allocate")} style={{ marginTop: space.sm }}>
              <Card>
                <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
                  <View style={{ flex: 1, minWidth: 0 }}>
                    <Txt variant="small" weight="700">Put new money to work</Txt>
                    <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>
                      Adding cash? See where it best improves your balance.
                    </Txt>
                  </View>
                  <Txt variant="caption" tone="accent" weight="700">Plan →</Txt>
                </View>
              </Card>
            </Pressable>
            <Pressable onPress={() => router.push("/goals")} style={{ marginTop: space.sm }}>
              <Card>
                <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
                  <View style={{ flex: 1, minWidth: 0 }}>
                    <Txt variant="small" weight="700">Set & track goals</Txt>
                    <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>
                      Targets with progress — Dawo tunes its risk lens to your timeline.
                    </Txt>
                  </View>
                  <Txt variant="caption" tone="accent" weight="700">Goals →</Txt>
                </View>
              </Card>
            </Pressable>
          </Section>
        ) : null}

        {/* Holdings */}
        <Section title={`Holdings${allHoldings.length > 0 ? ` (${allHoldings.length})` : ""}`}>
          {holdingsQ.isLoading ? (
            <Card><Row spinner t={t} label="Loading holdings…" /></Card>
          ) : holdingsQ.isError ? (
            <Card><ErrorBlock error={holdingsQ.error} /></Card>
          ) : allHoldings.length === 0 ? (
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
              <SearchBar
                value={searchQ}
                onChangeText={setSearchQ}
                placeholder="Search holdings…"
              />
              <View style={{ marginTop: space.sm }}>
                <SegmentedControl
                  segments={VERDICT_SEGMENTS}
                  selected={verdictFilter}
                  onSelect={setVerdictFilter as (k: string) => void}
                />
              </View>
              <View style={{ flexDirection: "row", gap: space.sm, marginTop: space.sm }}>
                {SORT_OPTIONS.map(opt => (
                  <Pressable
                    key={opt.key}
                    onPress={() => setSortBy(opt.key)}
                    style={{
                      paddingHorizontal: 10, paddingVertical: 4,
                      borderRadius: 8,
                      backgroundColor: sortBy === opt.key ? t.accentBg : "transparent",
                      borderWidth: 0.5,
                      borderColor: sortBy === opt.key ? t.accentBorder : t.border,
                    }}
                  >
                    <Txt variant="caption" weight="700" tone={sortBy === opt.key ? "accent" : "muted"}>
                      {opt.label}
                    </Txt>
                  </Pressable>
                ))}
              </View>
              <View style={{ marginTop: space.sm, gap: 0 }}>
                {holdings.length === 0 ? (
                  <Card>
                    <Txt tone="muted" variant="small">No holdings match your filters.</Txt>
                  </Card>
                ) : (
                  holdings.map((h) => (
                    <SwipeAction
                      key={`${h.symbol}-${h.account_id ?? ""}`}
                      rightActions={[
                        { label: "Research", color: t.accent, onPress: () => router.push(`/symbol/${h.symbol}`) },
                        { label: "Ask", color: t.toneInfo, onPress: () => router.push(`/chat?ask=${encodeURIComponent(`What's your take on ${h.symbol}?`)}&symbol=${h.symbol}`) },
                      ]}
                    >
                      <HoldingRow h={h} />
                    </SwipeAction>
                  ))
                )}
              </View>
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
