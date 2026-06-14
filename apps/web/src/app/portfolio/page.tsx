"use client";
import "@/app/app.css";
import { useState } from "react";
import { apiFetch } from "@/lib/api";
import CsvUploadModal from "./CsvUploadModal";

export default function PortfolioPage() {
  const [accountId, setAccountId] = useState("primary");
  const [status, setStatus] = useState("");
  const [statusType, setStatusType] = useState<"info" | "error" | "success">("info");
  const [showUpload, setShowUpload] = useState(false);
  const [busy, setBusy] = useState(false);

  async function createAccount() {
    setStatus("Creating account...");
    setStatusType("info");
    try {
      const r = await apiFetch(
        `/portfolio/accounts?account_id=${encodeURIComponent(accountId)}&base_currency=USD`,
        { method: "POST" }
      );
      setStatus(`Account ready: ${r.account_id}`);
      setStatusType("success");
    } catch (e: any) {
      setStatus(e?.message || "Failed to create account");
      setStatusType("error");
    }
  }

  async function handleUpload(file: File) {
    setBusy(true);
    setStatus("Uploading CSV...");
    setStatusType("info");
    try {
      const form = new FormData();
      form.append("file", file);
      await apiFetch(`/portfolio/${encodeURIComponent(accountId)}/upload-csv`, {
        method: "POST",
        body: form,
      });
      setStatus("Rebuilding positions...");
      await apiFetch(`/portfolio/${encodeURIComponent(accountId)}/rebuild-positions`, {
        method: "POST",
      });
      setStatus("Portfolio imported successfully!");
      setStatusType("success");
    } catch (e: any) {
      setStatus(e?.message || "Upload failed");
      setStatusType("error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="settingsPage">
      <div className="settingsHeader">
        <a href="/" className="settingsBack">← Back to app</a>
        <h1 className="settingsTitle">Portfolio</h1>
      </div>

      {/* Account setup */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Account</h2>
        <p className="small settingsMuted" style={{ marginBottom: 12 }}>
          Your portfolio account ID. Most users can leave this as primary.
        </p>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <input
            className="input"
            value={accountId}
            onChange={(e) => setAccountId(e.target.value)}
            style={{ maxWidth: 200 }}
          />
          <button className="btn" onClick={createAccount}>
            Create / Update
          </button>
        </div>
      </div>

      {/* Import holdings */}
      <div className="settingsCard">
        <h2 className="settingsSectionTitle">Import Holdings</h2>
        <p className="small settingsMuted" style={{ marginBottom: 12 }}>
          Upload a CSV file with your current holdings. We&apos;ll parse symbols,
          quantities, and optional cost basis automatically.
        </p>
        <button className="btn btnPrimary" onClick={() => setShowUpload(true)}>
          Import from CSV
        </button>
      </div>

      {/* Status message */}
      {status && (
        <div
          className="settingsCard"
          style={{
            borderColor:
              statusType === "error"
                ? "rgba(248,113,113,0.3)"
                : statusType === "success"
                ? "rgba(74,222,128,0.3)"
                : "var(--border-soft)",
            background:
              statusType === "error"
                ? "rgba(248,113,113,0.05)"
                : statusType === "success"
                ? "rgba(74,222,128,0.05)"
                : undefined,
          }}
        >
          <p
            className="small"
            style={{
              margin: 0,
              color:
                statusType === "error"
                  ? "var(--tone-bad)"
                  : statusType === "success"
                  ? "var(--tone-good)"
                  : "var(--muted)",
            }}
          >
            {status}
          </p>
        </div>
      )}

      {/* CSV Upload modal */}
      {showUpload && (
        <CsvUploadModal
          busy={busy}
          onUpload={handleUpload}
          onClose={() => setShowUpload(false)}
        />
      )}

      {/* Footer */}
      <div className="settingsFooter">
        <a href="/settings" className="settingsMuted small">Settings</a>
        <span className="settingsMuted small" style={{ margin: "0 8px" }}>·</span>
        <a href="/privacy" className="settingsMuted small">Privacy Policy</a>
        <span className="settingsMuted small" style={{ margin: "0 8px" }}>·</span>
        <a href="/terms" className="settingsMuted small">Terms of Service</a>
      </div>
    </div>
  );
}
