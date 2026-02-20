"use client";
import { useState } from "react";
import { apiFetch } from "@/lib/api";

export default function PortfolioPage() {
  const [accountId, setAccountId] = useState("MAIN");
  const [status, setStatus] = useState("");

  async function createAccount() {
    setStatus("Creating account...");
    const r = await apiFetch(`/portfolio/accounts?account_id=${encodeURIComponent(accountId)}&base_currency=USD`, { method: "POST" });
    setStatus(`Account ready: ${r.account_id}`);
  }

  async function upload(file: File) {
    setStatus("Uploading CSV...");
    const form = new FormData();
    form.append("file", file);
    await apiFetch(`/portfolio/${encodeURIComponent(accountId)}/upload-csv`, { method: "POST", body: form });
    setStatus("Uploaded. Rebuilding positions...");
    await apiFetch(`/portfolio/${encodeURIComponent(accountId)}/rebuild-positions`, { method: "POST" });
    setStatus("Done.");
  }

  return (
    <div style={{ maxWidth: 700, margin: "40px auto", fontFamily: "system-ui" }}>
      <h1>Portfolio</h1>

      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <input value={accountId} onChange={e => setAccountId(e.target.value)} style={{ padding: 10 }} />
        <button onClick={createAccount}>Create/Update Account</button>
      </div>

      <div style={{ marginTop: 16 }}>
        <input type="file" accept=".csv" onChange={e => e.target.files?.[0] && upload(e.target.files[0])} />
      </div>

      {status && <p style={{ marginTop: 12 }}>{status}</p>}
    </div>
  );
}
