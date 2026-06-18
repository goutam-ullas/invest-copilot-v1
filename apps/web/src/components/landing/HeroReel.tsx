"use client";

/**
 * HeroReel — the animated product "demo reel" in the landing hero.
 *
 * A looping, autoplaying in-browser animation that *simulates* a walkthrough of
 * Dawo: the daily brief → a stock verdict → tuning a valuation → asking Dawo a
 * question. A simulated cursor moves + clicks between scenes; each scene gently
 * zooms (Ken Burns); the copilot scene types a question and streams an answer.
 *
 * No real recording / no network — pure DOM/CSS, illustrative figures (the hero
 * caption carries the "illustrative, not advice" disclaimer). The static brief
 * card is passed in as `children` and used both as scene 1 AND as the fallback
 * for prefers-reduced-motion and mobile (where the hero collapses to one column).
 *
 * Swap-for-real-video note: to replace this with an actual screencast later,
 * drop a <video autoplay muted loop playsinline> in place of <HeroReel> in
 * LandingPage's hero artifact slot — the surrounding layout is unchanged.
 */

import React, { useEffect, useRef, useState } from "react";

const QUESTION = "Is NVDA priced for perfection?";
const ANSWER_LINES = [
  "Short answer: priced for a lot — not everything.",
  "The base case already bakes in growth above consensus, but the quality holds up.",
  "Worth holding if you believe the datacenter ramp; the multiple is the risk.",
];
const STAGE_MAX = 440;
const STAGE_H = 460;

type Pt = { x: number; y: number }; // percentage coords within the stage

const card: React.CSSProperties = {
  position: "absolute",
  inset: 0,
  background: "var(--card)",
  border: "1px solid var(--border-soft)",
  borderRadius: 14,
  boxShadow: "var(--elev-1)",
  padding: "16px 18px",
  overflow: "hidden",
};
const LABEL: React.CSSProperties = {
  fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em",
  textTransform: "uppercase", color: "var(--muted)",
};

