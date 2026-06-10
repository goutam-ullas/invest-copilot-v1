import { useState, useMemo } from "react";
import { ScrollView, View, Pressable, ActivityIndicator, FlatList } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import {
  ideasToday, watchlistGet, symbolLookup, sectorResearch, fetchMacroSnapshot,
  ipoCalendar,
} from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import {
  Screen, Section, Card, Txt, Pill, useTheme,
  SearchBar, SegmentedControl,
} from "../../ui";
import { OpportunityCard } from "../../components/OpportunityCard";
import { WatchlistRow } from "../../components/WatchlistRow";

type Tab = "ideas" | "saved" | "sectors" | "ipos";
const TABS = [
  { key: "ideas" as const, label: "Ideas" },
  { key: "saved" as const, label: "Saved" },
  { key: "sectors" as const, label: "Sectors" },
  { key: "ipos" as const, label: "IPOs" },
];

export default function OpportunitiesScreen() {
  const t = useTheme();
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("ideas");
  const [search, setSearch] = useState("");
  const [showMacro, setShowMacro] = useState(false);

  const ideas = useQuery({ queryKey: ["ideas", "today"], queryFn: () => ideasToday(20) });
  const saved = useQuery({ queryKey: ["watchlist"], queryFn: () => watchlistGet("us"), enabled: tab === "saved" });
  const sectors = useQuery({ queryKey: ["sector-research"], queryFn: () => sectorResearch(), enabled: tab === "sectors" });
  const ipos = useQuery({ queryKey: ["ipo-calendar"], queryFn: () => ipoCalendar(), enabled: tab === "ipos" });

  const lookupQ = useQuery({
    queryKey: ["symbol-lookup", search],
    queryFn: () => symbolLookup(search),
    enabled: search.trim().length >= 1,
  });

  const macro = useQuery({
    queryKey: ["macro-snapshot"],
    queryFn: () => fetchMacroSnapshot(),
    enabled: showMacro,
  });

  const ideaList = ideas.data?.ideas ?? [];
  const savedList = saved.data?.items ?? [];
  const lookupResults = lookupQ.data?.results ?? [];
  const sectorList: any[] = sectors.data?.sectors ?? [];

  const showLookup = search.trim().length >= 1;

  return (
    <Screen edges={["top"]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        <Txt variant="title" weight="800">Opportunities</Txt>

        {/* Search */}
        <SearchBar
          value={search}
          onChangeText={setSearch}
          placeholder="Search symbols..."
        />

        {/* Lookup results overlay */}
        {showLookup ? (
          <Card>
            {lookupQ.isLoading ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 4 }}>
                <ActivityIndicator size="small" color={t.accent} />
                <Txt tone="muted" variant="small">Searching…</Txt>
              </View>
            ) : lookupResults.length === 0 ? (
              <Txt tone="muted" variant="small">No matches for "{search}"</Txt>
            ) : (
              lookupResults.slice(0, 8).map((r, i) => (
                <Pressable
                  key={`${r.symbol}-${i}`}
                  onPress={() => { setSearch(""); router.push(`/symbol/${r.symbol}`); }}
                  style={{
                    flexDirection: "row", justifyContent: "space-between",
                    alignItems: "center", paddingVertical: 10,
                    borderBottomWidth: i < lookupResults.length - 1 ? 0.5 : 0,
                    borderColor: t.border,
                  }}
                >
                  <View style={{ flexShrink: 1 }}>
                    <Txt weight="700">{r.symbol}</Txt>
                    {r.name ? <Txt variant="caption" tone="muted" numberOfLines={1}>{r.name}</Txt> : null}
                  </View>
                  <Txt variant="caption" tone="accent">View</Txt>
                </Pressable>
              ))
            )}
          </Card>
        ) : null}

        {/* Segment toggle */}
        {!showLookup ? (
          <>
            <SegmentedControl
              segments={TABS}
              selected={tab}
              onSelect={setTab as (k: string) => void}
            />

            {tab === "ideas" ? (
              <IdeasTab ideas={ideaList} loading={ideas.isLoading} error={ideas.isError} theme={t} />
            ) : tab === "saved" ? (
              <SavedTab items={savedList} loading={saved.isLoading} error={saved.isError} refetch={() => saved.refetch()} theme={t} />
            ) : tab === "sectors" ? (
              <SectorsTab sectors={sectorList} loading={sectors.isLoading} error={sectors.isError} theme={t} />
            ) : (
              <IpoTab data={ipos.data} loading={ipos.isLoading} error={ipos.isError} theme={t} />
            )}

            {/* Market backdrop */}
            <Section title="Market backdrop">
              <Pressable onPress={() => setShowMacro(m => !m)}>
                <Card>
                  {!showMacro ? (
                    <Txt tone="muted" variant="small">Tap to load macro snapshot</Txt>
                  ) : macro.isLoading ? (
                    <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                      <ActivityIndicator size="small" color={t.accent} />
                      <Txt tone="muted" variant="small">Loading macro…</Txt>
                    </View>
                  ) : macro.isError || !macro.data ? (
                    <Txt tone="muted" variant="small">Couldn't load macro data</Txt>
                  ) : (
                    <MacroCard data={macro.data} theme={t} />
                  )}
                </Card>
              </Pressable>
            </Section>
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}

function IdeasTab({ ideas, loading, error, theme }: { ideas: any[]; loading: boolean; error: boolean; theme: ReturnType<typeof useTheme> }) {
  if (loading) {
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <ActivityIndicator color={theme.accent} />
        <Txt tone="muted" variant="small">Loading ideas…</Txt>
      </View>
    );
  }
  if (error) {
    return <Card><Txt tone="bad" weight="700">Couldn't load ideas</Txt></Card>;
  }
  if (ideas.length === 0) {
    return <Card><Txt tone="muted" variant="small">No ideas right now.</Txt></Card>;
  }
  return <>{ideas.map((idea) => <OpportunityCard key={idea.symbol} idea={idea} />)}</>;
}

