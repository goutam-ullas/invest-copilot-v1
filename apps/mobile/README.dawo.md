# Dawo Mobile (Expo) — setup & status

React Native app (Expo SDK 56, expo-router) that reuses the web app's logic via
the shared `@dawo/core` + `@dawo/tokens` workspace packages. Part of the monorepo
(`apps/web`, `apps/mobile`, `packages/*`). `apps/web` stays standalone (Vercel).

## Status — Phase 0 (skeleton) done
- Monorepo workspaces wired (`packages/*` + `apps/mobile`; `apps/web` intentionally
  excluded so Vercel is unaffected).
- `@dawo/tokens` — design-system v2 light/dark tokens as a shared JS theme.
- `@dawo/core` — `PlatformAdapter` seam (the single boundary that replaces web
  globals: storage, base URL, telemetry, file save, auth-expired).
- Expo app scaffolded; identity set (name **Dawo**, scheme `dawo://`, bundle
  `ai.dawo.app`); monorepo Metro config; mobile `PlatformAdapter` + tokens
  `ThemeProvider` authored.

## First-time local setup (needs Xcode / Android Studio)
```bash
# from the monorepo root
npm install                       # links workspace packages

cd apps/mobile
# SDK-correct native module versions (don't hand-pin these):
npx expo install @react-native-async-storage/async-storage expo-secure-store \
  expo-file-system expo-linking @supabase/supabase-js

# run it
npx expo start                    # dev server (Expo Go for quick UI; dev build for native modules)
npx expo run:ios                  # build + iOS simulator  (needs Xcode)
npx expo run:android              # build + Android emulator (needs Android Studio)
```

### ⚠️ Toolchain gotchas (this machine: Xcode 26.5 / Ruby 4.0 / Node 25)
- **Empty `LANG` breaks `pod install`** (`Unicode Normalization not appropriate for
  ASCII-8BIT`). Always build with a UTF-8 locale (add to `~/.zshrc`):
  ```bash
  export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
  npx expo run:ios
  ```
- **No iOS simulator runtime** (`No iOS devices available`) →
  `xcodebuild -downloadPlatform iOS` (one-time ~7GB), or Xcode → Settings → Components.
- **Expo SDK 56 precompiled `ExpoModulesJSI` xcframework fails to build on Xcode 26.5.**
  The default (prebuilt) path AND `RCT_USE_PREBUILT_RNCORE=0` alone both fail, because
  precompiled Expo modules stay ON and mismatch a from-source RN core. Fix: build
  **fully from source** — disable precompiled modules *and* prebuilt RN core together:
  ```bash
  rm -rf ios
  EXPO_USE_PRECOMPILED_MODULES=0 RCT_USE_PREBUILT_RNCORE=0 \
    LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 npx expo run:ios
  ```
  If local still fails, use **EAS cloud build** (known-good Xcode image, `eas.json`
  `development` profile is simulator-enabled): `eas login && eas build --profile development --platform ios`.
- **`ExpoModulesJSI` CodeSign failure** (`resource fork, Finder information, or similar
  detritus not allowed` / `Command CodeSign failed`). macOS xattrs on the from-source
  build products break code signing. Fixed durably by **patch-package**:
  `patches/expo-modules-jsi+56.0.7.patch` adds `CODE_SIGNING_ALLOWED=NO` to the
  xcframework build script; the root `postinstall: patch-package` re-applies it after
  every `npm install`. Build with `COPYFILE_DISABLE=1` to stop new xattrs being written.
- **Metro hangs forever on `reactCompiler: true` (Node 25).** The React Compiler babel
  plugin stalls Metro's transformer — `/status` answers but bundle requests never return.
  `app.json` `experiments.reactCompiler` is set to **`false`**. (Re-enable only on a Node
  LTS where the plugin is stable.)
- **`typedRoutes: true` crashes in the monorepo** (`Cannot find module
  'expo-router/_ctx-shared'`). Set `experiments.typedRoutes: false`; run with
  `EXPO_NO_TYPED_ROUTES=1`.
- **Slow cold bundle (~200s).** Don't `watchFolders = [monorepoRoot]` — Metro then crawls
  the 635MB Python `.venv` + 851MB `apps/web/node_modules` + `.next`. Scope to
  `packages/` + root `node_modules` (see `metro.config.js`); cold bundle drops to ~3s.

### Run it (working invocation on this machine)
```bash
# Metro (keep running):
EXPO_NO_TYPED_ROUTES=1 COPYFILE_DISABLE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 \
  npx expo start --port 8081
# Native build (one-time / after native dep changes), fully from source:
EXPO_USE_PRECOMPILED_MODULES=0 RCT_USE_PREBUILT_RNCORE=0 COPYFILE_DISABLE=1 \
  EXPO_NO_TYPED_ROUTES=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 npx expo run:ios
```
**Status:** app builds, installs, and renders the themed Dawo shell (Portfolio ·
Opportunities · Ask Dawo) on the iPhone 17 simulator. Live data shows "Not signed in
yet" until P2 Supabase auth is wired (needs Supabase URL + anon key).

## EAS (cloud builds + store submission) — when ready for P8
```bash
npm i -g eas-cli && eas login
eas build:configure
eas build --profile development --platform ios     # dev client
eas build --profile production --platform all      # store builds
eas submit                                          # TestFlight / Play
```

## Next phases (see plan)
- **P1**: move `apps/web/src/lib/{client,types,format,...}` into `packages/core`,
  routed through `getAdapter()`; refactor web to consume `@dawo/core` (keep web green).
- **P2**: expo-router tabs (Portfolio · Opportunities · Chat) + `symbol/[ticker]`
  stack; Supabase auth with SecureStore adapter; deep links.
- **P3**: RN primitives kit from `@dawo/tokens` + first victory-native chart.
- **P4–P8**: Portfolio → Opportunities → Symbol+charts → Chat → push/store.

## Architecture note
Native modules (AsyncStorage, SecureStore, victory-native, skia) require a **dev
build** (`expo run:*` or EAS dev build), not plain Expo Go. The mobile adapter in
`src/platform/adapter.ts` imports them; they resolve after `npm install` + `expo install`.