export function HeroReel({ children }: { children: React.ReactNode }) {
  const [mounted, setMounted] = useState(false);
  const [reduce, setReduce] = useState(false);
  const [scene, setScene] = useState(0);
  const [cursor, setCursor] = useState<Pt>({ x: 64, y: 18 });
  const [click, setClick] = useState(0);
  const [typed, setTyped] = useState("");
  const [answerN, setAnswerN] = useState(0);
  const [sliderPct, setSliderPct] = useState(34);
  const [fair, setFair] = useState(185);
  const timers = useRef<number[]>([]);

  // Detect prefers-reduced-motion and mobile (the hero collapses ≤860px).
  useEffect(() => {
    setMounted(true);
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mqR = window.matchMedia("(prefers-reduced-motion: reduce)");
    const mqM = window.matchMedia("(max-width: 860px)");
    const update = () => setReduce(mqR.matches || mqM.matches);
    update();
    mqR.addEventListener?.("change", update);
    mqM.addEventListener?.("change", update);
    return () => {
      mqR.removeEventListener?.("change", update);
      mqM.removeEventListener?.("change", update);
    };
  }, []);

  // The looping timeline.
  useEffect(() => {
    if (!mounted || reduce) return;
    const at = (ms: number, fn: () => void) => { timers.current.push(window.setTimeout(fn, ms)); };

    const loop = () => {
      timers.current.forEach(clearTimeout);
      timers.current = [];
      // reset to scene 0
      setScene(0); setTyped(""); setAnswerN(0); setSliderPct(34); setFair(185);
      setCursor({ x: 64, y: 16 });

      // scene 0 (brief) — gentle zoom, then cursor moves to a "tab" + clicks
      at(2900, () => setCursor({ x: 60, y: 12 }));
      at(3300, () => setClick((c) => c + 1));
      at(3500, () => setScene(1));

      // scene 1 (verdict) — cursor moves down to the slider
      at(5700, () => setCursor({ x: 30, y: 58 }));
      at(6300, () => setClick((c) => c + 1));
      at(6600, () => setScene(2));

      // scene 2 (valuation) — slider slides, fair value re-prices
      at(6950, () => setSliderPct(78));
      [191, 196, 200, 204].forEach((v, i) => at(7050 + i * 240, () => setFair(v)));
      at(8900, () => setCursor({ x: 50, y: 83 }));
      at(9500, () => setClick((c) => c + 1));
      at(9800, () => setScene(3));

      // scene 3 (copilot) — type the question, then stream the answer
      const typeStart = 10150;
      for (let i = 1; i <= QUESTION.length; i++) {
        at(typeStart + i * 45, () => setTyped(QUESTION.slice(0, i)));
      }
      const answerStart = typeStart + QUESTION.length * 45 + 450;
      ANSWER_LINES.forEach((_, i) => at(answerStart + i * 620, () => setAnswerN(i + 1)));

      at(15800, loop);
    };
    loop();
    return () => { timers.current.forEach(clearTimeout); timers.current = []; };
  }, [mounted, reduce]);

  // SSR + reduced-motion + mobile: render the static brief only.
  if (!mounted || reduce) {
    return <div style={{ width: "100%", maxWidth: STAGE_MAX }}>{children}</div>;
  }

  const layer = (i: number): React.CSSProperties => ({
    ...card,
    opacity: scene === i ? 1 : 0,
    transform: `scale(${scene === i ? 1.035 : 1})`,
    transition: "opacity 0.55s ease, transform 4.8s ease",
    pointerEvents: "none",
  });

  const growth = Math.round(12 + (sliderPct / 100) * 22);

  return (
    <div
      role="img"
      aria-label="Animated preview of Dawo: a daily brief, a stock verdict, tuning a valuation, and asking Dawo a question."
      style={{ position: "relative", width: "100%", maxWidth: STAGE_MAX, height: STAGE_H, margin: "0 auto" }}
    >
      <style>{`
        @keyframes heroReelPing { from { transform: translate(-50%, -50%) scale(0.3); opacity: 0.5; } to { transform: translate(-50%, -50%) scale(2.4); opacity: 0; } }
        @keyframes heroReelCaret { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
        @keyframes heroReelFadeUp { from { opacity: 0; transform: translateY(5px); } to { opacity: 1; transform: translateY(0); } }
      `}</style>

      {/* Scene 0 — the daily brief (also the fallback) */}
      <div style={layer(0)}>{children}</div>

      {/* Scene 1 — a stock verdict */}
      <div style={layer(1)}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 12 }}>
          <span style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)" }}>NVDA <span style={{ color: "var(--muted)", fontWeight: 400 }}>· Nvidia</span></span>
          <span style={{ fontSize: "1.05rem", fontWeight: 700, color: "var(--text)" }}>$171.30</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
          <span style={{ fontSize: "0.66rem", fontWeight: 800, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--tone-good)", background: "var(--tone-good-bg)", border: "1px solid var(--tone-good-border)", borderRadius: 6, padding: "3px 9px" }}>Undervalued</span>
          <span style={{ fontSize: "0.78rem", color: "var(--text-2)" }}>Conviction 72</span>
        </div>
        <div style={{ height: 6, borderRadius: 3, background: "var(--card2, var(--bg-inset))", marginBottom: 18, overflow: "hidden" }}>
          <div style={{ width: "72%", height: "100%", background: "var(--tone-good)", borderRadius: 3 }} />
        </div>
        <div style={LABEL}>12-mo scenarios</div>
        <div style={{ position: "relative", height: 8, borderRadius: 4, background: "var(--card2, var(--bg-inset))", margin: "12px 0 8px" }}>
          <div style={{ position: "absolute", left: "8%", right: "12%", top: 0, bottom: 0, background: "var(--accent-bg)", borderRadius: 4 }} />
          <div style={{ position: "absolute", left: "52%", top: -3, width: 2, height: 14, background: "var(--text)" }} />
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.74rem", color: "var(--text-2)" }}>
          <span>Bear $120</span><span style={{ color: "var(--text)", fontWeight: 600 }}>Base $185</span><span>Bull $230</span>
        </div>
        <div style={{ display: "flex", gap: 8, marginTop: 18 }}>
          {[["Fwd P/E", "31x"], ["EV/EBITDA", "24x"], ["FCF yld", "2.1%"]].map(([k, v]) => (
            <div key={k} style={{ flex: 1, background: "var(--card2, var(--bg-inset))", borderRadius: 8, padding: "8px 10px" }}>
              <div style={{ fontSize: "0.64rem", color: "var(--muted)" }}>{k}</div>
              <div style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>{v}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Scene 2 — tune the valuation */}
      <div style={layer(2)}>
        <div style={{ ...LABEL, marginBottom: 14 }}>Tune the assumptions</div>
        <Slider label="Revenue growth · 5-yr" value={`${growth}%`} pct={sliderPct} live />
        <div style={{ height: 14 }} />
        <Slider label="Operating margin" value="34%" pct={62} />
        <div style={{ marginTop: 22, paddingTop: 16, borderTop: "1px solid var(--border-soft)", display: "flex", alignItems: "baseline", justifyContent: "space-between" }}>
          <span style={LABEL}>Fair value</span>
          <span style={{ fontSize: "1.5rem", fontWeight: 700, color: "var(--tone-good)", fontVariantNumeric: "tabular-nums" }}>${fair}</span>
        </div>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 6 }}>Move a slider and the fair value recomputes live.</div>
      </div>

      {/* Scene 3 — ask Dawo */}
      <div style={layer(3)}>
        <div style={{ ...LABEL, marginBottom: 12 }}>Ask Dawo</div>
        <div style={{ background: "var(--card2, var(--bg-inset))", border: "1px solid var(--border-soft)", borderRadius: 10, padding: "10px 12px", fontSize: "0.86rem", color: "var(--text)", marginBottom: 14, minHeight: 20 }}>
          {typed}
          <span style={{ display: "inline-block", width: 2, height: "1em", background: "var(--accent)", marginLeft: 1, verticalAlign: "text-bottom", animation: "heroReelCaret 1s step-end infinite" }} />
        </div>
        {answerN > 0 && (
          <div>
            <div style={{ ...LABEL, color: "var(--accent-text)", marginBottom: 8 }}>Dawo</div>
            {ANSWER_LINES.slice(0, answerN).map((line, i) => (
              <p key={i} style={{ fontSize: "0.84rem", lineHeight: 1.5, color: i === 0 ? "var(--text)" : "var(--text-2)", margin: "0 0 8px", animation: "heroReelFadeUp 0.4s ease both" }}>{line}</p>
            ))}
            {answerN >= ANSWER_LINES.length && (
              <span style={{ display: "inline-block", marginTop: 4, fontSize: "0.74rem", fontWeight: 600, color: "var(--accent-text)", animation: "heroReelFadeUp 0.4s ease both" }}>3 sources →</span>
            )}
          </div>
        )}
      </div>

      {/* Simulated cursor + click ripple */}
      <div
        aria-hidden
        style={{
          position: "absolute", left: `${cursor.x}%`, top: `${cursor.y}%`,
          transition: "left 0.7s cubic-bezier(0.4,0,0.2,1), top 0.7s cubic-bezier(0.4,0,0.2,1)",
          pointerEvents: "none", zIndex: 3,
        }}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="var(--text)" stroke="var(--card)" strokeWidth="1.4" style={{ filter: "drop-shadow(0 1px 2px rgba(0,0,0,0.35))" }}>
          <path d="M5 3l6 16 2.5-6.5L20 10z" />
        </svg>
        <span
          key={click}
          aria-hidden
          style={{
            position: "absolute", left: 3, top: 3, width: 22, height: 22, borderRadius: "50%",
            border: "2px solid var(--accent)",
            animation: click ? "heroReelPing 0.6s ease-out" : "none",
            opacity: 0,
          }}
        />
      </div>
    </div>
  );
}

function Slider({ label, value, pct, live }: { label: string; value: string; pct: number; live?: boolean }) {
  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.78rem", marginBottom: 7 }}>
        <span style={{ color: "var(--text-2)" }}>{label}</span>
        <span style={{ color: "var(--text)", fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{value}</span>
      </div>
      <div style={{ position: "relative", height: 6, borderRadius: 3, background: "var(--card2, var(--bg-inset))" }}>
        <div style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${pct}%`, background: "var(--accent)", borderRadius: 3, transition: live ? "width 1.6s cubic-bezier(0.4,0,0.2,1)" : "none" }} />
        <div style={{ position: "absolute", left: `${pct}%`, top: "50%", width: 14, height: 14, borderRadius: "50%", background: "var(--card)", border: "2px solid var(--accent)", transform: "translate(-50%, -50%)", transition: live ? "left 1.6s cubic-bezier(0.4,0,0.2,1)" : "none", boxShadow: "var(--elev-1)" }} />
      </div>
    </div>
  );
}
