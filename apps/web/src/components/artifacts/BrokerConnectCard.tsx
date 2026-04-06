"use client";

import { useEffect, useState } from "react";
import { usePlaidLink } from "react-plaid-link";
import {
  brokerConnections as fetchBrokerConnections,
  plaidCreateLinkToken,
  plaidExchangeToken,
  schwabGetAuthUrl,
  snaptradeConnectUrl,
  syncBrokerConnection,
  deleteBrokerConnection,
  portfolioImportCsv,
  portfolioAccounts,
} from "@/lib/client";
import type { BrokerConnection } from "@/lib/types";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { useAuth } from "@/providers/AuthProvider";
import { useFormat } from "@/lib/useFormat";

export function BrokerConnectCard() {
  const { planTier } = useAuth();
  const { fmtD } = useFormat();
  const isAdvisor = planTier === "advisor";
  const [connections, setConnections] = useState<BrokerConnection[]>([]);
  const [accounts, setAccounts] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [plaidToken, setPlaidToken] = useState<string | null>(null);
  const [showCsvUpload, setShowCsvUpload] = useState(false);
  // Advisor account targeting
  const [accountMode, setAccountMode] = useState<"existing" | "new">("existing");
  const [targetAccount, setTargetAccount] = useState("");
  const [newAccountName, setNewAccountName] = useState("");

  useEffect(() => {
    loadConnections();
  }, []);

  async function loadConnections() {
    try {
      const [connRes, acctsRes] = await Promise.allSettled([
        fetchBrokerConnections(),
        isAdvisor ? portfolioAccounts() : Promise.resolve({ accounts: [] }),
      ]);
      if (connRes.status === "fulfilled") setConnections(connRes.value.connections ?? []);
      if (acctsRes.status === "fulfilled") {
        const raw = acctsRes.value.accounts ?? [];
        setAccounts(raw.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean));
      }
    } catch {
      // broker integration may not be enabled
    } finally {
      setLoading(false);
    }
  }

  // Resolve accountId for Advisor users
  function getTargetAccountId(): string | null {
    if (!isAdvisor) return null;
    if (accountMode === "new" && newAccountName.trim()) {
      return newAccountName.trim().toUpperCase().replace(/\s+/g, "_");
    }
    if (accountMode === "existing" && targetAccount) {
      return targetAccount;
    }
    return null; // defaults to MAIN on backend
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
      const { auth_url } = await schwabGetAuthUrl(getTargetAccountId());
      window.location.href = auth_url;
    } catch (e: any) {
      setMsg(`Failed to start Schwab: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  async function handleSnapTradeConnect() {
    setBusy(true); setMsg(null);
    try {
      const { redirect_url } = await snaptradeConnectUrl(getTargetAccountId());
      window.location.href = redirect_url;
    } catch (e: any) {
      setMsg(`Failed to start SnapTrade: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  const { open: openPlaid, ready: plaidReady } = usePlaidLink({
    token: plaidToken ?? "",
    onSuccess: async (publicToken, metadata) => {
      setBusy(true); setMsg(null);
      try {
        const res = await plaidExchangeToken(publicToken, metadata as Record<string, any>, getTargetAccountId());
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
    setBusy(true); setMsg(null);
    try {
      await deleteBrokerConnection(id);
      setMsg("Connection removed.");
      await loadConnections();
    } catch (e: any) {
      setMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setBusy(false); }
  }

  async function handleCsvUpload(file: File, mode?: string, accountId?: string | null) {
    setBusy(true); setMsg(null);
    try {
      const res = await portfolioImportCsv(file, accountId ?? undefined, mode);
      if (res.ok) {
        setMsg(`Imported ${res.rows_upserted || res.rows_inserted || 0} holdings from CSV.`);
        setShowCsvUpload(false);
        await loadConnections();
      } else {
        setMsg(`Import error: ${res.error || "unknown"}`);
      }
    } catch (e: any) {
      setMsg(`CSV import failed: ${e?.message || "unknown"}`);
    } finally { setBusy(false); }
  }

  if (loading) {
    return <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading connections...</div>;
  }

  const isError = msg && (msg.startsWith("Sync failed") || msg.startsWith("Failed") || msg.startsWith("Error") || msg.startsWith("Plaid error"));

  return (
    <div>
      {/* Status message */}
      {msg && (
        <div style={{
          padding: "10px 16px",
          marginBottom: 14,
          borderRadius: 10,
          fontSize: "0.84rem",
          background: isError ? "rgba(239,68,68,0.1)" : "rgba(34,197,94,0.1)",
          color: isError ? "#ef4444" : "#22c55e",
          border: `1px solid ${isError ? "rgba(239,68,68,0.2)" : "rgba(34,197,94,0.2)"}`,
        }}>
          {msg}
        </div>
      )}

      {/* Existing connections */}
      {connections.length > 0 && (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Connected accounts</div>
          {connections.map((c) => (
            <div key={c.connection_id} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 0", borderBottom: "1px solid var(--border)" }}>
              <div>
                <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>
                  {c.display_name || c.plaid_institution_name || c.broker}
                </div>
                <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 2 }}>
                  {c.broker.toUpperCase()} {c.status === "active" ? "" : ` \u00b7 ${c.status}`}
                  {c.last_sync_at && ` \u00b7 Last sync: ${fmtD(c.last_sync_at)}`}
                </div>
                {c.last_error && (
                  <div style={{ fontSize: "0.72rem", color: "#ef4444", marginTop: 2 }}>{c.last_error}</div>
                )}
                {c.broker === "plaid" && (
                  <div style={{ fontSize: "0.72rem", color: "var(--accent)", marginTop: 3 }}>
                    Upgrade: remove and re-connect via SnapTrade for better reliability.
                  </div>
                )}
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  onClick={() => handleSync(c.connection_id)}
                  disabled={busy}
                  style={{
                    background: "var(--accent-subtle)", color: "var(--accent)", border: "none",
                    borderRadius: 6, padding: "6px 12px", fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
                  }}
                >
                  Sync
                </button>
                <button
                  onClick={() => handleDelete(c.connection_id)}
                  disabled={busy}
                  style={{
                    background: "rgba(239,68,68,0.08)", color: "#ef4444", border: "none",
                    borderRadius: 6, padding: "6px 12px", fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
                  }}
                >
                  Remove
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Connect new */}
      <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px" }}>
        <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>
          {connections.length > 0 ? "Add another account" : "Connect your brokerage"}
        </div>
        <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginBottom: 18, lineHeight: 1.5 }}>
          Link your brokerage to automatically import holdings, track P&L, and get personalized recommendations.
        </div>

        {/* Advisor: account picker */}
        {isAdvisor && (
          <div style={{ marginBottom: 16, padding: "14px 16px", background: "rgba(51,136,204,0.06)", borderRadius: 10, border: "1px solid rgba(51,136,204,0.12)" }}>
            <div style={{ fontSize: "0.72rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent)", fontWeight: 600, marginBottom: 10 }}>Target account</div>
            <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
              <button
                onClick={() => setAccountMode("existing")}
                style={{
                  padding: "6px 14px", borderRadius: 6, fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
                  background: accountMode === "existing" ? "var(--accent)" : "rgba(255,255,255,0.06)",
                  color: accountMode === "existing" ? "#fff" : "var(--muted)",
                  border: accountMode === "existing" ? "none" : "1px solid var(--border)",
                }}
              >
                Existing account
              </button>
              <button
                onClick={() => setAccountMode("new")}
                style={{
                  padding: "6px 14px", borderRadius: 6, fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
                  background: accountMode === "new" ? "var(--accent)" : "rgba(255,255,255,0.06)",
                  color: accountMode === "new" ? "#fff" : "var(--muted)",
                  border: accountMode === "new" ? "none" : "1px solid var(--border)",
                }}
              >
                New account
              </button>
            </div>
            {accountMode === "existing" ? (
              <select
                className="hdEditInput"
                value={targetAccount}
                onChange={e => setTargetAccount(e.target.value)}
                style={{ width: "100%", fontSize: "0.84rem" }}
              >
                <option value="">MAIN (default)</option>
                {accounts.filter(a => a !== "MAIN").map(a => (
                  <option key={a} value={a}>{a}</option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                className="hdEditInput"
                placeholder="e.g. Client Name, Trust Account"
                value={newAccountName}
                onChange={e => setNewAccountName(e.target.value)}
                style={{ width: "100%", fontSize: "0.84rem" }}
              />
            )}
          </div>
        )}

        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <button
            onClick={handleSnapTradeConnect}
            disabled={busy}
            style={{
              background: "var(--accent)", color: "#fff", border: "none",
              borderRadius: 8, padding: "10px 20px", fontSize: "0.88rem", fontWeight: 600,
              cursor: busy ? "wait" : "pointer", opacity: busy ? 0.6 : 1,
            }}
          >
            Connect Brokerage
          </button>
          <button
            onClick={handleSchwabConnect}
            disabled={busy}
            style={{
              background: "rgba(255,255,255,0.06)", color: "var(--text)", border: "1px solid var(--border)",
              borderRadius: 8, padding: "10px 20px", fontSize: "0.88rem", fontWeight: 600,
              cursor: busy ? "wait" : "pointer", opacity: busy ? 0.6 : 1,
            }}
          >
            Connect Schwab
          </button>
          <button
            onClick={handlePlaidConnect}
            disabled={busy}
            style={{
              background: "rgba(255,255,255,0.06)", color: "var(--text)", border: "1px solid var(--border)",
              borderRadius: 8, padding: "10px 20px", fontSize: "0.88rem", fontWeight: 600,
              cursor: busy ? "wait" : "pointer", opacity: busy ? 0.6 : 1,
            }}
          >
            Connect via Plaid
          </button>
          <button
            onClick={() => setShowCsvUpload(true)}
            disabled={busy}
            style={{
              background: "rgba(255,255,255,0.06)", color: "var(--text)", border: "1px solid var(--border)",
              borderRadius: 8, padding: "10px 20px", fontSize: "0.88rem", fontWeight: 600,
              cursor: busy ? "wait" : "pointer", opacity: busy ? 0.6 : 1,
            }}
          >
            Upload CSV
          </button>
        </div>
        <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", marginTop: 14, lineHeight: 1.5 }}>
          Connect Brokerage supports 20+ retail brokerages including Fidelity, Vanguard, E*TRADE, Interactive Brokers, and more.
          Or upload a CSV with your holdings or transaction history. Your credentials are never stored by Dawo.
        </div>
      </div>

      {/* CSV Upload Modal */}
      {showCsvUpload && (
        <CsvUploadModal
          busy={busy}
          onUpload={handleCsvUpload}
          onClose={() => setShowCsvUpload(false)}
          planTier={planTier || undefined}
          accounts={accounts}
        />
      )}
    </div>
  );
}
