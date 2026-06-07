# Dawo Mobile (React Native / Expo) — Full Implementation Plan

> Scope: **the live web surface only** (Portfolio tab, Opportunities tab, Symbol
> deep-dive, Ask-Dawo chat, auth/onboarding/settings, live modals). Deprecated
> screens (standalone AnalysisTerminal, ResearchScreen, StrategyScreen,
> UpdatesScreen, dashboard/wallet) are **out of scope**. Full parity would add
> ~3–4 weeks (the retired screens + their charts).
>
> Stack: Expo SDK 56 · expo-router · TypeScript · victory-native + Skia ·
> Supabase auth · shared `@dawo/core` + `@dawo/tokens`. Backend unchanged except
> CORS/auth + a push endpoint.
>
> Status: **P0 complete** (monorepo + adapter seam + Expo skeleton). This doc
> details P1→P8 + the cross-cutting workstreams.

---

## 1. Principles
1. **Reuse logic, rebuild UI.** ~60–70% (API client, types, utils, state-machines,
   `charts/theme.ts`) moves into `@dawo/core` unchanged-in-spirit; 100% of UI is rebuilt
   in RN primitives. Never fork logic between web and mobile.
2. **Keep web green.** Every phase must leave `apps/web` building and visually identical.
   The P1 extraction is the only step that touches web — gate it hard.
3. **Ship thin verticals.** Each phase is independently buildable and demoable on a device.
4. **Adapter is the only seam.** No `window`/`localStorage`/`document` in shared code —
   everything platform-specific goes through `PlatformAdapter`.
5. **Theme-token discipline.** All color/space/elevation from `@dawo/tokens`; no hardcoded
   colors (same rule that fixed the web light mode).

---

## 2. Architecture (decided)
- **Monorepo**: `packages/{core,tokens}` + `apps/{web,mobile}`. Web standalone for Vercel.
- **Navigation (expo-router)**:
  ```
  app/_layout.tsx                 # providers: Theme, Auth, Query, SafeArea, GestureHandler
  app/(auth)/login.tsx            # unauthed stack
  app/(tabs)/_layout.tsx          # bottom tabs
  app/(tabs)/portfolio.tsx
  app/(tabs)/opportunities.tsx
  app/(tabs)/chat.tsx
  app/symbol/[ticker].tsx         # pushed deep-dive (tabbed inside)
  app/settings.tsx · app/modals/{csv,goal,broker,account,upgrade}.tsx  # presented modals
  ```
  Deep links: `dawo://symbol/AAPL`, `dawo://opportunities`. Replaces `lib/hashRoute.ts`.
- **Data layer**: add **TanStack Query** in the mobile app for caching/retry/refetch/offline
  (the web app fetches imperatively; mobile benefits from a query cache). `@dawo/core`
  exposes plain async functions; the mobile app wraps them in `useQuery`/`useMutation`.
- **State**: port the provider *state-machines* into `@dawo/core/state` (React-free);
  thin RN context wrappers consume them. Watchlist/chat/runs/auth.
- **Theming**: `ThemeProvider` (done) → `useTheme()` returns `ThemeTokens`; a primitives
  kit (`<Card>`, `<Txt>`, `<Pill>`, `<StatGrid>`, `<Section>`, `<Tone>`).
- **Charts**: victory-native (line/bar/area/scatter) + `@shopify/react-native-skia` &
  `react-native-svg` (gauge/treemap/radar/heatmap/hero overlays). Reuse `theme.ts` getters.

---

## 3. Phase breakdown (detailed)

### P1 — Extract shared core + adapters  (~1.5 wks) · **touches web**
**Goal:** `apps/web/src/lib` logic lives in `@dawo/core`, routed through the adapter; web
consumes `@dawo/core` with a localStorage adapter and is byte-identical.

Tasks:
- Move into `packages/core/src`: `types.ts`, `symbolTypes.ts`, `chat-types.ts` (as-is);
  `format.ts`, `glossary.ts`, `signals.ts`, `labels.ts`, `screenerFilters.ts` (as-is);
  `client.ts` + `api.ts` → `core/api/` with web globals replaced by `getAdapter()` calls at
  the ~10 known sites (localStorage/sessionStorage tokens, `window.location`,
  `window.dispatchEvent`, `document.createElement` CSV, Sentry breadcrumb, hostname check).
- Extract provider state-machines → `core/state/{chat,watchlist,auth,runs}.ts` (pure logic;
  the React glue stays per-platform).
