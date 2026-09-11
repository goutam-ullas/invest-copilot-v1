"use client";
/**
 * Connected apps — the assistants a person has let use Dawo through the
 * connector (OAuth grants on Supabase Auth). Lists each with the date it was
 * granted and lets the person revoke it here, not only in the assistant.
 */
import { useCallback, useEffect, useState } from "react";
import { supabase } from "@/lib/supabase";
import { CONNECTOR } from "@/lib/trust";

type Grant = { client: { client_id?: string; id?: string; name?: string; client_name?: string; client_uri?: string }; scopes: string[]; granted_at: string };

export function ConnectedApps() {
  const [grants, setGrants] = useState<Grant[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const { data, error } = await supabase.auth.oauth.listGrants();
      if (error) { setMsg(error.message); setGrants([]); return; }
      setGrants((data as unknown as Grant[]) || []);
    } catch (e: any) { setMsg(e?.message || "Connected apps could not be read."); setGrants([]); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const revoke = async (g: Grant) => {
    const clientId = g.client.client_id || g.client.id;
    if (!clientId) return;
    setMsg(null);
    try {
      const { error } = await supabase.auth.oauth.revokeGrant({ clientId });
      if (error) { setMsg(error.message); return; }
      setMsg(`${g.client.name || g.client.client_name || "The app"} no longer has access.`);
      await load();
    } catch (e: any) { setMsg(e?.message || "The connection could not be revoked."); }
  };
  return (
    <div data-testid="connected-apps" style={{ marginTop: 18 }}>
      <h3 style={{ fontSize: "0.95rem", fontWeight: 600, margin: "0 0 4px" }}>Connected apps</h3>
      <p className="small settingsMuted" style={{ margin: "0 0 8px", maxWidth: "60ch" }}>
        Assistants you have let use Dawo (Claude, ChatGPT). They can read your holdings and reads and record a view you state; they can never trade or move money.
      </p>
      {grants === null && <div className="small settingsMuted">Reading connected apps…</div>}
      {grants && grants.length === 0 && <div className="small settingsMuted">No app is connected.</div>}
      {grants && grants.length > 0 && (
        <div className="brokerConnectedList">
          {grants.map((g) => (
            <div key={(g.client.client_id || g.client.id || "") + g.granted_at} className="brokerConnectedRow">
              <span className="brokerConnectedName">{g.client.name || g.client.client_name || "Unnamed app"}</span>
              <span className="small settingsMuted">since {String(g.granted_at).slice(0, 10)}{g.client.client_uri ? ` · ${g.client.client_uri}` : ""}</span>
              <button className="btn" onClick={() => void revoke(g)} style={{ padding: "2px 8px", fontSize: "0.75rem" }}>Revoke</button>
            </div>
          ))}
        </div>
      )}
      {msg && <div className="small settingsMuted" style={{ marginTop: 6 }}>{msg}</div>}
      <p className="small settingsMuted" style={{ margin: "8px 0 0", maxWidth: "60ch" }}>{CONNECTOR.revoke}</p>
    </div>
  );
}
