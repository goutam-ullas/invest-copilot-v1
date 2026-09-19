import { useState } from "react";
import { View, Pressable, StyleSheet } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { portfolioActionPlan } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Card, Txt, Pill, useTheme } from "../ui";
import { SkeletonCard } from "../ui/Skeleton";

type ActionItem = {
  symbol: string;
  action: string;
  reasons: string[];
  current_weight?: number;
  conviction?: number;
  urgency?: string;
  sector?: string;
  upside_pct?: number;
  portfolio_fit_score?: number;
  view?: string;
};

function urgencyTone(u?: string): "bad" | "warn" | "good" | undefined {
  if (u === "high") return "bad";
  if (u === "medium") return "warn";
  return undefined;
}

function actionTone(action: string): "bad" | "warn" | "good" | "accent" {
  if (action === "trim" || action === "sell") return "bad";
  if (action === "add" || action === "buy") return "good";
  return "accent";
}

export function ActionsCard({ accountId }: { accountId?: string | null }) {
  const t = useTheme();
  const router = useRouter();
  const [expanded, setExpanded] = useState(false);

  const q = useQuery({
    queryKey: ["portfolio", "action-plan", accountId ?? "all"],
    queryFn: () => portfolioActionPlan(accountId),
    staleTime: 5 * 60_000,
  });

  if (q.isLoading) return <SkeletonCard lines={3} />;
  if (q.isError || !q.data?.ok) return null;

  const { diagnosis, actions, impact } = q.data;
  const trims: ActionItem[] = actions?.trim ?? [];
  const adds: ActionItem[] = actions?.add ?? [];
  const holds: ActionItem[] = actions?.hold ?? [];
  const flags: string[] = diagnosis?.risk_flags ?? [];

  const hasActions = trims.length > 0 || adds.length > 0;
  if (!hasActions && flags.length === 0) return null;

  return (
    <Card>
      <Pressable
        onPress={() => setExpanded((e) => !e)}
        style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}
      >
        <Txt weight="700">Research paths</Txt>
        <View style={{ flexDirection: "row", gap: 6, alignItems: "center" }}>
          {trims.length > 0 ? (
            <Pill tone="bad">{trims.length} trim</Pill>
          ) : null}
          {adds.length > 0 ? (
            <Pill tone="good">{adds.length} add</Pill>
          ) : null}
          <Txt variant="caption" tone="muted">{expanded ? "▲" : "▼"}</Txt>
        </View>
      </Pressable>

      {/* Risk flags */}
      {flags.length > 0 ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 10 }}>
          {flags.map((f, i) => (
            <Pill key={i} tone="warn">{f}</Pill>
          ))}
        </View>
      ) : null}

      {expanded ? (
        <View style={{ marginTop: 12, gap: 8 }}>
          {/* Trim actions */}
          {trims.map((item) => (
            <Pressable
              key={item.symbol}
              onPress={() => router.push(`/symbol/${item.symbol}`)}
              style={{
                flexDirection: "row", justifyContent: "space-between", alignItems: "center",
                backgroundColor: t.toneBadBg,
                borderColor: t.toneBadBorder,
                borderWidth: StyleSheet.hairlineWidth,
                borderRadius: radius.md, padding: 10,
              }}
            >
              <View style={{ flex: 1 }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 6, marginBottom: 2 }}>
                  <Txt weight="700">{item.symbol}</Txt>
                  <Pill tone="bad">Trim</Pill>
                  {item.urgency ? <Pill tone={urgencyTone(item.urgency) ?? "muted"}>{item.urgency}</Pill> : null}
                </View>
                <Txt variant="caption" tone="muted" numberOfLines={2}>
                  {item.reasons?.join(" · ") || "—"}
                </Txt>
              </View>
              {item.current_weight != null ? (
                <Txt variant="caption" weight="700" style={{ marginLeft: 8 }}>
                  {item.current_weight.toFixed(1)}%
                </Txt>
              ) : null}
            </Pressable>
          ))}

          {/* Add actions */}
          {adds.map((item) => (
            <Pressable
              key={item.symbol}
              onPress={() => router.push(`/symbol/${item.symbol}`)}
              style={{
                flexDirection: "row", justifyContent: "space-between", alignItems: "center",
                backgroundColor: t.toneGoodBg,
                borderColor: t.toneGoodBorder,
                borderWidth: StyleSheet.hairlineWidth,
                borderRadius: radius.md, padding: 10,
              }}
            >
              <View style={{ flex: 1 }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 6, marginBottom: 2 }}>
                  <Txt weight="700">{item.symbol}</Txt>
                  <Pill tone="good">Add</Pill>
                  {item.sector ? <Txt variant="caption" tone="muted">{item.sector}</Txt> : null}
                </View>
                <Txt variant="caption" tone="muted" numberOfLines={2}>
                  {item.reasons?.join(" · ") || "—"}
                </Txt>
              </View>
              {item.upside_pct != null ? (
                <Txt variant="caption" weight="700" tone="good" style={{ marginLeft: 8 }}>
                  +{item.upside_pct.toFixed(0)}%
                </Txt>
              ) : null}
            </Pressable>
          ))}

          {/* Simulate link */}
          {hasActions ? (
            <Pressable
              onPress={() => {
                const prompt = `Simulate the action plan: ${trims.map((t) => `trim ${t.symbol}`).join(", ")}${adds.length > 0 ? `, add ${adds.map((a) => a.symbol).join(", ")}` : ""}`;
                router.push(`/chat?ask=${encodeURIComponent(prompt)}`);
              }}
              style={{
                alignSelf: "flex-start",
                paddingHorizontal: 12, paddingVertical: 6,
                borderRadius: radius.md,
                backgroundColor: t.accentBg,
                borderColor: t.accentBorder,
                borderWidth: StyleSheet.hairlineWidth,
              }}
            >
              <Txt variant="caption" tone="accent" weight="700">Simulate in chat</Txt>
            </Pressable>
          ) : null}

          {/* Impact summary */}
          {impact ? (
            <View style={{ flexDirection: "row", gap: 10, marginTop: 4 }}>
              {impact.sector_gaps?.length > 0 ? (
                <Txt variant="caption" tone="muted">
                  Missing: {impact.sector_gaps.join(", ")}
                </Txt>
              ) : null}
            </View>
          ) : null}
        </View>
      ) : null}
    </Card>
  );
}
