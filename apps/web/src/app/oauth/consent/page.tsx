"use client";
/**
 * /oauth/consent — the consent screen for Dawo as an OAuth 2.1 resource
 * (connector plan, 2026-09-11). Supabase Auth is the authorization server;
 * when a client (Claude, ChatGPT) asks for access, Supabase sends the user
 * here with `?authorization_id=…`. The page shows who is asking and what
 * Dawo will share, then approves or denies through supabase-js and sends
 * the user back to the client with the returned redirect URL.
 *
 * Not signed in: go to /login with `next` set to this page, so the user
 * lands back on the same authorization after signing in.
 */
import { useEffect, useState } from "react";
import { supabase } from "@/lib/supabase";
import { TRUST_GATE } from "@/lib/trust";

type Details = {
  client: { name?: string; client_name?: string; client_uri?: string; logo_uri?: string; redirect_uris?: string[] };
  user?: { email?: string };
  scope?: string;
  redirect_url?: string;
};

const SHARES = [
  "Your holdings and their weights, and which have a read or a recorded view.",
  "The read on any name you hold: what each price needs, the last print, the trend, the evidence with its sources.",
  "What cutting a position would cost, lot by lot; the watches on a name; the public read ledger.",
  "A view you state in the conversation, recorded in your own words as yours.",
];

export default function OAuthConsentPage() {
  const [authId, setAuthId] = useState<string | null>(null);
  const [details, setDetails] = useState<Details | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("authorization_id");
    setAuthId(id);
    if (!id) { setError("This page needs an authorization request from a connector; open Dawo from Claude or ChatGPT to start one."); return; }
    (async () => {
      const { data: s } = await supabase.auth.getSession();
      if (!s.session) {
        const next = encodeURIComponent(`/oauth/consent?authorization_id=${encodeURIComponent(id)}`);
        window.location.replace(`/login?next=${next}`);
        return;
      }
      const { data, error: e } = await supabase.auth.oauth.getAuthorizationDetails(id);
      if (e || !data) { setError(e?.message || "The authorization request could not be read; it may have expired. Start again from the connector."); return; }
      if (data.redirect_url) { window.location.replace(data.redirect_url); return; }   // already consented
      setDetails(data as unknown as Details);
    })().catch((e) => setError(e?.message || "Something went wrong reading the request."));
  }, []);

  const decide = async (approve: boolean) => {
    if (!authId) return;
    setBusy(true); setError(null);
    try {
      const { data, error: e } = approve
        ? await supabase.auth.oauth.approveAuthorization(authId)
        : await supabase.auth.oauth.denyAuthorization(authId);
      if (e || !data?.redirect_url) { setError(e?.message || "The decision could not be recorded."); setBusy(false); return; }
      window.location.replace(data.redirect_url);
    } catch (e: any) { setError(e?.message || "The decision could not be recorded."); setBusy(false); }
  };

  const client = details?.client;
  const clientName = client?.name || client?.client_name || "An application";
  const h: React.CSSProperties = { fontSize: "0.64rem", fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", margin: "0 0 6px" };
  const ul: React.CSSProperties = { margin: 0, paddingLeft: 18, fontSize: "0.9rem", lineHeight: 1.55, color: "var(--text-2, var(--text))", display: "grid", gap: 4 };
  return (
    <main style={{ minHeight: "100vh", background: "var(--bg)", color: "var(--text)", display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}>
      <div role="dialog" aria-labelledby="consent-title" style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, boxShadow: "var(--elev-3)", maxWidth: 560, width: "100%", padding: "22px 24px", display: "grid", gap: 16 }}>
        <div>
          <div style={h}>Connect to Dawo</div>
          <h1 id="consent-title" style={{ fontSize: "1.25rem", fontWeight: 700, margin: 0, lineHeight: 1.3 }}>
            {details ? <><b>{clientName}</b> wants to use Dawo on your behalf.</> : error ? "This request cannot be shown." : "Reading the request…"}
          </h1>
          {details?.user?.email && <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 4 }}>Signed in as {details.user.email}</div>}
        </div>
        {error && <p style={{ margin: 0, color: "var(--tone-bad)", fontSize: "0.9rem" }}>{error}</p>}
        {details && (
          <>
            <div><div style={h}>What it can read and record</div><ul style={ul}>{SHARES.map((t) => <li key={t}>{t}</li>)}</ul></div>
            <div><div style={h}>What Dawo can never do</div><ul style={ul}>{TRUST_GATE.never.map((t) => <li key={t}>{t}</li>)}</ul></div>
            <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--muted)" }}>
              Research, not advice: nothing is executed and nothing is recommended; a view recorded through this connection is yours.
              {client?.client_uri ? <> The application is at <span style={{ color: "var(--text-2)" }}>{client.client_uri}</span>.</> : null}
              {" "}You can revoke this in Dawo&apos;s settings at any time; see the <a href="/privacy" target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>privacy policy</a>.
            </p>
            <div style={{ display: "flex", gap: 10, justifyContent: "flex-end", flexWrap: "wrap" }}>
              <button type="button" disabled={busy} onClick={() => decide(false)} style={{ font: "inherit", padding: "8px 14px", borderRadius: 8, border: "1px solid var(--border)", background: "transparent", color: "var(--text)", cursor: "pointer" }}>Deny</button>
              <button type="button" disabled={busy} onClick={() => decide(true)} style={{ font: "inherit", fontWeight: 600, padding: "8px 16px", borderRadius: 8, border: "1px solid var(--accent)", background: "var(--accent)", color: "#fff", cursor: "pointer" }}>Allow {clientName} →</button>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