- **Web adapter** `apps/web/src/platform/webAdapter.ts`: localStorage KV, `/api` base,
  `STREAM_BASE`, `window.dispatchEvent('dawo-auth-expired')`, anchor-download `saveFile`,
  Sentry/PostHog telemetry. Call `configureCore(webAdapter)` in the web bootstrap.
- Repoint web imports `@/lib/...` → `@dawo/core` (codemod). Add `@dawo/core` path alias to
  `apps/web/tsconfig.json` + Next transpilePackages.
- **Streaming**: keep `streamAdvisorMessage`/`streamAnalysis` reader loop in core; the demo
  token + hostname come from the adapter. Web uses native fetch; mobile uses `expo/fetch`.

Acceptance: `tsc` + `next build` green for web; **light/dark visual pass unchanged**; the
existing web app runs identically against `@dawo/core`. `@dawo/core` typechecks standalone.

### P2 — Auth + navigation shell  (~1 wk)
**Goal:** the mobile app boots, authenticates, and navigates an empty tab/stack shell.

Tasks:
- `npx expo install` the native set (async-storage, secure-store, file-system, linking,
  supabase). Configure Supabase JS with an **expo-secure-store storage adapter** for session
  persistence; demo token in SecureStore via the mobile adapter (done).
- expo-router tree (§2): `(auth)/login`, `(tabs)` with three tabs, `symbol/[ticker]`,
  `settings`, modal group. Tab bar styled from tokens; SF Symbols / vector icons.
- Auth screens: email/password + demo session (reuse `core/state/auth`); `installMobileAdapter()`
  + `setAuthExpiredHandler(() => router.replace('/login'))` in `_layout`.
- Deep-link config (scheme `dawo`, universal links later); biometric unlock stub (P8 wires
  `expo-local-authentication`).
- Providers in `_layout`: Theme, Auth, QueryClient, SafeArea, GestureHandler, StatusBar.

Acceptance: dev build on iOS+Android; login → tabs; logout → login; deep link
`dawo://symbol/AAPL` opens the (empty) symbol route; session survives app restart.

### P3 — Primitives kit + chart-pipeline proof  (~1.5 wks)
**Goal:** the RN design-system primitives + a validated chart pipeline before scaling.

Tasks:
- Primitives in `apps/mobile/src/ui/`: `Txt` (type scale), `Card` (surface+border+elev),
  `Pill`, `Tone` (semantic tint bg/border/text), `StatGrid`, `Section`, `Divider`, `Sheet`,
  `Button`, `Input`, `Skeleton`. All token-driven; light/dark verified.
- Port `charts/theme.ts` into `@dawo/tokens` (or `core`) — already RN-safe; expose
  `getChartColors/getLabelStyle/getGridColors/getSeriesColors` to charts.
- Chart pipeline spike: build **one line + one bar** (e.g. `MarginsTrajectoryChart` +
  `ComparisonBars`) on victory-native using the theme getters; build a **Skia spike** for one
  custom shape (gauge arc or a marker overlay) to de-risk P6's HeroPriceChart overlays.
- Establish chart conventions: a `<ChartFrame>` wrapper (height, axis, legend, tooltip-on-tap),
  responsive sizing from `Dimensions`, and a tap-tooltip pattern (no hover on mobile).

Acceptance: the two charts render correctly in light+dark on device; the Skia spike proves
custom overlays; documented chart recipe the rest of the fleet follows.

### P4 — Portfolio tab  (~2–3 wks)
**Goal:** holdings + diagnostics + risk, with import.
Tasks: holdings `FlatList` (verdict + conviction lens, P&L, sectors), group-by-verdict toggle,
per-row "Analyze" (quota-aware), tap → `symbol/[ticker]`; portfolio metrics header;
`AllocationCharts` (donut + radar — Skia) + `PerformanceChart` (multi-line, window toggles);
concentration/risk cards; **CSV import** (document-picker + `core` parser) and
**account-create** modal; pull-to-refresh + `useQuery` caching.
Acceptance: live portfolio renders from prod API; import flow works; charts match web; offline
shows last-cached snapshot.

### P5 — Opportunities tab  (~1.5 wks)
**Goal:** discovery feed + saved + macro.
Tasks: segmented control **Ideas · Saved · Market backdrop**; `OpportunityCard` (symbol +
company name + verdict + `ScenarioDistribution` mini-chart + Research→ + compare checkbox +
watchlist star); filters sheet; search bar → symbol lookup; watchlist via
`core/state/watchlist`; macro section (`MacroResearchPanel` rebuild) collapsible.
Acceptance: feed paginates; filters + search work; star toggles persist; tapping a card opens
the symbol; scenario distribution renders.

