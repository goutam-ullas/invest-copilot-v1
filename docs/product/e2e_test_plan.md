# Human E2E Test Plan — Sprint 1 Launch Readiness
_Written: 2026-03-15. Run before each launch gate check and after any deploy._
_Tester: Founder (or designated beta tester). Estimated time: 45–60 minutes._
_App URL: https://web-inky-tau-12.vercel.app_
_API: https://api-morning-silence-6501.fly.dev_

---

## Pre-Test Setup

- [ ] Open app in **Chrome incognito** (clears all cached state)
- [ ] Open app in **mobile Safari** (separate device or Chrome DevTools → iPhone 14 Pro, 390×844)
- [ ] Have a test CSV file ready (download sample below)
- [ ] Have a secondary email address ready (to test with a fresh account)

**Sample test CSV** (save as `test_portfolio.csv`):
```
symbol,quantity,avg_cost
AAPL,50,145.00
NVDA,20,480.00
MSFT,30,320.00
GOOGL,15,135.00
AMZN,25,175.00
```

---

## Block 1: Unauthenticated Flows (No Login Required)
_Goal: Verify public acquisition surfaces work correctly._

### T1.1 — Landing Page
- [ ] Navigate to `/` (root)
- [ ] Page loads without redirect to login
- [ ] Tagline visible: "Institutional-grade equity research."
- [ ] "Live demo" / Demo link visible in nav
- [ ] Pricing link visible in nav
- [ ] **Mobile**: nav is readable, no overflow

### T1.2 — Demo Page (AAPL without login)
- [ ] Navigate to `/demo`
- [ ] Page loads **without** login prompt or redirect
- [ ] AAPL conviction score bar is visible (0–100)
- [ ] Analyst view badge shows (BUY / HOLD / SELL)
- [ ] Thesis summary paragraph is present (not empty)
- [ ] At least 3 key signals / checklist items visible
- [ ] Forensic health section shows Beneish M-score AND Piotroski F-score values
- [ ] Skeleton loading state appears briefly on first load (not blank white flash)
- [ ] CTA "Analyse my portfolio →" or similar links to `/onboarding`
- [ ] **Mobile**: all sections stack vertically, readable

### T1.3 — Pricing Page
- [ ] Navigate to `/pricing`
- [ ] Three plan cards visible: Starter / Investor / Pro
- [ ] Money-back guarantee badge visible above plan cards
- [ ] Competitor comparison table visible (vs Seeking Alpha / Koyfin / Bloomberg)
- [ ] FAQ section present including "Will this actually help me beat the market?"
- [ ] "Start free trial" / CTA buttons on each plan
- [ ] **Mobile**: plan cards stack vertically, comparison table scrolls horizontally

### T1.4 — Terms of Service + Privacy
- [ ] Navigate to `/terms` — page loads, no blank screen
- [ ] Navigate to `/privacy` — page loads, no blank screen

---

## Block 2: Authentication
_Goal: Verify signup, login, and password reset all work._

### T2.1 — Sign Up (Email)
- [ ] Navigate to `/login`
- [ ] Two-panel layout visible (left: form, right: value prop)
- [ ] Enter secondary email + password → click "Create account"
- [ ] Success state or email verification prompt appears
- [ ] (If email verification required) Check inbox, click link → lands on `/onboarding` or app

### T2.2 — Password Reset
- [ ] On `/login`, click "Forgot password?" link
- [ ] Mode switches to reset form (shows email field only, no password field)
- [ ] Enter email → click "Send reset email"
- [ ] Success message: "Password reset email sent — check your inbox."
- [ ] Check inbox: reset email arrives within 2 minutes
- [ ] Click link in email → lands on password reset page
- [ ] Enter new password → confirms successfully

### T2.3 — Sign In
- [ ] On `/login`, sign in with the account created in T2.1
- [ ] Redirects to app (Today tab)
- [ ] User email/avatar visible in top bar

### T2.4 — Google OAuth (if implemented)
- [ ] Click "Continue with Google" on login page
- [ ] Google consent screen appears
- [ ] After authorise → lands on app
- [ ] _Skip if not yet live_

---

## Block 3: Onboarding Flow
_Goal: Verify new user reaches "aha moment" within 3 steps._

### T3.1 — Step 1: Investment Profile
- [ ] Onboarding opens at Step 1 of 3
- [ ] Risk tolerance selector works (Conservative / Moderate / Aggressive)
- [ ] Investment horizon selector works
- [ ] Objectives field (optional text) accepts input
- [ ] "Next →" button advances to Step 2

### T3.2 — Step 2: Connect Portfolio (CSV path)
- [ ] Three options visible: Broker connect / Upload CSV / Skip for now
- [ ] Click "Upload CSV"
- [ ] File picker or upload area appears
- [ ] Upload `test_portfolio.csv` (5 stocks)
- [ ] Upload succeeds (no error message)
- [ ] Advances to Step 3 (or goes directly to app)

### T3.3 — Step 3: Ready
- [ ] "You're all set" / ready message shown
- [ ] "Go to my portfolio" button works → lands on Portfolio or Today tab
- [ ] Portfolio shows the 5 uploaded stocks (may take up to 60 seconds to enrich)

