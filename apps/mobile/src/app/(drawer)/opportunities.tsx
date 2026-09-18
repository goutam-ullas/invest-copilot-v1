import { useState } from "react";
import { ScrollView, View, Pressable, ActivityIndicator, FlatList, TextInput, StyleSheet } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import {
  opportunities, watchlistGet, symbolLookup, sectorResearch, fetchMacroSnapshot,
  ipoCalendar, nlScreen,
  type NlScreenResponse, type NlScreenRow, type NlScreenFilter,
} from "@dawo/core";
import { radius, space, fontSize } from "@dawo/tokens";
import {
  Screen, Card, Txt, Pill, Button, useTheme,
  SearchBar, SegmentedControl,
} from "../../ui";
import { OpportunityCard } from "../../components/OpportunityCard";
import { WatchlistRow } from "../../components/WatchlistRow";

type Tab = "ideas" | "screen";
type OnlySegment = "saved" | "sectors" | "ipos" | "macro";

// The Research surface keeps the screener inline as a second tab. Saved / IPOs /
// Sectors / Market backdrop are now their own drawer menu items — separate
// routes rendered via <OpportunitiesView only="…" /> (no in-view tabs).
const TABS = [
  { key: "ideas" as const, label: "Research" },
  { key: "screen" as const, label: "Screen" },
];

export function OpportunitiesView({ only }: { only?: OnlySegment }) {
  const t = useTheme();
  const router = useRouter();
  const locked = !!only;
  const [tab, setTab] = useState<Tab>("ideas");
  const [search, setSearch] = useState("");

  // Research feed (current analyst_research POSITIVE pool) — same source as the
  // Today strip. The Saved / Sectors / IPOs / Market-backdrop queries only run
  // on their own dedicated routes (each its own drawer menu item).
  const ideas = useQuery({ queryKey: ["opportunities", "ideas"], queryFn: () => opportunities(20), enabled: !locked });
  const saved = useQuery({ queryKey: ["watchlist"], queryFn: () => watchlistGet("us"), enabled: only === "saved" });
  const sectors = useQuery({ queryKey: ["sector-research"], queryFn: () => sectorResearch(), enabled: only === "sectors" });
  const ipos = useQuery({ queryKey: ["ipo-calendar"], queryFn: () => ipoCalendar(), enabled: only === "ipos" });
  const macro = useQuery({ queryKey: ["macro-snapshot"], queryFn: () => fetchMacroSnapshot(), enabled: only === "macro" });

  const lookupQ = useQuery({
    queryKey: ["symbol-lookup", search],
    queryFn: () => symbolLookup(search),
    enabled: !locked && search.trim().length >= 1,
  });

  // NL screener — state lifted to the screen so it survives tab switches.
  const [screenInput, setScreenInput] = useState("");
  const [screenQuery, setScreenQuery] = useState("");
  const screenQ = useQuery({
    queryKey: ["nl-screen", screenQuery],
    queryFn: () => nlScreen(screenQuery),
    enabled: !locked && tab === "screen" && screenQuery.trim().length > 0,
  });
  const runScreen = (text: string) => {
    const v = text.trim();
    if (!v) return;
    setScreenInput(v);
    setScreenQuery(v);
  };

  const ideaList = ideas.data?.opportunities ?? [];
  const savedList = saved.data?.items ?? [];
  const lookupResults = lookupQ.data?.results ?? [];
  const sectorList: any[] = sectors.data?.sectors ?? [];

  const showLookup = search.trim().length >= 1;

  // ── Dedicated segment routes (Saved / Sectors / IPOs / Market backdrop) ──
  // Each is its own drawer menu item; render only that segment — no tabs.
  if (only) {
    return (
      <Screen edges={[]}>
        <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
          {only === "saved" ? (
            <SavedTab items={savedList} loading={saved.isLoading} error={saved.isError} refetch={() => saved.refetch()} theme={t} />
          ) : only === "sectors" ? (
            <SectorsTab sectors={sectorList} loading={sectors.isLoading} error={sectors.isError} theme={t} />
          ) : only === "ipos" ? (
            <IpoTab data={ipos.data} loading={ipos.isLoading} error={ipos.isError} theme={t} />
          ) : only === "macro" ? (
            macro.isLoading ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator size="small" color={t.accent} />
                <Txt tone="muted" variant="small">Loading macro…</Txt>
              </View>
            ) : macro.isError || !macro.data ? (
              <Card><Txt tone="muted" variant="small">Couldn't load macro data</Txt></Card>
            ) : (
              <Card><MacroCard data={macro.data} theme={t} /></Card>
            )
          ) : null}
        </ScrollView>
      </Screen>
    );
  }

  return (
    <Screen edges={[]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        {/* Search (title now lives in the top bar) */}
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
            ) : (
              <ScreenTab
                theme={t}
                input={screenInput}
                setInput={setScreenInput}
                onRun={runScreen}
                submitted={screenQuery.trim().length > 0}
                loading={screenQ.isLoading}
                error={screenQ.isError}
                data={screenQ.data}
              />
            )}
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}

