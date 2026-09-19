/**
 * Research paths — the new-money allocator.
 *
 * "I have $X to test" -> Dawo maps where new cash would change
 * the portfolio's balance (concentration dilution, missing sectors, bond carve-out
 * for near-term goals). Research, not stock tips. Pro-gated on the backend; a 403
 * renders an upgrade card. Reached from the Portfolio tab.
 */
import { useState } from "react";
import {
  ScrollView, View, Pressable, TextInput, StyleSheet, Linking,
} from "react-native";
import { useQuery } from "@tanstack/react-query";
import { newMoneyAllocation, type NewMoneyAllocation } from "@dawo/core";
import { space, radius, fontSize, type ThemeTokens } from "@dawo/tokens";
import { Screen, Card, Txt, Pill, Button, SkeletonCard, useTheme } from "../ui";

const QUICK = [1000, 5000, 10000, 25000];
const fmtUsd0 = (n: number) => "$" + Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");

export default function AllocateScreen() {
  const t = useTheme();
  const [input, setInput] = useState("");
  const [amount, setAmount] = useState(0);

  const q = useQuery({
    queryKey: ["new-money", amount],
    queryFn: () => newMoneyAllocation(amount),
    enabled: amount > 0,
    retry: false,
  });

  const run = (n: number) => {
    if (!Number.isFinite(n) || n <= 0) return;
    const rounded = Math.round(n);
    setInput(String(rounded));
    setAmount(rounded);
  };
  const submitInput = () => run(parseFloat(input.replace(/[^0-9.]/g, "")));

  const status = (q.error as { status?: number } | null)?.status;
  const isPro403 = status === 403;
  const data = q.data;
  const allocations = data?.allocations ?? [];
  const summary = data?.summary;

  return (
    <Screen edges={[]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md, paddingBottom: space.xxl }}>
        <Txt variant="small" tone="muted">
          Tell Dawo how much new cash you want to test. It maps where that cash would change your
          portfolio balance. Research, not stock tips.
        </Txt>

        {/* amount input */}
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <View
            style={{
              flex: 1, flexDirection: "row", alignItems: "center",
              backgroundColor: t.inputBg, borderColor: t.border, borderWidth: StyleSheet.hairlineWidth,
              borderRadius: radius.md, paddingHorizontal: 12,
            }}
          >
            <Txt variant="subtitle" tone="muted">$</Txt>
            <TextInput
              value={input}
              onChangeText={setInput}
              onSubmitEditing={submitInput}
              keyboardType="decimal-pad"
              returnKeyType="go"
              placeholder="Amount"
              placeholderTextColor={t.muted}
              style={{ flex: 1, color: t.text, fontSize: fontSize.subtitle, paddingVertical: 12, marginLeft: 4 }}
            />
          </View>
          <Button title="Map it" onPress={submitInput} disabled={!input.trim()} />
        </View>

        {/* quick amounts */}
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {QUICK.map((v) => (
            <Pressable key={v} onPress={() => run(v)}>
              <View
                style={{
                  backgroundColor: t.card2, borderColor: t.border, borderWidth: StyleSheet.hairlineWidth,
                  borderRadius: radius.pill, paddingHorizontal: 14, paddingVertical: 7,
                }}
              >
                <Txt variant="caption" weight="700">{fmtUsd0(v)}</Txt>
              </View>
            </Pressable>
          ))}
        </View>

        {/* results */}
        {amount <= 0 ? null : isPro403 ? (
          <Card style={{ borderColor: t.accentBorder }}>
            <Txt variant="small" weight="800" style={{ marginBottom: 4 }}>Pro feature</Txt>
            <Txt variant="caption" tone="muted" style={{ marginBottom: 12 }}>
              The new-money allocator is part of Dawo Pro. It shows where new cash would change
              portfolio balance before you decide.
            </Txt>
            <Button title="Upgrade" onPress={() => Linking.openURL("https://dawo.ai/#upgrade")} />
          </Card>
        ) : q.isLoading ? (
          <SkeletonCard lines={4} />
        ) : q.isError ? (
          <Card><Txt tone="bad" weight="700">Couldn't build an allocation — try again.</Txt></Card>
        ) : data && !data.ok ? (
          <Card><Txt tone="muted" variant="small">{data.error || "Couldn't build an allocation."}</Txt></Card>
        ) : (
          <View style={{ gap: space.sm }}>
            {summary ? (
              <Txt variant="small" weight="700">
                Deploying {fmtUsd0(summary.new_money ?? amount)}
                {summary.concentration_change ? ` · ${summary.concentration_change}` : ""}
              </Txt>
            ) : null}
            {allocations.length === 0 ? (
              <Card>
                <Txt tone="muted" variant="small">
                  {data?.reason === "feature_disabled"
                    ? "Allocation isn't available right now."
                    : "No paths to show - your portfolio already looks well-balanced."}
                </Txt>
              </Card>
            ) : (
              allocations.map((a, i) => <AllocCard key={`${a.category}-${i}`} t={t} a={a} />)
            )}
          </View>
        )}
      </ScrollView>
    </Screen>
  );
}

function AllocCard({ t, a }: { t: ThemeTokens; a: NewMoneyAllocation }) {
  const meta = a.etf_metadata;
  const hasMeta = !!meta && (meta.symbol != null || meta.expense_ratio != null || meta.dividend_yield != null || !!meta.risk);

  return (
    <Card>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
        <Txt variant="small" weight="800" style={{ flex: 1 }}>{a.category}</Txt>
        <View style={{ alignItems: "flex-end" }}>
          <Txt variant="subtitle" weight="800" style={{ fontVariant: ["tabular-nums"] }}>{fmtUsd0(a.amount)}</Txt>
          <Txt variant="caption" tone="muted">{Math.round(a.pct_of_new_money)}% of new cash</Txt>
        </View>
      </View>
      {a.suggested_vehicle ? (
        <Txt variant="caption" tone="accent" weight="700" style={{ marginTop: 4 }}>{a.suggested_vehicle}</Txt>
      ) : null}
      {a.rationale ? <Txt variant="caption" tone="muted" style={{ marginTop: 6 }}>{a.rationale}</Txt> : null}
      {hasMeta ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
          {meta!.symbol ? <Pill tone="muted">{meta!.symbol}</Pill> : null}
          {meta!.expense_ratio != null ? <Pill tone="muted">{`${meta!.expense_ratio.toFixed(2)}% fee`}</Pill> : null}
          {meta!.dividend_yield != null ? <Pill tone="muted">{`${meta!.dividend_yield.toFixed(1)}% yield`}</Pill> : null}
          {meta!.risk ? <Pill tone="muted">{meta!.risk}</Pill> : null}
        </View>
      ) : null}
    </Card>
  );
}