---

## Block 4: Today Tab
_Goal: Verify the daily brief is useful and all sections load._

### T4.1 — Portfolio Pulse Banner
- [ ] Portfolio pulse banner visible at top (shows alignment %, forensic flags, uncovered count, portfolio value)
- [ ] Values are numbers, not "—" or "undefined" (may take a few seconds)
- [ ] Click on banner or "View portfolio →" → switches to Portfolio tab

### T4.2 — Earnings This Week
- [ ] Earnings card shows upcoming earnings dates
- [ ] If no earnings this week: card shows "No earnings this week" (not blank)
- [ ] Clicking an earnings item opens stock panel or navigates correctly

### T4.3 — Thesis Updates
- [ ] Thesis updates card shows if any analyst updates exist
- [ ] If none: card shows "No recent updates" (not blank)

### T4.4 — New Ideas
- [ ] New ideas card shows top analyst picks with conviction % and action badge
- [ ] Clicking an idea opens the stock panel for that symbol

### T4.5 — Recent Events Feed
- [ ] Events feed visible (8-K filings, price moves, SEC events)
- [ ] Events are dated and show symbol + event type

---

## Block 5: Portfolio Tab
_Goal: Verify holdings enrichment, trade plan, and performance data._

### T5.1 — Holdings Table
- [ ] Portfolio tab shows enriched holdings for the 5 uploaded symbols
- [ ] Each row shows: symbol, conviction score or badge, analyst view, alignment %, position size
- [ ] No "undefined" or "[object Object]" visible anywhere
- [ ] Account filter pills (if multiple accounts) work
- [ ] Clicking a symbol row opens the stock panel

### T5.2 — Portfolio Header Strip
- [ ] Outcome metrics strip shows: portfolio value, daily P&L, MTD, YTD (or "—" if not connected)
- [ ] Alignment badge (⚡ N%) visible

### T5.3 — Trade Plan
- [ ] Trade plan section shows recommended actions (BUY / TRIM / HOLD)
- [ ] If Starter tier: shows upgrade prompt instead of full plan (acceptable)
- [ ] "View all N ▼" expander works if more than 5 actions

### T5.4 — Performance / Factor Exposure
- [ ] Performance chart renders (recharts line chart, portfolio vs benchmark)
- [ ] No blank white box in place of chart
- [ ] Factor exposure section (tilt bars) renders

### T5.5 — CSV Upload from Portfolio Tab
- [ ] "Upload CSV" button visible in Portfolio tab
- [ ] Clicking opens CsvUploadModal
- [ ] Modal has two tabs: "Upload file" and "Paste CSV"
- [ ] **File tab**: drag-and-drop zone visible; browse button works
- [ ] **Paste tab**: textarea accepts pasted CSV text
- [ ] Preview table shows ✓ or error per row before submitting
- [ ] Submit → positions appear in holdings within 60 seconds
- [ ] Error rows show helpful message (e.g., "symbol not recognised")

---

## Block 6: Ideas Tab
_Goal: Verify analyst picks and rankings load correctly._

### T6.1 — Analyst Picks
- [ ] Ideas tab shows analyst pick cards (2-column grid or list)
- [ ] Each card shows: symbol, conviction %, BUY/HOLD/SELL badge, thesis snippet
- [ ] Cards are clickable → open stock panel
- [ ] "Load more" or pagination works if present

### T6.2 — My Rankings (Personalised Screener)
- [ ] Personalised rankings section visible (top 15 stocks ranked for user)
- [ ] Rankings show conviction alignment score
- [ ] If Starter tier: top 20 only; upgrade prompt for full list

### T6.3 — Watchlist
- [ ] Watchlist section visible (collapsible or standalone)
- [ ] Empty watchlist: shows "Add stocks to your watchlist" prompt
- [ ] Add a symbol (e.g., "META") to watchlist
- [ ] META appears in watchlist
- [ ] Remove META from watchlist → disappears

---

## Block 7: Stock Panel (Deep Dive)
_Goal: Verify all 5 sub-tabs of the stock panel work for a held symbol._

Open stock panel for **NVDA** (from portfolio or by searching).

### T7.1 — Research Tab
- [ ] Conviction score bar (0–100) renders
- [ ] Analyst view badge (BUY / HOLD / SELL) visible
- [ ] Thesis summary paragraph present
- [ ] Key signals checklist visible (≥ 3 signals)
- [ ] Each signal has: label, icon/colour, brief explanation

### T7.2 — Case Tab (Bull / Bear)
- [ ] Bull case text present
- [ ] Bear case text present
- [ ] Not blank / not "N/A"

### T7.3 — Health Tab (Forensic)
- [ ] Beneish M-score shown with interpretation (PASS / FLAG)
- [ ] Piotroski F-score shown (0–9 scale)
- [ ] Accruals ratio shown
- [ ] No Python tracebacks or raw JSON visible

### T7.4 — Events Tab
- [ ] Earnings date shown (next or most recent)
- [ ] Recent 8-K / SEC filings listed (if available)
- [ ] "No events yet" if none (not blank)

