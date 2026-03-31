"use client";

import { useState } from "react";

const DEMO_PORTFOLIOS = [
  {
    name: "Tech-Heavy Growth",
    description: "Concentrated in big tech — great for testing concentration warnings and sector analysis",
    emoji: "\u{1F4BB}",
    csv: `symbol,qty,avg_cost
AAPL,50,178.25
MSFT,30,380.50
NVDA,25,850.00
GOOGL,20,155.75
META,35,475.00
AMZN,15,185.50
TSM,40,165.00
AVGO,10,175.00`,
  },
  {
    name: "Diversified Blue-Chip",
    description: "Balanced across sectors — shows portfolio health and sector coverage",
    emoji: "\u{1F3AF}",
    csv: `symbol,qty,avg_cost
AAPL,25,178.25
JPM,30,195.00
JNJ,40,155.50
PG,35,165.00
XOM,50,105.75
NEE,45,72.50
UNH,12,520.00
CAT,20,310.00
V,18,275.50
HD,15,355.00`,
  },
  {
    name: "Sketchy Picks",
    description: "Meme stocks and speculative names — triggers forensic red flags and risk alerts",
    emoji: "\u{26A0}\u{FE0F}",
    csv: `symbol,qty,avg_cost
GME,200,25.50
AMC,500,8.75
RIVN,150,15.00
LCID,400,3.50
PLTR,300,22.00
SOFI,250,9.50
MARA,180,18.00
SMCI,50,45.00`,
  },
  {
    name: "ETF + Stock Mix",
    description: "ETFs plus individual stocks — tests overlap detection and risk analytics",
    emoji: "\u{1F4CA}",
    csv: `symbol,qty,avg_cost
VOO,50,480.00
QQQ,30,450.00
VTI,40,260.00
AAPL,20,178.25
MSFT,15,380.50
COST,10,750.00
LLY,8,780.00
BRK-B,12,410.00
SCHD,60,78.50
GLD,25,215.00`,
  },
];

interface DemoPortfoliosProps {
  onSelect: (csv: string, name: string) => void;
  loading?: boolean;
}

export function DemoPortfolios({ onSelect, loading }: DemoPortfoliosProps) {
  const [selected, setSelected] = useState<string | null>(null);

  return (
    <div className="demoPortfoliosGrid">
      {DEMO_PORTFOLIOS.map((p) => (
        <button
          key={p.name}
          className={`demoPortfolioCard ${selected === p.name ? "demoPortfolioActive" : ""}`}
          onClick={() => {
            setSelected(p.name);
            onSelect(p.csv, p.name);
          }}
          disabled={loading}
        >
          <span className="demoPortfolioEmoji">{p.emoji}</span>
          <span className="demoPortfolioName">{p.name}</span>
          <span className="demoPortfolioDesc">{p.description}</span>
          {selected === p.name && loading && (
            <span className="demoPortfolioLoading">Importing...</span>
          )}
        </button>
      ))}
    </div>
  );
}
