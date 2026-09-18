import { View } from "react-native";
import { useRouter } from "expo-router";
import { Pressable } from "react-native";
import type { AnalystIdea } from "@dawo/core";
import { Card, Txt, Pill } from "../ui";

function viewTone(view?: string | null): { tone: "good" | "warn" | "bad"; label: string } {
  const v = (view ?? "").toLowerCase();
  if (v.includes("pos") || v.includes("under") || v.includes("buy")) return { tone: "good", label: "Model above" };
  if (v.includes("neg") || v.includes("over") || v.includes("sell")) return { tone: "bad", label: "Model below" };
  return { tone: "warn", label: "Near model" };
}

/** Strip the "- Common Stock" / "Inc." noise the web cleanCompanyName trims. */
function cleanName(name?: string | null): string {
  if (!name) return "";
  return name.replace(/\s*[-–]\s*(Common Stock|Class [A-Z].*)$/i, "").trim();
}

export function OpportunityCard({ idea }: { idea: AnalystIdea }) {
  const router = useRouter();
  const { tone, label } = viewTone(idea.view);
  // upside_pct is a FRACTION on the wire (e.g. 0.18 = 18%) — scale to percent for display.
  const upside = typeof idea.upside_pct === "number" ? Math.round(idea.upside_pct * 100) : null;

  return (
    <Pressable onPress={() => router.push(`/symbol/${idea.symbol}`)}>
      <Card style={{ marginBottom: 10 }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <Txt variant="subtitle" weight="800">{idea.symbol}</Txt>
              {idea.sector ? <Txt variant="caption" tone="muted">{idea.sector}</Txt> : null}
            </View>
            {idea.name ? <Txt variant="small" tone="muted" numberOfLines={1}>{cleanName(idea.name)}</Txt> : null}
            <Txt variant="caption" tone="accent" weight="700" style={{ marginTop: 2 }}>Research →</Txt>
          </View>
          <View style={{ alignItems: "flex-end", gap: 4 }}>
            <Pill tone={tone}>{label}</Pill>
            {upside !== null ? (
              <Txt variant="small" weight="800" tone={upside >= 0 ? "good" : "bad"}>
                {upside >= 0 ? "+" : ""}{upside}%
              </Txt>
            ) : null}
          </View>
        </View>
        {idea.summary ? (
          <Txt variant="small" tone="muted" numberOfLines={2} style={{ marginTop: 8 }}>
            {idea.summary}
          </Txt>
        ) : null}
      </Card>
    </Pressable>
  );
}
