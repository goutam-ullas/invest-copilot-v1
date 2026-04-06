"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { usePlaidLink } from "react-plaid-link";
import {
  brokerConnections as fetchBrokerConnections,
  plaidCreateLinkToken,
  plaidExchangeToken,
  schwabGetAuthUrl,
  syncBrokerConnection,
  deleteBrokerConnection,
  getUserPlan,
  createCheckoutSession,
  getBillingPortalUrl,
  activateTrial,
  getMe,
  updatePreferences,
  getTaxConfig,
  updateTaxConfig,
} from "@/lib/client";
import type { BrokerConnection } from "@/lib/types";
import { useFormat } from "@/lib/useFormat";

type PlanInfo = {
  tier: string;
  status: string;
  trialing: boolean;
  days_remaining: number | null;
  trial_ends_at: string | null;
};

function SettingsPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { fmtDT } = useFormat();
  const [email, setEmail] = useState<string | null>(null);
  const [connections, setConnections] = useState<BrokerConnection[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [billingMsg, setBillingMsg] = useState<string | null>(null);
  const [plaidToken, setPlaidToken] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlanInfo | null>(null);
  const [billingBusy, setBillingBusy] = useState(false);
  const [country, setCountry] = useState("US");
  const [currency, setCurrency] = useState("USD");
  const [prefsBusy, setPrefsBusy] = useState(false);
  const [prefsMsg, setPrefsMsg] = useState<string | null>(null);
  const [taxJurisdiction, setTaxJurisdiction] = useState("US");
  const [taxFiling, setTaxFiling] = useState("single");
  const [taxFedBracket, setTaxFedBracket] = useState("0.24");
  const [taxStateRate, setTaxStateRate] = useState("0");
  const [taxLtcgRate, setTaxLtcgRate] = useState("0.15");
  const [taxNiit, setTaxNiit] = useState(false);
  const [taxUkBasicRate, setTaxUkBasicRate] = useState("0.10");
  const [taxUkHigherRate, setTaxUkHigherRate] = useState("0.20");
  const [taxUkExempt, setTaxUkExempt] = useState("3000");
  const [taxBusy, setTaxBusy] = useState(false);
  const [taxMsg, setTaxMsg] = useState<string | null>(null);

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      if (!data.session) { router.replace("/login"); return; }
      setEmail(data.session.user.email ?? null);
    }).catch(() => router.replace("/login"));
    void loadConnections();
    void loadPlan();
    void loadPrefs();
    void loadTaxConfig();
  }, [router]);

  // Show success message after Stripe checkout redirect
  useEffect(() => {
    if (searchParams.get("upgraded") === "1") {
      setBillingMsg("Welcome to Pro! Your subscription is active.");
      // Clean URL without reload
      window.history.replaceState({}, "", "/settings");
    }
  }, [searchParams]);

  async function loadPlan() {
    try {
      const res = await getUserPlan();
      setPlan(res);
    } catch {
      // billing may not be enabled in dev
    }
  }

  const COUNTRY_CURRENCY: Record<string, string> = {
    US: "USD", GB: "GBP", DE: "EUR", FR: "EUR", NL: "EUR",
    AT: "EUR", BE: "EUR", IE: "EUR", IT: "EUR", ES: "EUR", PT: "EUR",
  };
  const COUNTRIES = [
    { code: "US", label: "United States" }, { code: "GB", label: "United Kingdom" },
    { code: "DE", label: "Germany" }, { code: "FR", label: "France" },
    { code: "NL", label: "Netherlands" }, { code: "AT", label: "Austria" },
    { code: "BE", label: "Belgium" }, { code: "IE", label: "Ireland" },
    { code: "IT", label: "Italy" }, { code: "ES", label: "Spain" },
    { code: "PT", label: "Portugal" },
  ];
  const CURRENCIES = [
    { code: "USD", label: "USD ($)" }, { code: "GBP", label: "GBP (£)" }, { code: "EUR", label: "EUR (€)" },
  ];

  async function loadPrefs() {
    try {
      const me = await getMe();
      if (me.country_code) setCountry(me.country_code);
      if (me.display_currency) setCurrency(me.display_currency);
    } catch { /* prefs may not exist yet */ }
  }

  function handleCountryChange(code: string) {
    setCountry(code);
    if (COUNTRY_CURRENCY[code]) setCurrency(COUNTRY_CURRENCY[code]);
  }

  async function handleSavePrefs() {
    setPrefsBusy(true); setPrefsMsg(null);
    try {
      await updatePreferences({ country_code: country, display_currency: currency });
      setPrefsMsg("Saved! Changes will apply across the app.");
    } catch (e: any) {
      setPrefsMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setPrefsBusy(false); }
  }

  async function loadTaxConfig() {
    try {
      const cfg = await getTaxConfig();
      if (cfg.jurisdiction) setTaxJurisdiction(cfg.jurisdiction);
      if (cfg.filing_status) setTaxFiling(cfg.filing_status);
      if (cfg.federal_bracket != null) setTaxFedBracket(String(cfg.federal_bracket));
      if (cfg.state_rate != null) setTaxStateRate(String(cfg.state_rate));
      if (cfg.ltcg_rate != null) setTaxLtcgRate(String(cfg.ltcg_rate));
      setTaxNiit(!!cfg.niit_applies);
      if (cfg.uk_basic_rate != null) setTaxUkBasicRate(String(cfg.uk_basic_rate));
      if (cfg.uk_higher_rate != null) setTaxUkHigherRate(String(cfg.uk_higher_rate));
      if (cfg.uk_annual_exempt != null) setTaxUkExempt(String(cfg.uk_annual_exempt));
    } catch { /* tax config may not exist yet for free users */ }
  }

  async function handleSaveTaxConfig() {
    setTaxBusy(true); setTaxMsg(null);
    try {
      await updateTaxConfig({
        jurisdiction: taxJurisdiction,
        filing_status: taxFiling,
        federal_bracket: parseFloat(taxFedBracket) || null,
        state_rate: parseFloat(taxStateRate) || 0,
        ltcg_rate: parseFloat(taxLtcgRate) || 0.15,
        niit_applies: taxNiit,
        uk_basic_rate: parseFloat(taxUkBasicRate) || 0.10,
        uk_higher_rate: parseFloat(taxUkHigherRate) || 0.20,
        uk_annual_exempt: parseFloat(taxUkExempt) || 3000,
      });
      setTaxMsg("Tax settings saved.");
    } catch (e: any) {
      setTaxMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setTaxBusy(false); }
  }

  async function handleUpgrade(tier: string, billingPeriod: "monthly" | "annual" = "monthly") {
    setBillingBusy(true);
    try {
      const res = await createCheckoutSession(tier, { billingPeriod });
      if (res.checkout_url) window.location.href = res.checkout_url;
    } catch (e: any) {
      setBillingMsg(`Billing error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  async function handleManageBilling() {
    setBillingBusy(true);
    try {
      const res = await getBillingPortalUrl();
      if (res.portal_url) window.location.href = res.portal_url;
    } catch (e: any) {
      setBillingMsg(`Billing portal error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  async function handleStartTrial(tier: string) {
    setBillingBusy(true);
    try {
      await activateTrial(tier);
      await loadPlan();
      setBillingMsg(`Pro trial activated! 14 days free.`);
    } catch (e: any) {
      setBillingMsg(`Trial error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  function tierLabel(tier: string) {
    if (tier === "starter") return "Starter (Free)";
    if (tier === "pro") return "Pro";
    return tier;
  }

  async function loadConnections() {
    try {
      const res = await fetchBrokerConnections();
      setConnections(res.connections ?? []);
    } catch {
      // broker integration may not be enabled
    }
  }

  async function handleSignOut() {
    await supabase.auth.signOut().catch(() => {});
    router.replace("/login");
  }

  async function handlePlaidConnect() {
    setBusy(true); setMsg(null);
    try {
      const { link_token } = await plaidCreateLinkToken();
      setPlaidToken(link_token);
    } catch (e: any) {
      setMsg(`Failed to start Plaid: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  async function handleSchwabConnect() {
    setBusy(true); setMsg(null);
    try {
      const { auth_url } = await schwabGetAuthUrl();
      window.location.href = auth_url;
    } catch (e: any) {
      setMsg(`Failed to start Schwab: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  const { open: openPlaid, ready: plaidReady } = usePlaidLink({
    token: plaidToken ?? "",
    onSuccess: async (publicToken, metadata) => {
      setBusy(true); setMsg(null);
      try {
        const res = await plaidExchangeToken(publicToken, metadata as Record<string, any>);
        setMsg(`Connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""} via Plaid.`);
        await loadConnections();
      } catch (e: any) {
        setMsg(`Plaid error: ${e?.message || "unknown"}`);
      } finally { setBusy(false); setPlaidToken(null); }
    },
    onExit: () => { setPlaidToken(null); setBusy(false); },
  });

  useEffect(() => {
    if (plaidToken && plaidReady) openPlaid();
  }, [plaidToken, plaidReady, openPlaid]);

  async function handleSync(id: string) {
    setBusy(true); setMsg(null);
    try {
      const res = await syncBrokerConnection(id);
      setMsg(`Synced: ${res.positions_synced} positions, ${res.lots_inserted} new lots.`);
      await loadConnections();
    } catch (e: any) {
      setMsg(`Sync failed: ${e?.message || "unknown"}`);
    } finally { setBusy(false); }
  }

  async function handleDelete(id: string) {
    if (!confirm("Remove this broker connection?")) return;
    setBusy(true); setMsg(null);
    try {
      await deleteBrokerConnection(id);
      setMsg("Connection removed.");
      await loadConnections();
    } catch (e: any) {
      setMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setBusy(false); }
  }

  const isError = (m: string) =>
    m.startsWith("Sync failed") || m.startsWith("Failed") || m.startsWith("Error") || m.startsWith("Plaid error");

  return (
    <div className="settingsPage">
      <div className="settingsHeader">
        <a href="/" className="settingsBack">← Back to app</a>
        <h1 className="settingsTitle">Settings</h1>
      </div>

      {/* Plan & Billing */}
      {plan && (
        <div className="settingsCard">
          <h2 className="settingsSectionTitle">Plan &amp; Billing</h2>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
            <span
              className="small"
              style={{
                padding: "3px 10px",
                borderRadius: 20,
                fontWeight: 700,
                background: plan.tier === "pro"
                  ? "rgba(10,132,255,0.15)" : "rgba(255,255,255,0.07)",
                color: plan.tier === "pro"
                  ? "#4a9eff" : "var(--muted)",
              }}
            >
              {tierLabel(plan.tier)}
            </span>
            {plan.trialing && plan.days_remaining != null && (
              <span className="small" style={{ color: plan.days_remaining <= 3 ? "#e8a94d" : "var(--muted)" }}>
                Trial expires in {plan.days_remaining} day{plan.days_remaining !== 1 ? "s" : ""}
              </span>
            )}
            {(plan.status === "past_due") && (
              <span className="small" style={{ color: "#e05c5c" }}>Payment past due</span>
            )}
            {(plan.status === "cancelled") && (
              <span className="small" style={{ color: "#e05c5c" }}>Subscription cancelled</span>
            )}
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {plan.tier === "starter" && (
              <>
                <button
                  className="btn btnPrimary"
                  onClick={() => void handleStartTrial("pro")}
                  disabled={billingBusy}
                  style={{ fontSize: "0.85rem" }}
                >
                  Start 14-day Pro trial (free)
                </button>
                <button
                  className="btn"
                  onClick={() => void handleUpgrade("pro")}
                  disabled={billingBusy}
                  style={{ fontSize: "0.85rem" }}
                >
                  Upgrade to Pro — $19/mo
                </button>
              </>
            )}
            {plan.tier === "pro" && (
              <button
                className="btn"
                onClick={() => void handleManageBilling()}
                disabled={billingBusy}
                style={{ fontSize: "0.85rem" }}
              >
                Manage billing
              </button>
            )}
            {(plan.status === "past_due" || plan.status === "cancelled") && (
              <button
                className="btn btnPrimary"
                onClick={() => void handleUpgrade("pro")}
                disabled={billingBusy}
                style={{ fontSize: "0.85rem" }}
              >
                Reactivate subscription
              </button>
            )}
          </div>

          {billingMsg && (
            <div className="small" style={{ marginTop: 10, color: billingMsg.includes("error") || billingMsg.includes("Error") ? "#e05c5c" : "#6ac68e" }}>
              {billingMsg}
            </div>
          )}
        </div>
      )}

      {/* Account section */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Account</h2>
        <p className="settingsEmail">{email || "—"}</p>
        <button className="btn" onClick={() => void handleSignOut()}>Sign out</button>
      </div>

      {/* Region & Currency */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Region &amp; Currency</h2>
        <p className="small settingsMuted" style={{ marginBottom: 12 }}>
          Controls how prices, dates, and portfolio totals are displayed.
        </p>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span className="small settingsMuted">Country</span>
            <select
              value={country}
              onChange={(e) => handleCountryChange(e.target.value)}
              className="settingsSelect"
            >
              {COUNTRIES.map((c) => (
                <option key={c.code} value={c.code}>{c.label}</option>
              ))}
            </select>
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <span className="small settingsMuted">Display currency</span>
            <select
              value={currency}
              onChange={(e) => setCurrency(e.target.value)}
              className="settingsSelect"
            >
              {CURRENCIES.map((c) => (
                <option key={c.code} value={c.code}>{c.label}</option>
              ))}
            </select>
          </label>
          <button
            className="btn btnPrimary"
            onClick={() => void handleSavePrefs()}
            disabled={prefsBusy}
            style={{ fontSize: "0.85rem", alignSelf: "flex-end" }}
          >
            {prefsBusy ? "Saving…" : "Save"}
          </button>
        </div>
        {prefsMsg && (
          <div className="small" style={{ marginTop: 8, color: prefsMsg.startsWith("Error") ? "#e05c5c" : "#6ac68e" }}>
            {prefsMsg}
          </div>
        )}
      </div>

      {/* Tax Settings (Pro) */}
      {plan && plan.tier === "pro" && (
        <div className="settingsCard">
          <h2 className="settingsSectionTitle">Tax Settings</h2>
          <p className="small settingsMuted" style={{ marginBottom: 12 }}>
            Configure your tax rates for accurate gain/loss and harvesting estimates.
          </p>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 12 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span className="small settingsMuted">Jurisdiction</span>
              <select value={taxJurisdiction} onChange={(e) => setTaxJurisdiction(e.target.value)} className="settingsSelect">
                <option value="US">United States</option>
                <option value="UK">United Kingdom</option>
              </select>
            </label>
          </div>

          {/* US Tax Fields */}
          {taxJurisdiction === "US" && (
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Filing status</span>
                <select value={taxFiling} onChange={(e) => setTaxFiling(e.target.value)} className="settingsSelect">
                  <option value="single">Single</option>
                  <option value="married_joint">Married filing jointly</option>
                  <option value="married_separate">Married filing separately</option>
                  <option value="head_of_household">Head of household</option>
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Federal bracket</span>
                <select value={taxFedBracket} onChange={(e) => setTaxFedBracket(e.target.value)} className="settingsSelect" style={{ minWidth: 100 }}>
                  <option value="0.10">10%</option>
                  <option value="0.12">12%</option>
                  <option value="0.22">22%</option>
                  <option value="0.24">24%</option>
                  <option value="0.32">32%</option>
                  <option value="0.35">35%</option>
                  <option value="0.37">37%</option>
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">State tax rate</span>
                <input
                  type="number" step="0.001" min="0" max="0.15"
                  value={taxStateRate}
                  onChange={(e) => setTaxStateRate(e.target.value)}
                  className="settingsSelect"
                  style={{ minWidth: 80 }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">LTCG rate</span>
                <select value={taxLtcgRate} onChange={(e) => setTaxLtcgRate(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }}>
                  <option value="0">0%</option>
                  <option value="0.15">15%</option>
                  <option value="0.20">20%</option>
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4, cursor: "pointer" }}>
                <span className="small settingsMuted">NIIT (3.8%)</span>
                <div style={{ display: "flex", alignItems: "center", gap: 6, padding: "6px 0" }}>
                  <input type="checkbox" checked={taxNiit} onChange={(e) => setTaxNiit(e.target.checked)} />
                  <span className="small">{taxNiit ? "Yes" : "No"}</span>
                </div>
              </label>
            </div>
          )}

          {/* UK Tax Fields */}
          {taxJurisdiction === "UK" && (
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Basic rate (10%)</span>
                <input
                  type="number" step="0.01" min="0" max="1"
                  value={taxUkBasicRate}
                  onChange={(e) => setTaxUkBasicRate(e.target.value)}
                  className="settingsSelect"
                  style={{ minWidth: 80 }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Higher rate (20%)</span>
                <input
                  type="number" step="0.01" min="0" max="1"
                  value={taxUkHigherRate}
                  onChange={(e) => setTaxUkHigherRate(e.target.value)}
                  className="settingsSelect"
                  style={{ minWidth: 80 }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Annual exempt amount</span>
                <input
                  type="number" step="100" min="0"
                  value={taxUkExempt}
                  onChange={(e) => setTaxUkExempt(e.target.value)}
                  className="settingsSelect"
                  style={{ minWidth: 100 }}
                />
              </label>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", maxWidth: 280 }}>
                UK uses Section 104 pooled cost basis. Tax year runs Apr 6 to Apr 5.
                30-day bed-and-breakfasting rules apply.
              </div>
            </div>
          )}

          <div style={{ marginTop: 12 }}>
            <button
              className="btn btnPrimary"
              onClick={() => void handleSaveTaxConfig()}
              disabled={taxBusy}
              style={{ fontSize: "0.85rem" }}
            >
              {taxBusy ? "Saving..." : "Save"}
            </button>
          </div>
          {taxMsg && (
            <div className="small" style={{ marginTop: 8, color: taxMsg.startsWith("Error") ? "#e05c5c" : "#6ac68e" }}>
              {taxMsg}
            </div>
          )}
        </div>
      )}

      {/* Broker connections */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Broker connections</h2>
        <p className="small settingsMuted">
          Connect your brokerage accounts to automatically sync positions and transactions.
        </p>

        <div className="settingsConnectRow">
          <button className="btn btnPrimary" onClick={() => void handlePlaidConnect()} disabled={busy}>
            Connect via Plaid
          </button>
          <span className="small settingsMuted">IBKR, Fidelity, Vanguard, E*Trade + 10,000 more</span>
          <button className="btn" onClick={() => void handleSchwabConnect()} disabled={busy}>
            Connect Schwab
          </button>
          <span className="small settingsMuted">Direct OAuth</span>
        </div>

        {connections.length > 0 ? (
          <div className="brokerConnectedList" style={{ marginTop: 14 }}>
            {connections.map((bc) => (
              <div key={bc.connection_id} className="brokerConnectedRow">
                <span className="brokerConnectedName">
                  {bc.display_name || bc.plaid_institution_name || bc.account_id}
                </span>
                <span className="small settingsMuted" style={{ textTransform: "capitalize" }}>{bc.broker}</span>
                <span
                  className="brokerStatusDot"
                  style={{
                    background:
                      bc.status === "active" ? "#6ac68e"
                      : bc.status === "error" ? "#e05c5c"
                      : "#8a8fa8",
                  }}
                />
                <span className="small settingsMuted">
                  {bc.status === "error" && bc.last_error
                    ? bc.last_error.slice(0, 50)
                    : bc.last_sync_at
                      ? fmtDT(bc.last_sync_at)
                      : "never synced"}
                </span>
                <button
                  className="btn"
                  onClick={() => void handleSync(bc.connection_id)}
                  disabled={busy}
                  style={{ padding: "2px 8px", fontSize: "0.78rem" }}
                >
                  Sync
                </button>
                <button
                  className="btn"
                  onClick={() => void handleDelete(bc.connection_id)}
                  disabled={busy}
                  style={{ padding: "2px 8px", fontSize: "0.78rem", color: "#e05c5c" }}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        ) : (
          <p className="small settingsMuted" style={{ marginTop: 10 }}>No broker accounts connected yet.</p>
        )}

        {msg && (
          <div className="small" style={{ marginTop: 8, color: isError(msg) ? "#e05c5c" : "#6ac68e" }}>
            {msg}
          </div>
        )}
      </div>

      {/* Feedback */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Feedback</h2>
        <p className="small settingsMuted" style={{ marginBottom: 12 }}>
          Found a bug, have a suggestion, or want to share what&apos;s working? We read every message.
        </p>
        <a
          href={`mailto:contact@example.com?subject=Dawo feedback${email ? `&body=Account: ${email}%0A%0A` : ""}`}
          className="btn"
          style={{ display: "inline-block", textDecoration: "none" }}
        >
          Send feedback →
        </a>
      </div>

      {/* Footer */}
      <div className="settingsFooter">
        <a href="/privacy" className="settingsMuted small">Privacy Policy</a>
        <span className="settingsMuted small" style={{ margin: "0 8px" }}>·</span>
        <a href="/terms" className="settingsMuted small">Terms of Service</a>
      </div>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <Suspense fallback={<div className="settingsPage" style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading settings...</div>}>
      <SettingsPageInner />
    </Suspense>
  );
}
