/**
 * The trust facts, written once (2026-09-10). The landing page, the privacy
 * policy, the pre-connect screen and onboarding all draw from here, so the
 * broker connector and the data flow can never disagree between surfaces
 * again (the privacy page said Plaid or Schwab while the site said SnapTrade).
 */
export const BROKER_CONNECTOR = "SnapTrade";

export const BROKER_CONNECT_SENTENCE =
  "Brokerage accounts connect through SnapTrade, read-only. Dawo receives positions, balances and transactions. It never receives your broker password, and it can never place a trade or move money.";

export const TRUST_FACTS = {
  sees: [
    "Positions, balances and transactions from the accounts you choose, through SnapTrade, read-only.",
    "Anything you upload yourself: a CSV, a screenshot, tax lots, grants you enter.",
  ],
  never: [
    "Place a trade, move money, or change anything at your broker.",
    "See or store your broker password. The connection is an encrypted token you can revoke.",
    "Use your portfolio to train AI models, sell data, or show ads. We require the same of every model provider.",
  ],
  where: [
    "Stored in a Postgres database (Neon, US) and served from Fly.io, scoped to your account.",
    "To produce a read or answer a question, the relevant symbols, holdings context and your own notes are sent to Anthropic's Claude, with OpenAI as a fallback. Neither retains it for training.",
    "Product analytics through PostHog and error reports through Sentry, without portfolio contents.",
  ],
  leave: [
    "Disconnect a broker in Settings and its tokens are deleted at once.",
    "Delete your account in Settings; residual data is purged within 30 days.",
    "Export any read as a Markdown or PDF memo with its sources; your holdings export as CSV.",
  ],
} as const;

/** What the pre-connect screen shows: the three things Dawo can never do,
 *  one line on where data goes, one on how to leave. The long form above is
 *  for the privacy page; a screen that reads like a policy is skipped. */
export const TRUST_GATE = {
  never: [
    "Place a trade, move money, or change anything at your broker.",
    "See or store your broker password. The connection is an encrypted token you can revoke.",
    "Use your portfolio to train AI models, sell data, or show ads.",
  ],
  where: "Stored in your own account, scoped to you. Symbols and holdings context go to Anthropic's Claude (OpenAI as fallback) only to produce your read, never for training.",
  leave: "Disconnect a broker or delete your account in Settings; export any read as a memo.",
} as const;