function SavedTab({
  items, loading, error, refetch, theme,
}: {
  items: any[]; loading: boolean; error: boolean; refetch: () => void; theme: ReturnType<typeof useTheme>;
}) {
  if (loading) {
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <ActivityIndicator color={theme.accent} />
        <Txt tone="muted" variant="small">Loading…</Txt>
      </View>
    );
  }
  if (error) {
    return <Card><Txt tone="bad" weight="700">Couldn't load watchlist</Txt></Card>;
  }
  if (items.length === 0) {
    return <Card><Txt tone="muted" variant="small">Nothing saved yet. Open a symbol and save it to track it here.</Txt></Card>;
  }
  return <>{items.map((it) => <WatchlistRow key={it.watchlist_id} item={it} onRemoved={refetch} />)}</>;
}

function SectorsTab({
  sectors, loading, error, theme,
}: {
  sectors: any[]; loading: boolean; error: boolean; theme: ReturnType<typeof useTheme>;
}) {
  const router = useRouter();
  if (loading) {
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <ActivityIndicator color={theme.accent} />
        <Txt tone="muted" variant="small">Loading sectors…</Txt>
      </View>
    );
  }
  if (error || sectors.length === 0) {
    return <Card><Txt tone="muted" variant="small">Sector research not available yet.</Txt></Card>;
  }
  return (
    <>
      {sectors.map((s: any) => (
        <Pressable
          key={s.sector ?? s.name}
          onPress={() => {
            const sym = s.top_picks?.[0]?.symbol;
            if (sym) router.push(`/symbol/${sym}`);
          }}
          style={{ marginBottom: space.sm }}
        >
          <Card>
            <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <Txt weight="700">{s.sector ?? s.name ?? "—"}</Txt>
              {s.cycle_position ? <Pill tone="accent">{s.cycle_position}</Pill> : null}
            </View>
            {s.score != null ? (
              <Txt variant="caption" tone="muted">Score: {s.score}</Txt>
            ) : null}
            {s.top_picks?.length ? (
              <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
                Top: {s.top_picks.slice(0, 3).map((p: any) => p.symbol ?? p).join(", ")}
              </Txt>
            ) : null}
          </Card>
        </Pressable>
      ))}
    </>
  );
}