### T7.5 — Intel Tab
- [ ] Insider activity section (net buy/sell 90d)
- [ ] Consensus estimates (EPS, revenue) if available
- [ ] If no data: "Not available" (not blank)

### T7.6 — Quick Lookup
- [ ] Top bar quick lookup / search field works
- [ ] Type "AAPL" → AAPL appears in dropdown or opens panel
- [ ] Type "apple" (lowercase) → case-insensitive match works

---

## Block 8: Performance Tab
_Goal: Verify conviction accuracy and attribution displays._

### T8.1 — Track Record Chips
- [ ] 4 stat chips visible: BUY accuracy, SELL accuracy, Forensic catches, Alpha vs S&P
- [ ] Values are numbers or "N/A" — not blank or "undefined"

### T8.2 — Conviction Accuracy Chart
- [ ] Bar chart by conviction bucket (60–70%, 70–80%, etc.) renders
- [ ] If no data yet: "Accuracy data available once calls mature (90 days)" or similar

### T8.3 — Attribution
- [ ] Brinson decomposition: Allocation %, Selection %, Interaction %, Total active return %
- [ ] Period toggle (1y / 6m / 3m / YTD) switches the data

---

## Block 9: Settings + Advisor Rail
_Goal: Verify settings drawer and chat work._

### T9.1 — Settings Drawer
- [ ] Gear icon ⚙ in top bar opens settings drawer (slides in from right)
- [ ] IPS form visible: risk profile, investment horizon, goals, sectors to avoid
- [ ] Screener weight sliders visible
- [ ] Region selector works
- [ ] Broker connections section (Plaid / Schwab) shown
- [ ] Save / apply changes — no JS error on save

### T9.2 — Advisor Rail (Chat)
- [ ] [💬 Analyst] button in top bar toggles the advisor rail
- [ ] Default state: closed (full-width content)
- [ ] Click → rail opens, previous state persists on page reload
- [ ] Chat input visible and accepts text
- [ ] Send a message: "What's the outlook for NVDA?"
- [ ] Response appears (may take 5–15s)
- [ ] Response is contextually relevant (mentions NVDA)
- [ ] Chat history shows previous messages
- [ ] Close rail → content area returns to full width

---

## Block 10: Error States + Edge Cases

### T10.1 — Malformed CSV Upload
- [ ] Upload a CSV with bad column headers (e.g., `ticker,amount,price_paid`)
- [ ] Error message shown: specifies which columns are missing or unrecognised
- [ ] Does NOT crash the page or show raw Python traceback

### T10.2 — Unknown Symbol CSV
- [ ] Upload a CSV containing a fake symbol: `ZZZZZ,10,50.00`
- [ ] Response shows: ZZZZZ imported with a warning (or skipped with explanation)
- [ ] Valid rows still import successfully

### T10.3 — Session Expiry
- [ ] Sign in, then manually delete the session cookie (DevTools → Application → Cookies → clear supabase tokens)
- [ ] Refresh page → redirected to `/login` (not a blank screen or JS error)

### T10.4 — 404 / Invalid Route
- [ ] Navigate to `/nonexistent-page`
- [ ] Shows a 404 page or redirects to `/` (not a white blank screen)

---

## Block 11: Mobile Smoke Test
_Run the following on mobile (390px width):_

- [ ] T1.2 — Demo page loads and is readable
- [ ] T1.3 — Pricing page: plan cards stack, comparison table scrolls
- [ ] T2.3 — Login form usable on mobile keyboard
- [ ] T5.5 — CSV upload modal usable on mobile
- [ ] T7.1 — Stock panel opens and research tab is readable
- [ ] T9.2 — Advisor rail: when open, content is still accessible (or rail is full-screen)

---

## Pass / Fail Criteria

| Severity | Definition | Action |
|---|---|---|
| **P0 blocker** | Feature broken, data loss, user can't complete core flow | Fix before any users invited |
| **P1 significant** | Feature degraded but workaround exists | Fix within 48h |
| **P2 cosmetic** | Visual glitch, minor copy issue | Log; fix in next sprint |

**Gate**: No P0 bugs for 7 consecutive days → Sprint 1 Definition of Done.

---

## How to File a Bug

For each failure, record:
1. **Test ID** (e.g., T5.5)
2. **Device / browser** (e.g., Chrome 122 / macOS, Safari iOS 17)
3. **Steps to reproduce** (exactly what you clicked)
4. **Expected** vs **Actual**
5. **Screenshot** if visual

Log in: `tasks/bugs/YYYY-MM-DD_<short-description>.md`

---

## Tester Sign-Off

| Block | Status | Notes | Date |
|---|---|---|---|
| Block 1 — Unauthenticated | | | |
| Block 2 — Auth | | | |
| Block 3 — Onboarding | | | |
| Block 4 — Today Tab | | | |
| Block 5 — Portfolio Tab | | | |
| Block 6 — Ideas Tab | | | |
| Block 7 — Stock Panel | | | |
| Block 8 — Performance Tab | | | |
| Block 9 — Settings + Chat | | | |
| Block 10 — Error States | | | |
| Block 11 — Mobile | | | |
| **Overall** | PASS / FAIL | | |
