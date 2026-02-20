"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<string>("");

  async function signUp() {
    setMsg("");
    const { error } = await supabase.auth.signUp({ email, password: pw });
    setMsg(error ? error.message : "Check your email to confirm sign-up (if enabled).");
  }

  async function signIn() {
    setMsg("");
    const { error } = await supabase.auth.signInWithPassword({ email, password: pw });
    if (error) {
      setMsg(error.message);
      return;
    }
    setMsg("Signed in.");
    router.replace("/");
  }

  async function oauth(provider: "google" | "apple") {
    setMsg("");
    const { error } = await supabase.auth.signInWithOAuth({ provider });
    if (error) setMsg(error.message);
  }

  return (
    <div style={{ maxWidth: 420, margin: "40px auto", fontFamily: "system-ui" }}>
      <h1>Onyx</h1>
      <p>Sign in to your workspace</p>

      <input placeholder="Email" value={email} onChange={e => setEmail(e.target.value)} style={{ width: "100%", padding: 10 }} />
      <input placeholder="Password" type="password" value={pw} onChange={e => setPw(e.target.value)} style={{ width: "100%", padding: 10, marginTop: 8 }} />

      <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
        <button onClick={signIn}>Sign In</button>
        <button onClick={signUp}>Sign Up</button>
      </div>

      <div style={{ marginTop: 16, display: "flex", gap: 8 }}>
        <button onClick={() => oauth("google")}>Continue with Google</button>
        <button onClick={() => oauth("apple")}>Continue with Apple</button>
      </div>

      {msg && <p style={{ marginTop: 12 }}>{msg}</p>}
    </div>
  );
}