// The "opportunities" route is the Research surface.
export default function OpportunitiesScreen() {
  return <OpportunitiesView />;
}

function IdeasTab({ ideas, loading, error, theme }: { ideas: any[]; loading: boolean; error: boolean; theme: ReturnType<typeof useTheme> }) {
  if (loading) {
    return (
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <ActivityIndicator color={theme.accent} />
        <Txt tone="muted" variant="small">Loading research…</Txt>
      </View>
    );
  }
  if (error) {
    return <Card><Txt tone="bad" weight="700">Couldn't load research</Txt></Card>;
  }
  if (ideas.length === 0) {
    return (
      <Card>
        <Txt tone="muted" variant="small">
          No fresh research candidates right now — Dawo refreshes this as coverage updates.
        </Txt>
      </Card>
    );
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

/* ── NL Screener ──────────────────────────────────────────────────────── */
const PRESETS = [
  { label: "Defensive dividends", q: "Find defensive dividend stocks in consumer staples and utilities with yield above 3%" },
  { label: "Growth at a fair price", q: "High-growth tech stocks with revenue growth above 20% and PE under 30" },
  { label: "Quality value", q: "Quality large cap stocks with high ROE and PE below 20" },
  { label: "Healthcare & financials", q: "Screen for quality stocks in healthcare and financials sectors" },
  { label: "Income + growth", q: "Stocks with dividend yield above 2% and revenue growth above 10%" },
];

const FIELD_LABEL: Record<string, string> = {
  sector: "Sector", pe_fwd: "P/E", ps_fwd: "P/S", ev_ebitda: "EV/EBITDA", market_cap: "Mkt cap",
  div_yield: "Yield", eps_growth: "Growth", peg: "PEG", roe: "ROE", vol_1y: "Volatility", price: "Price",
  score_quality: "Quality", score_growth: "Growth", score_value: "Value", score_momentum: "Momentum",
};

function fmtMcap(n: number): string {
  if (n >= 1e12) return `$${(n / 1e12).toFixed(1)}T`;
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(0)}M`;
  return `$${n.toFixed(0)}`;
}

function filterLabel(f: NlScreenFilter): string {
  const name = FIELD_LABEL[f.field] ?? f.field;
  if (f.field === "sector") return String(f.value);
  if (f.field.startsWith("score_")) return `${name} tilt`;
  let v: string;
  if (f.field === "market_cap" && typeof f.value === "number") v = fmtMcap(f.value);
  else if ((f.field === "div_yield" || f.field === "eps_growth" || f.field === "vol_1y") && typeof f.value === "number") v = `${(f.value * 100).toFixed(0)}%`;
  else v = String(f.value);
  return `${name} ${f.operator} ${v}`;
}

function ScreenTab({
  theme, input, setInput, onRun, submitted, loading, error, data,
}: {
  theme: ReturnType<typeof useTheme>;
  input: string;
  setInput: (s: string) => void;
  onRun: (text: string) => void;
  submitted: boolean;
  loading: boolean;
  error: boolean;
  data?: NlScreenResponse;
}) {
  const t = theme;
  const router = useRouter();
  const results = data?.results ?? [];
  const filters = data?.filters_applied ?? [];
  const parseFailed = !!data && !data.ok;

  return (
    <View style={{ gap: space.md }}>
      <TextInput
        value={input}
        onChangeText={setInput}
        onSubmitEditing={() => onRun(input)}
        placeholder="Describe what you're looking for…"
        placeholderTextColor={t.muted}
        returnKeyType="search"
        multiline
        style={{
          backgroundColor: t.inputBg, borderColor: t.border, borderWidth: StyleSheet.hairlineWidth,
          borderRadius: radius.md, color: t.text, paddingHorizontal: 12, paddingVertical: 10,
          fontSize: fontSize.body, minHeight: 46,
        }}
      />
      <Button title="Screen" onPress={() => onRun(input)} disabled={!input.trim()} />

      {!submitted ? (
        <View style={{ gap: 8 }}>
          <Txt variant="caption" tone="muted">Or try one of these:</Txt>
          {PRESETS.map((p) => (
            <Pressable key={p.label} onPress={() => onRun(p.q)}>
              <Card>
                <Txt variant="small" weight="700">{p.label}</Txt>
                <Txt variant="caption" tone="muted" numberOfLines={1} style={{ marginTop: 2 }}>{p.q}</Txt>
              </Card>
            </Pressable>
          ))}
        </View>
      ) : loading ? (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <ActivityIndicator color={t.accent} />
          <Txt tone="muted" variant="small">Screening…</Txt>
        </View>
      ) : error ? (
        <Card><Txt tone="bad" weight="700">Couldn't run that screen</Txt></Card>
      ) : parseFailed ? (
        <Card>
          <Txt tone="muted" variant="small">
            I couldn't read that into filters — try naming a sector, P/E, growth, dividend yield, or market cap
            (e.g. "quality healthcare under 20x P/E").
          </Txt>
        </Card>
      ) : (
        <View style={{ gap: space.sm }}>
          {filters.length ? (
            <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 6 }}>
              <Txt variant="caption" tone="muted">Reading your screen:</Txt>
              {filters.map((f, i) => <Pill key={i} tone="accent">{filterLabel(f)}</Pill>)}
            </View>
          ) : null}
          <Txt variant="caption" tone="muted">
            {results.length} {results.length === 1 ? "match" : "matches"}
            {(data?.total_matches ?? 0) > results.length ? ` (top ${results.length} of ${data!.total_matches})` : ""}
          </Txt>
          {results.length === 0 ? (
            <Card><Txt tone="muted" variant="small">No matches — try relaxing a filter.</Txt></Card>
          ) : (
            results.map((r) => (
              <ScreenResultRow key={r.symbol} row={r} t={t} onPress={() => router.push(`/symbol/${r.symbol}`)} />
            ))
          )}
        </View>
      )}
    </View>
  );
}

function ScreenResultRow({ row, t, onPress }: { row: NlScreenRow; t: ReturnType<typeof useTheme>; onPress: () => void }) {
  const metrics: string[] = [];
  if (typeof row.pe_fwd === "number") metrics.push(`P/E ${row.pe_fwd.toFixed(1)}`);
  if (typeof row.div_yield === "number" && row.div_yield > 0) metrics.push(`Yield ${(row.div_yield * 100).toFixed(1)}%`);
  if (typeof row.eps_growth === "number") metrics.push(`Growth ${(row.eps_growth * 100).toFixed(0)}%`);
  if (typeof row.market_cap === "number") metrics.push(fmtMcap(row.market_cap));

  return (
    <Pressable onPress={onPress}>
      <Card style={{ marginBottom: 8 }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start" }}>
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <Txt variant="subtitle" weight="800">{row.symbol}</Txt>
              {row.sector ? <Txt variant="caption" tone="muted" numberOfLines={1}>{row.sector}</Txt> : null}
            </View>
            {metrics.length ? (
              <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>{metrics.join("   ·   ")}</Txt>
            ) : null}
            <Txt variant="caption" tone="accent" weight="700" style={{ marginTop: 4 }}>Research →</Txt>
          </View>
          {typeof row.price === "number" ? (
            <Txt variant="small" weight="700" style={{ fontVariant: ["tabular-nums"] }}>${row.price.toFixed(2)}</Txt>
          ) : null}
        </View>
      </Card>
    </Pressable>
  );
}
