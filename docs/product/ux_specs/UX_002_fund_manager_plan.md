# UX_002 — Fund Manager Plan: Design Now, Build Later
_Author: Business role. Date: 2026-03-15._
_Status: Design partner outreach now. Backend build begins when ≥25 waitlisted._

---

## Full Feature List — Fund Manager ($299/mo, 5 seats)

### Research (same as Pro, 5x)
- All Pro features, available to all 5 seats
- Shared coverage universe: team members see same stocks, same conviction scores
- Synchronized analyst rankings across the team (no per-user divergence)
- Debate agent + forward model for all active coverage

### Client-Facing (new)
- **White-label PDF reports**: One-click generation of portfolio health report per client account
  - Includes: conviction-score summary, thesis for top holdings, risk flags, rebalancing actions
  - Firm logo + color branding
  - Quarterly and ad-hoc generation
- **Multi-portfolio management**: Manage up to 50 distinct client portfolios per account
- **Client portfolio tagging**: Tag portfolios by client name, risk profile, mandate

### Operations (new)
- **Team admin dashboard**: Manage 5 team seats, assign portfolios, set coverage scope
- **Audit trail**: All analyst notes, thesis updates, and trade recommendations logged per user
- **API access**: Full API for custom integrations (Bloomberg replacement workflows)

### Compliance support (future, Q4 2026)
- Export-ready trade rationale for compliance documentation
- Audit-ready research trail per position

---

## Differentiation from Pro

| Dimension | Pro ($79/mo) | Fund Manager ($299/mo) |
|---|---|---|
| Primary user | Individual investor | Boutique RIA / emerging fund manager |
| Seats | 1 | 5 |
| Portfolio scope | Personal portfolio | Up to 50 client portfolios |
| Client deliverables | None | White-label PDF reports |
| Team workflow | Solo | Shared coverage + synchronized rankings |
| API | ✓ | ✓ (higher rate limits) |
| Compliance | None | Audit trail (Q4 2026) |
| Support | Email | Dedicated Slack channel |

**Core insight**: Fund Manager is not "deeper research" than Pro — it's the same research quality delivered for a *team* managing *client* portfolios. The value is team workflow + client-ready deliverables, not more signals.

---

## Acquisition Plan — First 5 Design Partners

### Target Profiles
1. **Ex-buyside going independent** — analyst at hedge fund / asset manager starting own RIA
   - Pain: Bloomberg subscription ($25k/yr) is unaffordable pre-AUM
   - Hook: "Same research quality, 1/30th the cost while you're building your book"
2. **Boutique RIAs ($10M-$100M AUM)** — 1-3 person shop, currently using Excel + CapIQ
   - Pain: CapIQ is $15k+/yr, hard to justify on small AUM
   - Hook: "Replace CapIQ for $3,588/yr. Keep the same institutional-grade analysis."
3. **Family offices** — single-family office with internal CIO + 1 analyst
   - Pain: Bloomberg per-seat cost is prohibitive, FactSet requires annual contracts
   - Hook: "Your analyst gets Bloomberg-quality data for $60/seat/month"

### Outreach Channels
1. LinkedIn — search "RIA founder" + "left [Goldman/JPM/Citadel]" last 12 months
2. Tiger 21 + Junto communities — fund manager peer groups
3. NAPFA (National Association of Personal Financial Advisors) — RIA directory
4. Fintech Twitter / X — founder community, ex-buyside going independent
5. Product Hunt "upcoming" page — mention Fund Manager tier in comments

### Design Partner Offer
- **6 months free access** to Fund Manager tier
- **Weekly 30-min feedback calls** with the founder
- **Direct product input**: their workflow shapes the Q3 build
- **Founding pricing locked** at $199/mo (vs $299/mo at GA) for life
- **Featured customer** case study (with permission)

### Outreach Sequence
1. LinkedIn DM: "Building something specifically for [ex-buyside going independent]. Would love 15 min."
2. Follow-up: share the pricing page Fund Manager section
3. If interested: Typeform with 3 questions (team size, AUM, biggest research workflow pain)
4. Qualifying call (30 min): confirm design partner fit
5. Onboard as design partner: grant Fund Manager access, schedule weekly call series

### Build Gate
Begin Fund Manager backend development when:
- ≥25 qualified waitlist signups (email captured)
- ≥5 design partner calls completed
- ≥3 users actively testing (even if manually provisioned)

---

## Waitlist Email Capture

Simple approach (no new backend needed):
- Pricing page "Join waitlist" CTA → mailto:contact@example.com with subject pre-filled
  - OR: simple Typeform embed (3 questions: name, firm, AUM)
- Manually track in Notion until ≥25 reach threshold
- No new migrations or routes needed until build begins

---

## Q3 2026 Build Sequence (when triggered)

1. `user_subscriptions` → add `seat_count` column (already table exists)
2. New table: `client_portfolios (id, manager_user_id, client_name, portfolio_json)`
3. PDF report engine: `app/engines/pdf_report.py` — uses existing conviction + thesis data
4. White-label branding config: per-account logo + colors stored in `app_users` table
5. Team seat management: `team_seats` table + invite flow
6. Billing: upgrade `create_checkout_session` to handle `fund_manager` tier
