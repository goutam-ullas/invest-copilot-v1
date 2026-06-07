# Dawo iOS → TestFlight runbook

Expo SDK 56, managed workflow (no `ios/` dir — EAS builds in the cloud). Bundle id **`ai.dawo.app`**, app **Dawo**, version **1.0.0**.

## Credential boundary

**Yours (Apple identity + money — I can't do these):**
- **Apple Developer Program** membership ($99/yr) — must be active.
- **App Store Connect**: create the app record with bundle id **`ai.dawo.app`** (must match `app.json` exactly), iOS platform, accept license/tax/banking agreements. Note the numeric **Apple ID (ASC App ID)** under App Information → put it in `eas.json` → `submit.production.ios.ascAppId`.
- **Expo account** (free) — `eas login` with your credentials.
- **Signing**: simplest is letting EAS auto-manage certs + provisioning (it logs into your Apple account during the build). Or supply your own `.p12` + provisioning profile.
- **Submit auth**: an App Store Connect **API key** (recommended) or your Apple ID + an app-specific password.
- **TestFlight testers**: add emails/groups in App Store Connect.

**Prepped in-repo (done):** `eas.json` production profile (`distribution: store`, Release) + `submit.production` (ascAppId placeholder), this runbook. `app.json` already has the bundle id/version/icons.

## Steps

```bash
cd apps/mobile

# 0. Pre-flight (no creds)
cat app.json | jq '.expo | {name,slug,version,bundleIdentifier:.ios.bundleIdentifier}'  # Dawo / dawo / 1.0.0 / ai.dawo.app
npx expo-doctor && npx tsc --noEmit

# 1. Env — EXPO_PUBLIC_* are INLINED into the bundle at build time, so set them BEFORE eas build.
cp .env.example .env   # fill EXPO_PUBLIC_SUPABASE_URL, EXPO_PUBLIC_SUPABASE_ANON_KEY (public anon, safe to ship),
                       # EXPO_PUBLIC_BACKEND_URL=https://api-morning-silence-6501.fly.dev
# For cloud builds, also push them so the EAS builder sees them:
npx eas-cli env:create --environment production --name EXPO_PUBLIC_SUPABASE_URL  --value "..."
npx eas-cli env:create --environment production --name EXPO_PUBLIC_SUPABASE_ANON_KEY --value "..."
npx eas-cli env:create --environment production --name EXPO_PUBLIC_BACKEND_URL --value "https://api-morning-silence-6501.fly.dev"

# 2. Expo auth + Apple linkage (one-time)
npm i -g eas-cli
eas login
eas build:configure          # choose iOS; let EAS manage Apple credentials (prompts for your Apple ID)

# 3. Build on EAS cloud
eas build --platform ios --profile production --wait

# 4. Submit to TestFlight (needs your ASC API key OR Apple ID + app-specific password)
#    Put your ASC App ID in eas.json submit.production.ios.ascAppId first.
eas submit --platform ios --profile production --latest

# 5. App Store Connect → TestFlight: build appears after ~5–15 min processing.
#    Add internal testers (test immediately) or external (needs Beta App Review, ~24–48h).
#    Export compliance: Dawo uses only standard HTTPS → "No" to proprietary encryption (exempt).
```

**Incremental releases:** build numbers come from EAS remote (`appVersionSource: "remote"`), so don't hand-edit them — just `eas build … && eas submit … --latest`. Bump the marketing version (1.0.0 → 1.0.1) in `app.json` for real releases.

## Before App Store (not just TestFlight)
- A discoverable **Settings → account / sign-out / delete-account** surface (App Review expects it; the inline Portfolio sign-out may not suffice). This is the next mobile build (parity gap #2).
- Privacy nutrition label + a privacy policy URL.

## Gotchas
- `autoIncrement` can conflict with `appVersionSource: "remote"` ("autoIncrement not supported…") — if EAS errors, drop `autoIncrement` (remote already owns build numbers; the profile here omits it).
- Bundle id `ai.dawo.app` and the App Store Connect record must match **before** first submit and are effectively immutable after.
- Missing `.env` / EAS env at build time → the `.ipa` ships pointing at no backend and fails on launch.
