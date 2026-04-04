"use client";

import { useState, useCallback } from "react";
import { PostHogProvider, trackEvent } from "@/providers/PostHogProvider";

const DEMO_PORTFOLIOS = [
  {
    name: "Tech-Heavy Growth",
    emoji: "\u{1F4BB}",
    holdings: [
      { symbol: "AAPL", qty: 50, avg_cost: 178.25, price: 195.80, sector: "Technology" },
      { symbol: "MSFT", qty: 30, avg_cost: 380.50, price: 415.20, sector: "Technology" },
      { symbol: "NVDA", qty: 25, avg_cost: 850.00, price: 920.50, sector: "Technology" },
      { symbol: "GOOGL", qty: 20, avg_cost: 155.75, price: 172.40, sector: "Technology" },
      { symbol: "META", qty: 35, avg_cost: 475.00, price: 510.30, sector: "Technology" },
      { symbol: "AMZN", qty: 15, avg_cost: 185.50, price: 198.75, sector: "Consumer Cyclical" },
      { symbol: "TSM", qty: 40, avg_cost: 165.00, price: 178.50, sector: "Technology" },
      { symbol: "AVGO", qty: 10, avg_cost: 175.00, price: 192.30, sector: "Technology" },
    ],
  },
  {
    name: "Diversified Blue-Chip",
    emoji: "\u{1F3AF}",
    holdings: [
      { symbol: "AAPL", qty: 25, avg_cost: 178.25, price: 195.80, sector: "Technology" },
      { symbol: "JPM", qty: 30, avg_cost: 195.00, price: 212.40, sector: "Financial Services" },
      { symbol: "JNJ", qty: 40, avg_cost: 155.50, price: 162.20, sector: "Healthcare" },
      { symbol: "PG", qty: 35, avg_cost: 165.00, price: 172.80, sector: "Consumer Defensive" },
      { symbol: "XOM", qty: 50, avg_cost: 105.75, price: 115.30, sector: "Energy" },
      { symbol: "NEE", qty: 45, avg_cost: 72.50, price: 78.10, sector: "Utilities" },
      { symbol: "UNH", qty: 12, avg_cost: 520.00, price: 548.50, sector: "Healthcare" },
      { symbol: "CAT", qty: 20, avg_cost: 310.00, price: 335.60, sector: "Industrials" },
      { symbol: "V", qty: 18, avg_cost: 275.50, price: 292.10, sector: "Financial Services" },
      { symbol: "HD", qty: 15, avg_cost: 355.00, price: 372.40, sector: "Consumer Cyclical" },
    ],
  },
];

function fmt(n: number) {
  return n.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
}

function pct(n: number) {
  return (n >= 0 ? "+" : "") + (n * 100).toFixed(1) + "%";
}