function IpoTab({
  data, loading, error, theme,
}: {
  data: any; loading: boolean; error: boolean; theme: ReturnType<typeof useTheme>;
}) {
  const router = useRouter();
  if (loading) {
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <ActivityIndicator color={theme.accent} />
        <Txt tone="muted" variant="small">Loading IPOs…</Txt>
      </View>
    );
  }
  if (error) {
    return <Card><Txt tone="bad" weight="700">Couldn't load IPO calendar</Txt></Card>;
  }
  const upcoming: any[] = data?.upcoming ?? [];
  const recent: any[] = data?.recent ?? [];
  const all = [...upcoming, ...recent];
  if (all.length === 0) {
    return <Card><Txt tone="muted" variant="small">No IPOs tracked yet.</Txt></Card>;
  }
  return (
    <>
      {upcoming.length > 0 ? (
        <View style={{ marginBottom: space.sm }}>
          <Txt variant="caption" weight="700" tone="muted" style={{ marginBottom: 6 }}>UPCOMING</Txt>
          {upcoming.map((ipo: any) => (
            <Pressable
              key={ipo.symbol}
              onPress={() => router.push(`/symbol/${ipo.symbol}`)}
              style={{ marginBottom: space.sm }}
            >
              <Card>
                <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                  <Txt weight="700">{ipo.symbol}</Txt>
                  <Pill tone="accent">{ipo.expected_date || "TBD"}</Pill>
                </View>
                {ipo.company_name ? <Txt variant="small" tone="muted" numberOfLines={1}>{ipo.company_name}</Txt> : null}
                {ipo.price_range ? (
                  <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
                    Range: {ipo.price_range}
                  </Txt>
                ) : null}
                {ipo.valuation_range ? (
                  <Txt variant="caption" tone="muted">
                    Valuation: {ipo.valuation_range}
                  </Txt>
                ) : null}
              </Card>
            </Pressable>
          ))}
        </View>
      ) : null}
      {recent.length > 0 ? (
        <View>
          <Txt variant="caption" weight="700" tone="muted" style={{ marginBottom: 6 }}>RECENT</Txt>
          {recent.map((ipo: any) => (
            <Pressable
              key={ipo.symbol}
              onPress={() => router.push(`/symbol/${ipo.symbol}`)}
              style={{ marginBottom: space.sm }}
            >
              <Card>
                <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
                  <View style={{ flex: 1 }}>
                    <Txt weight="700">{ipo.symbol}</Txt>
                    {ipo.company_name ? <Txt variant="caption" tone="muted" numberOfLines={1}>{ipo.company_name}</Txt> : null}
                  </View>
                  <View style={{ alignItems: "flex-end" }}>
                    {ipo.ipo_date ? <Txt variant="caption" tone="muted">{ipo.ipo_date}</Txt> : null}
                    {ipo.ipo_price != null ? <Txt variant="caption" weight="700">${ipo.ipo_price}</Txt> : null}
                  </View>
                </View>
              </Card>
            </Pressable>
          ))}
        </View>
      ) : null}
    </>
  );
}

function MacroCard({ data, theme }: { data: any; theme: ReturnType<typeof useTheme> }) {
  const regime = data?.regime;
  const indicators: any[] = data?.indicators ?? [];
  const topIndicators = indicators.slice(0, 4);

  const regimeTone = regime?.regime === "expansion" ? "good" : regime?.regime === "recession" ? "bad" : "warn";

  return (
    <View>
      {regime ? (
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <Txt weight="700">Regime</Txt>
          <Pill tone={regimeTone}>{regime.regime ?? "—"}</Pill>
        </View>
      ) : null}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        {topIndicators.map((ind: any) => (
          <View key={ind.indicator} style={{ minWidth: "40%", flex: 1 }}>
            <Txt variant="caption" tone="muted">{ind.label ?? ind.indicator}</Txt>
            <Txt variant="label" weight="700">{ind.value_fmt ?? "—"}</Txt>
          </View>
        ))}
      </View>
    </View>
  );
}
