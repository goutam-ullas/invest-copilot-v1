"use client";

/**
 * ProductPreview — static HTML/CSS mock of the app's two-panel layout.
 * Shows Terminal (left) + View Panel (right) with realistic content.
 * Always dark-themed regardless of page theme (showing the product).
 */
export function ProductPreview() {
  return (
    <div style={{
      background: "#0A0A0F",
      border: "1px solid #1a1a1a",
      borderRadius: 12,
      overflow: "hidden",
      boxShadow: "0 24px 80px rgba(0,0,0,0.3)",
      display: "grid",
      gridTemplateColumns: "1fr 1fr",
      fontSize: "0.72rem",
      color: "#E8E8ED",
      fontFamily: "inherit",
      maxHeight: 420,
    }}>
      {/* Terminal (left) */}
      <div style={{ borderRight: "1px solid #1a1a1a", display: "flex", flexDirection: "column", overflow: "hidden" }}>
        {/* Messages */}
        <div style={{ flex: 1, padding: "16px 14px", display: "flex", flexDirection: "column", gap: 10, overflow: "hidden" }}>
          {/* User message */}
          <div style={{ alignSelf: "flex-end", background: "#1A8FD4", color: "#fff", padding: "6px 12px", borderRadius: "10px 10px 2px 10px", fontSize: "0.72rem", maxWidth: "80%" }}>
            Diagnose my portfolio
          </div>

          {/* Tool results */}
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {["Portfolio overview", "Factor attribution", "Stress test"].map(t => (
              <div key={t} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.64rem", color: "#8B8B96" }}>
                <span style={{ color: "#4ade80", fontSize: "0.6rem" }}>✓</span>
                <span>{t}</span>
                <span style={{ marginLeft: "auto", fontSize: "0.58rem", color: "#444" }}>Open in canvas →</span>
              </div>
            ))}
          </div>

          {/* Synthesis */}
          <div style={{ background: "#16161E", border: "1px solid #1a1a1a", borderRadius: 8, padding: "10px 12px" }}>
            <div style={{ fontSize: "0.56rem", fontWeight: 700, color: "#666", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>Bottom line</div>
            <div style={{ fontSize: "0.7rem", color: "#ccc", lineHeight: 1.5 }}>
              Solid core — VOO + SCHD framework is sound. But AAPL at 28% is significant single-stock concentration...
            </div>
          </div>

          {/* Chips */}
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            {["Stress-test tech crash", "Deep dive on weakest"].map(c => (
              <span key={c} style={{ padding: "3px 8px", borderRadius: 12, fontSize: "0.6rem", border: "1px solid #333", color: "#999" }}>{c}</span>
            ))}
          </div>
        </div>

        {/* Input */}
        <div style={{ borderTop: "1px solid #1a1a1a", padding: "8px 14px", display: "flex", alignItems: "center", gap: 8 }}>
          <div style={{ flex: 1, background: "#111", border: "1px solid #222", borderRadius: 6, padding: "6px 10px", fontSize: "0.68rem", color: "#555" }}>
            Ask Dawo...
          </div>
        </div>
      </div>

      {/* View Panel (right) */}
      <div style={{ display: "flex", flexDirection: "column", overflow: "hidden" }}>
        {/* View selector */}
        <div style={{ borderBottom: "1px solid #1a1a1a", padding: "6px 14px", display: "flex", gap: 6, alignItems: "center" }}>
          {["Portfolio", "Ideas", "Positions", "Markets"].map((v, i) => (
            <span key={v} style={{
              padding: "2px 8px", borderRadius: 4, fontSize: "0.6rem", fontWeight: i === 0 ? 600 : 400,
              color: i === 0 ? "#1A8FD4" : "#666",
              border: i === 0 ? "1px solid #1A8FD4" : "1px solid transparent",
              background: i === 0 ? "rgba(26,143,212,0.1)" : "transparent",
            }}>{v}</span>
          ))}
        </div>

        {/* Portfolio content */}
        <div style={{ flex: 1, padding: "12px 14px", overflow: "hidden" }}>
          {/* Metrics strip */}
          <div style={{ display: "flex", gap: 12, marginBottom: 12, fontSize: "0.64rem" }}>
            <span style={{ color: "#E8E8ED", fontWeight: 600 }}>$113,117</span>
            <span style={{ color: "#f87171" }}>Day -1,117 (-1.0%)</span>
            <span style={{ color: "#4ade80" }}>P&L +$43,142</span>
            <span style={{ color: "#666" }}>7 pos</span>
          </div>

          {/* Mini chart */}
          <div style={{ background: "#111", borderRadius: 6, padding: "8px", marginBottom: 12, height: 60, display: "flex", alignItems: "flex-end", gap: 2 }}>
            {[30, 28, 32, 25, 35, 33, 38, 36, 40, 42, 38, 45, 43, 48, 50, 47, 52, 55, 53, 58].map((h, i) => (
              <div key={i} style={{ flex: 1, background: "rgba(26,143,212,0.4)", borderRadius: "2px 2px 0 0", height: `${h}%`, minWidth: 2 }} />
            ))}
          </div>

          {/* Performance tiles */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 6, marginBottom: 12 }}>
            {[
              { label: "RETURN", value: "+6.46%", color: "#f87171" },
              { label: "SHARPE", value: "-0.52", color: "#f87171" },
              { label: "BETA", value: "1.25", color: "#E8E8ED" },
            ].map(m => (
              <div key={m.label} style={{ background: "#16161E", border: "1px solid #1a1a1a", borderRadius: 6, padding: "6px 8px" }}>
                <div style={{ fontSize: "0.5rem", fontWeight: 600, color: "#555", textTransform: "uppercase", letterSpacing: "0.04em" }}>{m.label}</div>
                <div style={{ fontSize: "0.82rem", fontWeight: 700, color: m.color, fontVariantNumeric: "tabular-nums" }}>{m.value}</div>
              </div>
            ))}
          </div>

          {/* Holdings mini table */}
          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
            {[
              { sym: "AAPL", w: "28%", val: "$31,272", chg: "+2.3%" },
              { sym: "MSFT", w: "18%", val: "$20,361", chg: "-0.8%" },
              { sym: "NVDA", w: "15%", val: "$16,967", chg: "+1.1%" },
              { sym: "VOO", w: "12%", val: "$13,574", chg: "-0.3%" },
            ].map(h => (
              <div key={h.sym} style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 0", borderBottom: "1px solid #111" }}>
                <span style={{ fontWeight: 700, fontSize: "0.68rem", color: "#E8E8ED", width: 36 }}>{h.sym}</span>
                <span style={{ fontSize: "0.6rem", color: "#666", width: 28 }}>{h.w}</span>
                <span style={{ fontSize: "0.64rem", color: "#ccc", fontVariantNumeric: "tabular-nums", flex: 1 }}>{h.val}</span>
                <span style={{ fontSize: "0.6rem", color: h.chg.startsWith("+") ? "#4ade80" : "#f87171", fontVariantNumeric: "tabular-nums" }}>{h.chg}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
