"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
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
} from "@/lib/client";
import type { BrokerConnection } from "@/lib/types";

type PlanInfo = {
  tier: string;
  status: string;
  trialing: boolean;
  days_remaining: number | null;
  trial_ends_at: string | null;
};

export default function SettingsPage() {
  const router = useRouter();
  const [email, setEmail] = useState<string | null>(null);
  const [connections, setConnections] = useState<BrokerConnection[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [plaidToken, setPlaidToken] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlanInfo | null>(null);
  const [billingBusy, setBillingBusy] = useState(false);

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      if (!data.session) { router.replace("/login"); return; }
      setEmail(data.session.user.email ?? null);
    }).catch(() => router.replace("/login"));
    void loadConnections();
    void loadPlan();
  }, [router]);

  async function loadPlan() {
    try {
      const res = await getUserPlan();
      setPlan(res);
    } catch {
      // billing may not be enabled in dev
    }
  }

  async function handleUpgrade(tier: string) {
    setBillingBusy(true);
    try {
      const res = await createCheckoutSession(tier);
      if (res.checkout_url) window.location.href = res.checkout_url;
    } catch (e: any) {
      setMsg(`Billing error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  async function handleManageBilling() {
    setBillingBusy(true);
    try {
      const res = await getBillingPortalUrl();
      if (res.portal_url) window.location.href = res.portal_url;
    } catch (e: any) {
      setMsg(`Billing portal error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  async function handleStartTrial(tier: string) {
    setBillingBusy(true);
    try {
      await activateTrial(tier);
      await loadPlan();
      setMsg(`${tier.charAt(0).toUpperCase() + tier.slice(1)} trial activated! 14 days free.`);
    } catch (e: any) {
      setMsg(`Trial error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  function tierLabel(tier: string) {
    if (tier === "starter") return "Starter (Free)";
    if (tier === "investor") return "Investor";
    if (tier === "pro") return "Pro";
    if (tier === "fund_manager") return "Fund Manager";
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
                background: plan.tier === "pro" || plan.tier === "fund_manager"
                  ? "rgba(10,132,255,0.15)" : plan.tier === "investor"
                  ? "rgba(106,198,142,0.15)" : "rgba(255,255,255,0.07)",
                color: plan.tier === "pro" || plan.tier === "fund_manager"
                  ? "#4a9eff" : plan.tier === "investor"
                  ? "#6ac68e" : "var(--muted)",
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
                  onClick={() => void handleStartTrial("investor")}
                  disabled={billingBusy}
                  style={{ fontSize: "0.85rem" }}
                >
                  Start 14-day Investor trial (free)
                </button>
                <button
                  className="btn"
                  onClick={() => void handleUpgrade("investor")}
                  disabled={billingBusy}
                  style={{ fontSize: "0.85rem" }}
                >
                  Upgrade to Investor — $15/mo
                </button>
              </>
            )}
            {plan.tier === "investor" && (
              <>
                <button
                  className="btn"
                  onClick={() => void handleUpgrade("pro")}
                  disabled={billingBusy}
                  style={{ fontSize: "0.85rem" }}
                >
                  Upgrade to Pro — $79/mo
                </button>
                <button
                  className="btn"
                  onClick={() => void handleManageBilling()}
                  disabled={billingBusy}
                  style={{ fontSize: "0.85rem" }}
                >
                  Manage billing
                </button>
              </>
            )}
            {(plan.tier === "pro" || plan.tier === "fund_manager") && (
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
                onClick={() => void handleUpgrade("investor")}
                disabled={billingBusy}
                style={{ fontSize: "0.85rem" }}
              >
                Reactivate subscription
              </button>
            )}
          </div>
        </div>
      )}

      {/* Account section */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Account</h2>
        <p className="settingsEmail">{email || "—"}</p>
        <button className="btn" onClick={() => void handleSignOut()}>Sign out</button>
      </div>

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
                      ? new Date(bc.last_sync_at).toLocaleString(undefined, {
                          month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
                        })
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
          href={`mailto:goutam.ullas@gmail.com?subject=Onyx feedback${email ? `&body=Account: ${email}%0A%0A` : ""}`}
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