### P6 — Symbol deep-dive + chart fleet  (~3–4 wks) · **critical path**
**Goal:** the full symbol experience + the chart fleet.
Tasks: `symbol/[ticker]` with an inner tab bar (**Overview · Valuation · Conviction ·
Technicals**); sticky header (price, verdict gauge, position actions); evidence/thesis/scenario
sections; financials tables; **the chart fleet** (see §4) — schedule **HeroPriceChart last and
explicitly** (multi-series + marker/event overlays as `AbsoluteFill` RN components over a
victory-native base). Reuse `core` enrichment fetchers + `symbolTypes` narrowing.
Acceptance: every live chart renders in light+dark with parity to web; tab nav smooth; ETF
variant handled; deep-link entry works.

### P7 — Ask-Dawo chat  (~1.5 wks)
**Goal:** streaming chat with artifacts.
Tasks: chat screen (`FlatList` inverted), `expo/fetch` streaming wired to
`core.streamAdvisorMessage` (validate on a **physical device** early); message rendering (token
stream, thinking states, verdict chips); quick-action chips; **artifacts** (research card,
portfolio summary, simulation) presented as RN bottom-sheets/screens; session list + persistence
via `core/state/chat` + AsyncStorage; the "research, not advice" disclaimer.
Acceptance: streaming renders token-by-token on device; artifacts open; sessions persist across
restart; abort works.

### P8 — Push, polish, store  (~2 wks)
**Goal:** ship to TestFlight + Play internal.
Tasks: `expo-notifications` (APNs/FCM) + **backend device-token endpoint** + send hook on the
existing event-driven reanalysis (earnings, ≥10% move, rating change); biometric unlock
(`expo-local-authentication`); offline cache polish (Query persistence); app icons + splash
(light+dark); empty/error/loading states sweep; accessibility pass (labels, dynamic type,
contrast); EAS build profiles (dev/preview/production); store listings, screenshots, privacy
nutrition labels; **Apple 4.2 / financial-app review** prep; submit.
Acceptance: signed builds on TestFlight + Play internal; push delivered end-to-end; deep links +
biometric + offline verified; review submitted.

---

## 4. Chart fleet (live-surface) → RN mapping
Reuse `charts/theme.ts` getters everywhere. Build in this order (easy → boss) within P3/P6.

| Tier | Charts | RN approach | Phase |
|---|---|---|---|
| CSS-only (Views) | FootballFieldChart, SotpWaterfall, MiniCorrelationHeatmap, MetricCard | RN `View`/`Text` + fl ex | P3/P6 |
| Simple (victory) | Margins/BalanceSheet/Financials trajectory, ComparisonBars, ScenarioBars, Tornado, NarrativeSensitivity, shared line | victory-native Line/Bar | P3/P6 |
| Compound (victory) | FCF/CapitalReturn/Guidance composed, Segment{Revenue,Margin,OpInc,Capex,Mix} trends, SegmentRevenueDonut, SectorChart, ScenarioDistribution, PerformanceChart | victory-native multi-series + Cell colors | P6 |
| Custom (Skia/SVG) | GaugeChart, AllocationCharts(Radar), ConcentrationTreemap, RiskHeatmap, FanChart | react-native-skia / react-native-svg | P6 (+P3 spike) |
| Boss | **HeroPriceChart** | victory base + AbsoluteFill overlays (markers, event dots, leader lines) | P6 (scheduled solo) |

Macro: IndicatorTile (mini) + IndicatorDetailDrawer → victory-native.

---

## 5. Cross-cutting workstreams
- **Auth/session**: Supabase + SecureStore storage adapter; demo token; Bearer injection
  reused from `core`; 401 → `onAuthExpired` → router reset. Plan tier gates reused.
- **Streaming**: `expo/fetch` ReadableStream; physical-device validation in P3/P7; retry-once
  on pre-stream TCP reset (already in `core`).
- **Offline/caching**: TanStack Query + `@tanstack/query-async-storage-persister`; stale-while-
  revalidate; cached portfolio/symbol snapshots; offline banner.
- **Push (P8)**: expo-notifications; token registered to a new backend endpoint
  (`POST /push/register`); send on reanalysis events; deep-link payloads to `symbol/[ticker]`.
- **Telemetry**: `@sentry/react-native` + `posthog-react-native` behind the adapter; mirror the
  web event names (`labels.ts`).
