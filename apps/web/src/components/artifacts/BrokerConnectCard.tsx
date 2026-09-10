"use client";

import { useEffect, useState } from "react";
import {
  brokerConnections as fetchBrokerConnections,
  snaptradeConnectUrl,
  syncBrokerConnection,
  deleteBrokerConnection,
  portfolioImportCsv,
  portfolioAccounts,
} from "@/lib/client";
import { BrokerTrustGate, connectWithTrust } from "@/components/onboarding/BrokerTrustGate";
import type { BrokerConnection } from "@/lib/types";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { useAuth } from "@/providers/AuthProvider";
import { useFormat } from "@/lib/useFormat";

export function BrokerConnectCard() {
  const { planTier, email } = useAuth();
  const { fmtD } = useFormat();
  const isAdvisor = planTier === "advisor";
  const isPro = planTier === "pro" || planTier === "investor" || isAdvisor;
  const [connections, setConnections] = useState<BrokerConnection[]>([]);
  const [accounts, setAccounts] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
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

  // Resolve accountId for Pro/Advisor users
  function getTargetAccountId(): string | null {
    if (!isPro) return null;
    if (accountMode === "new" && newAccountName.trim()) {
      return newAccountName.trim().toUpperCase().replace(/\s+/g, "_");
    }
    if (accountMode === "existing" && targetAccount) {
      return targetAccount;
    }
    return null; // defaults to MAIN on backend
  }

  const [gateOpen, setGateOpen] = useState(false);
  async function startConnect() {
    setBusy(true); setMsg(null);
    try {
      const { redirect_url } = await snaptradeConnectUrl(getTargetAccountId());
      window.location.href = redirect_url;
    } catch (e: any) {
      setMsg(`Failed to connect: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }
  function handleConnect() { connectWithTrust(() => { void startConnect(); }, () => setGateOpen(true), email); }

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
        window.dispatchEvent(new Event("portfolio-imported"));
        window.dispatchEvent(new Event("portfolio-real-imported"));
        await loadConnections();
        return res;
      } else {
        setMsg(`Import error: ${res.error || "unknown"}`);
        return res;
      }
    } catch (e: any) {
      setMsg(`CSV import failed: ${e?.message || "unknown"}`);
      throw e;
    } finally { setBusy(false); }
  }

  if (loading) {
    return <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading connections...</div>;
  }

  const isError = msg && (msg.startsWith("Sync failed") || msg.startsWith("Failed") || msg.startsWith("Error"));

  return (
    <>
    <BrokerTrustGate open={gateOpen} who={email} onClose={() => setGateOpen(false)} onContinue={() => { setGateOpen(false); void startConnect(); }} />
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
          <div className="rd-sechead" style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Connected accounts</div>
          {connections.map((c) => (
            <div key={c.connection_id} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 0", borderBottom: "1px solid var(--border)" }}>
              <div>
                <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>
                  {c.display_name || c.plaid_institution_name || c.broker}
                </div>
                <div className="rd-num" style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 2 }}>
                  {c.status === "active" ? "Connected" : c.status}
                  {c.last_sync_at && ` · Last sync: ${fmtD(c.last_sync_at)}`}
                </div>
                {c.last_error && (
                  <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", marginTop: 2 }}>{c.last_error}</div>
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
                    background: "rgba(239,68,68,0.08)", color: "var(--tone-bad)", border: "none",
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
        <div className="rd-sechead" style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>
          {connections.length > 0 ? "Add another account" : "Connect your brokerage"}
        </div>
        <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginBottom: 18, lineHeight: 1.5 }}>
          Link your brokerage to automatically import holdings, track P&L, and get personalized recommendations.
        </div>

        {/* Pro/Advisor: account picker */}
        {isPro && (
          <div style={{ marginBottom: 16, padding: "14px 16px", background: "rgba(51,136,204,0.06)", borderRadius: 10, border: "1px solid rgba(51,136,204,0.12)" }}>
            <div className="rd-sechead" style={{ fontSize: "0.72rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent)", fontWeight: 600, marginBottom: 10 }}>Target account</div>
            <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
              <button
                onClick={() => setAccountMode("existing")}
                style={{
                  padding: "6px 14px", borderRadius: 6, fontSize: "0.78rem", fontWeight: 600, cursor: "pointer",
                  background: accountMode === "existing" ? "var(--accent)" : "var(--bg-inset)",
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
                  background: accountMode === "new" ? "var(--accent)" : "var(--bg-inset)",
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
                <option value="">Primary (default)</option>
                {accounts.filter(a => a !== "primary").map(a => (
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
            onClick={handleConnect}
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
            onClick={() => setShowCsvUpload(true)}
            disabled={busy}
            style={{
              background: "var(--bg-inset)", color: "var(--text)", border: "1px solid var(--border)",
              borderRadius: 8, padding: "10px 20px", fontSize: "0.88rem", fontWeight: 600,
              cursor: busy ? "wait" : "pointer", opacity: busy ? 0.6 : 1,
            }}
          >
            Upload CSV
          </button>
        </div>
        <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", marginTop: 14, lineHeight: 1.5 }}>
          Supports 20+ brokerages including Fidelity, Vanguard, Schwab, E*TRADE, Interactive Brokers, and more.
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
    </>
  );
}