function DemoContent() {
  const [selected, setSelected] = useState(0);
  const portfolio = DEMO_PORTFOLIOS[selected];

  const totalValue = portfolio.holdings.reduce((s, h) => s + h.qty * h.price, 0);
  const totalCost = portfolio.holdings.reduce((s, h) => s + h.qty * h.avg_cost, 0);
  const totalGain = totalValue - totalCost;
  const totalReturn = totalGain / totalCost;

  const sectors = portfolio.holdings.reduce<Record<string, number>>((acc, h) => {
    acc[h.sector] = (acc[h.sector] || 0) + h.qty * h.price;
    return acc;
  }, {});
  const topSector = Object.entries(sectors).sort((a, b) => b[1] - a[1])[0];
  const concentration = topSector ? topSector[1] / totalValue : 0;

  const handleSignup = useCallback(() => {
    trackEvent("demo_signup_clicked");
    window.location.href = "/";
  }, []);

  return (
    <div style={{ background: "var(--bg, #0e1117)", minHeight: "100vh", color: "var(--fg, #e2e8f0)", fontFamily: "system-ui, -apple-system, sans-serif" }}>
      {/* Top bar */}
      <div style={{ borderBottom: "1px solid var(--border, #1e293b)", padding: "12px 24px", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span style={{ fontWeight: 700, fontSize: "1.1rem", color: "#3388CC" }}>Dawo</span>
          <span style={{ background: "#3388CC22", color: "#3388CC", padding: "2px 8px", borderRadius: 4, fontSize: "0.75rem", fontWeight: 600 }}>DEMO</span>
        </div>
        <button onClick={handleSignup} style={{ background: "#3388CC", color: "#fff", border: "none", borderRadius: 6, padding: "8px 20px", cursor: "pointer", fontWeight: 500, fontSize: "0.9rem" }}>
          Sign up free
        </button>
      </div>

      <div style={{ maxWidth: 960, margin: "0 auto", padding: "24px 16px" }}>
        {/* Portfolio selector */}
        <div style={{ display: "flex", gap: 12, marginBottom: 24 }}>
          {DEMO_PORTFOLIOS.map((p, i) => (
            <button key={p.name} onClick={() => { setSelected(i); trackEvent("demo_portfolio_selected", { name: p.name }); }} style={{
              background: i === selected ? "#3388CC22" : "var(--card, #161b22)",
              border: i === selected ? "1px solid #3388CC" : "1px solid var(--border, #1e293b)",
              borderRadius: 8, padding: "10px 16px", cursor: "pointer", color: "var(--fg, #e2e8f0)", fontSize: "0.9rem", fontWeight: i === selected ? 600 : 400,
            }}>
              {p.emoji} {p.name}
            </button>
          ))}
        </div>

        {/* Summary cards */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 16, marginBottom: 24 }}>
          <div style={{ background: "var(--card, #161b22)", borderRadius: 8, padding: 16, border: "1px solid var(--border, #1e293b)" }}>
            <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.8rem", marginBottom: 4 }}>Portfolio Value</div>
            <div style={{ fontSize: "1.4rem", fontWeight: 600 }}>{fmt(totalValue)}</div>
          </div>
          <div style={{ background: "var(--card, #161b22)", borderRadius: 8, padding: 16, border: "1px solid var(--border, #1e293b)" }}>
            <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.8rem", marginBottom: 4 }}>Total Return</div>
            <div style={{ fontSize: "1.4rem", fontWeight: 600, color: totalGain >= 0 ? "#22c55e" : "#ef4444" }}>{pct(totalReturn)}</div>
          </div>
          <div style={{ background: "var(--card, #161b22)", borderRadius: 8, padding: 16, border: "1px solid var(--border, #1e293b)" }}>
            <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.8rem", marginBottom: 4 }}>Top Sector</div>
            <div style={{ fontSize: "1.1rem", fontWeight: 600 }}>{topSector?.[0]} ({(concentration * 100).toFixed(0)}%)</div>
          </div>
          <div style={{ background: "var(--card, #161b22)", borderRadius: 8, padding: 16, border: "1px solid var(--border, #1e293b)" }}>
            <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.8rem", marginBottom: 4 }}>Holdings</div>
            <div style={{ fontSize: "1.4rem", fontWeight: 600 }}>{portfolio.holdings.length}</div>
          </div>
        </div>

        {/* Holdings table */}
        <div style={{ background: "var(--card, #161b22)", borderRadius: 8, border: "1px solid var(--border, #1e293b)", overflow: "hidden" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.9rem" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border, #1e293b)" }}>
                {["Symbol", "Sector", "Qty", "Avg Cost", "Price", "Value", "P&L", "Weight"].map(h => (
                  <th key={h} style={{ padding: "10px 12px", textAlign: h === "Symbol" || h === "Sector" ? "left" : "right", color: "var(--muted, #8899a6)", fontWeight: 500, fontSize: "0.8rem" }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {portfolio.holdings.map(h => {
                const value = h.qty * h.price;
                const gain = (h.price - h.avg_cost) / h.avg_cost;
                const weight = value / totalValue;
                return (
                  <tr key={h.symbol} style={{ borderBottom: "1px solid var(--border, #1e293b)22" }}>
                    <td style={{ padding: "10px 12px", fontWeight: 600 }}>{h.symbol}</td>
                    <td style={{ padding: "10px 12px", color: "var(--muted, #8899a6)" }}>{h.sector}</td>
                    <td style={{ padding: "10px 12px", textAlign: "right" }}>{h.qty}</td>
                    <td style={{ padding: "10px 12px", textAlign: "right" }}>${h.avg_cost.toFixed(2)}</td>
                    <td style={{ padding: "10px 12px", textAlign: "right" }}>${h.price.toFixed(2)}</td>
                    <td style={{ padding: "10px 12px", textAlign: "right" }}>{fmt(value)}</td>
                    <td style={{ padding: "10px 12px", textAlign: "right", color: gain >= 0 ? "#22c55e" : "#ef4444" }}>{pct(gain)}</td>
                    <td style={{ padding: "10px 12px", textAlign: "right" }}>{(weight * 100).toFixed(1)}%</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Blurred features preview */}
        <div style={{ marginTop: 32, position: "relative" }}>
          <div style={{ filter: "blur(4px)", pointerEvents: "none" }}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
              <div style={{ background: "var(--card, #161b22)", borderRadius: 8, padding: 20, border: "1px solid var(--border, #1e293b)" }}>
                <div style={{ fontWeight: 600, marginBottom: 8 }}>Risk Analytics</div>
                <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.85rem" }}>Portfolio VaR (95%): -3.2% | Sharpe: 1.14 | Max Drawdown: -12.4% | Beta: 1.08</div>
              </div>
              <div style={{ background: "var(--card, #161b22)", borderRadius: 8, padding: 20, border: "1px solid var(--border, #1e293b)" }}>
                <div style={{ fontWeight: 600, marginBottom: 8 }}>AI Portfolio Review</div>
                <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.85rem" }}>Your portfolio has high sector concentration in Technology (78%). Consider diversifying into...</div>
              </div>
            </div>
          </div>
          <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <div style={{ background: "var(--card, #161b22)", border: "1px solid #3388CC", borderRadius: 12, padding: "24px 32px", textAlign: "center", boxShadow: "0 4px 24px #0008" }}>
              <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>See full portfolio intelligence</div>
              <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.85rem", marginBottom: 16 }}>Risk analytics, AI review, stock research, and more</div>
              <button onClick={handleSignup} style={{ background: "#3388CC", color: "#fff", border: "none", borderRadius: 6, padding: "10px 28px", cursor: "pointer", fontWeight: 500, fontSize: "0.95rem" }}>
                Get started free
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function DemoPage() {
  return (
    <PostHogProvider>
      <DemoContent />
    </PostHogProvider>
  );
}