- **Errors**: error boundary per route; typed API errors from `core`; toast + retry; Sentry capture.
- **Accessibility**: `accessibilityLabel`/`Role`, Dynamic Type via token scale, 44px targets,
  WCAG contrast (tokens already AA), reduce-motion respect.
- **Currency/format**: reuse `core/format.ts` (Intl) + `useFormat` (currency from auth).
- **Security**: tokens only in SecureStore; no secrets in JS bundle; cert pinning optional;
  jailbreak/root check optional; no `console` of PII.
- **Performance**: FlatList virtualization, memoized rows, Skia for heavy charts, Hermes,
  `react-compiler` (already on), image caching via `expo-image`.

---

## 6. Backend changes (minor — services/api)
- **CORS/auth for direct mobile calls** — the web routes through Next `/api`; mobile calls the
  Fly backend directly with the Supabase/demo Bearer. Confirm CORS allows the app origin and the
  endpoints accept the token without the Next proxy's header shaping.
- **Push**: `POST /push/register` (device token + platform) → table; send via APNs/FCM in the
  event-driven reanalysis path. ~1 engine + 1 migration + scheduler hook.
- No analysis/engine changes.

---

## 7. CI/CD + releases
- **EAS Build** profiles: `development` (dev client), `preview` (internal distribution),
  `production` (store). `eas.json` committed.
- **GitHub Actions**: typecheck + lint `@dawo/*` and `apps/mobile` on PR; EAS build on tag.
- **OTA (EAS Update)** for JS-only fixes between store releases (respect store policy).
- **Versioning**: semver + EAS auto build numbers; release notes from changelog.

## 8. Testing
- **Unit** (Vitest, shared): `@dawo/core` logic — format, signals, state-machines, client URL/
  auth building, stream parser. These are the highest-value tests (pure logic).
- **Component** (`@testing-library/react-native`): primitives + key screens.
- **E2E** (Maestro or Detox): login, navigate tabs, open symbol, send a chat message, import CSV.
- **Chart parity**: manual side-by-side vs web per chart (data + light/dark).
- **Device matrix**: 1–2 iPhones (incl. small), 2 Androids (incl. low-end), tablet sanity.

## 9. Store submission & compliance
- **Apple 4.2 (min functionality)**: ship native value — push, biometric, offline, deep links —
  not a web wrapper. (This is why P8 bundles them.)
- **Financial-app review**: declare research-only, no trade execution; surface the "not advice"
  disclaimer; privacy nutrition labels + data-use; account deletion path (Apple requirement).
- **Permissions**: notifications, FaceID usage strings; minimal scopes.
- **Assets**: icon set, screenshots (both themes), preview text, support URL, privacy policy.

## 10. Risks & mitigations
| Risk | Mitigation |
|---|---|
| P1 extraction regresses web | Codemod + `tsc`/`build`/visual gate; do behind a branch; ship web only after parity confirmed |
| HeroPriceChart complexity (~8–10% of effort) | Skia overlay spike in P3; schedule solo in P6; accept a simplified v1 (fewer overlays) if needed |
| `expo/fetch` streaming quirks on device | Validate on physical device in P3, before P7 depends on it |
| Apple 4.2 rejection | Native features in P8 before first submit |
| Node 25 / SDK 56 bleeding-edge | Pin toolchain; use `expo install` for native module versions |
| Scope creep into deprecated screens | Plan freezes scope to the live surface |

## 11. Timeline & staffing
- **Solo**: P1 1.5 · P2 1 · P3 1.5 · P4 2.5 · P5 1.5 · P6 3.5 · P7 1.5 · P8 2 ≈ **~15 wks (3.5–4 mo)**.
- **2 devs** (A: nav/screens/auth/chat; B: charts fleet/Skia): **~9–11 wks**. Charts are the
  parallelizable long pole.
- Milestones: M1 = P2 (authed shell on device) · M2 = P4 (Portfolio live) · M3 = P6 (symbol +
  charts) · M4 = P8 (TestFlight/Play submitted).

## 12. Definition of done (v1)
Live-surface parity on iOS + Android: auth/onboarding, Portfolio (holdings/diagnostics/risk/
import), Opportunities (ideas/saved/macro/search), Symbol deep-dive with the full live chart
fleet, streaming Ask-Dawo chat with artifacts, settings/theme. Push + biometric + offline +
deep links. `@dawo/core` shared with web (no logic fork), web unchanged. Submitted to TestFlight
+ Play internal, review passed.
