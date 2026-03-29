"use client";

import { useState, useCallback } from "react";

type Props = {
  onSearch: (query: string) => Promise<any>;
  onOpenResearch: (symbol: string) => void;
};

export function ScreenerModule({ onSearch, onOpenResearch }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<any[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSearch = useCallback(async () => {
    if (!query.trim() || loading) return;
    setLoading(true);
    setError(null);
    try {
      const data = await onSearch(query.trim());
      setResults(data?.results || data?.matches || []);
    } catch (e: any) {
      setError(e.message || "Search failed");
    } finally {
      setLoading(false);
    }
  }, [query, loading, onSearch]);

  return (
    <div className="screenerModule">
      <div className="screenerInput">
        <input
          type="text"
          className="screenerField"
          placeholder="e.g. high-growth tech stocks with PE under 25"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleSearch()}
        />
        <button className="screenerBtn" onClick={handleSearch} disabled={loading || !query.trim()}>
          {loading ? "..." : "Screen"}
        </button>
      </div>

      {error && <p className="screenerError">{error}</p>}

      {results && results.length === 0 && (
        <p className="wbModuleEmpty">No stocks matched your criteria.</p>
      )}

      {results && results.length > 0 && (
        <div className="screenerResults">
          <div className="screenerTableHeader">
            <span className="screenerColSymbol">Symbol</span>
            <span className="screenerCol">Sector</span>
            <span className="screenerCol">PE</span>
            <span className="screenerCol">Growth</span>
            <span className="screenerCol">Quality</span>
          </div>
          {results.slice(0, 15).map((r: any) => (
            <div
              key={r.symbol}
              className="screenerRow"
              onClick={() => onOpenResearch(r.symbol)}
            >
              <span className="screenerColSymbol">
                <strong>{r.symbol}</strong>
                <span className="screenerIndustry">{r.industry || ""}</span>
              </span>
              <span className="screenerCol">{r.sector?.split(" ")[0] || "—"}</span>
              <span className="screenerCol">{r.pe_fwd ? r.pe_fwd.toFixed(1) : "—"}</span>
              <span className="screenerCol">{r.score_growth ? (r.score_growth * 100).toFixed(0) : "—"}</span>
              <span className="screenerCol">{r.score_quality ? (r.score_quality * 100).toFixed(0) : "—"}</span>
            </div>
          ))}
          <p className="screenerFooter">{results.length} matches · Click any stock to see research</p>
        </div>
      )}
    </div>
  );
}
