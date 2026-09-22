"use client";

/**
 * ResearchSearchBar — hybrid ticker lookup + natural-language candidate filter.
 *
 * One input, two behaviors:
 *  - Single ticker / company name → symbol type-ahead (as before) → opens
 *    research on select (onSelectSymbol).
 *  - A natural-language phrase ("large-cap quality value, P/E under 18") →
 *    runs the candidate filter (nlScreen) and hands results to the parent
 *    (onScreenResults), which renders them inline.
 *
 * The dropdown always shows ticker candidates; when the text reads as a
 * filter it also shows a "⏎ Filter for: …" action at the top, so the user
 * can pick either path explicitly. Enter routes to whichever the text
 * looks like (filter phrase → filter; otherwise top ticker candidate).
 */

import React, { useEffect, useRef, useState } from "react";
import { searchSymbols, nlScreen } from "@/lib/client";
import type { SymbolCandidate } from "@/lib/types";
import { ScrollHint } from "@/components/shared/ScrollHint";
import { rankSymbolCandidates } from "@/lib/symbolRanking";

export type NlScreenResult = {
  ok: boolean;
  type?: string;
  query?: string;
  filters_applied?: { field: string; operator: string; value: unknown }[];
  results?: any[];
  total_matches?: number;
  error?: string;
};

type Props = {
  onSelectSymbol: (ticker: string) => void;
  onScreenResults: (result: NlScreenResult | null) => void;
  onScreenLoading: (loading: boolean) => void;
  placeholder?: string;
  /** Optional one-click candidate filters rendered as chips below the input. */
  presets?: { label: string; query: string }[];
};

type SymbolPreview = {
  ticker: string;
  name?: string | null;
  exchange?: string | null;
  source: "typed" | "lookup";
};

// Heuristic: does this text read as a screen (vs a ticker/company lookup)?
// Single token → never a screen (ticker or one-word name). Multi-word →
// screen only if it carries criteria signals; this lets real company names
// ("Bank of America", "Taiwan Semiconductor") still resolve via type-ahead.
const SCREEN_SIGNAL = /\b(under|over|above|below|less than|greater than|at least|cap|yield|growth|value|quality|momentum|dividend|p\/?e|peg|roic|margin|sector|stocks?|screen|find|garp|large[- ]?cap|mid[- ]?cap|small[- ]?cap|defensive|reasonable|cheap|undervalued)\b|[<>%$]/i;

export function looksLikeScreen(q: string): boolean {
  const s = q.trim();
  if (!s || !/\s/.test(s)) return false; // single token → lookup
  return SCREEN_SIGNAL.test(s);
}

export function ResearchSearchBar({
  onSelectSymbol,
  onScreenResults,
  onScreenLoading,
  placeholder = "Research a ticker, or test a candidate filter — e.g. \"large-cap quality value, P/E under 18\"",
  presets,
}: Props) {
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<SymbolCandidate[]>([]);
  const [highlighted, setHighlighted] = useState(0);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [screening, setScreening] = useState(false);
  const [preview, setPreview] = useState<SymbolPreview | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reqIdRef = useRef(0);

  const isScreen = looksLikeScreen(query);

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (!query.trim()) {
      setCandidates([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    debounceRef.current = setTimeout(() => {
      searchSymbols(query, 6)
        .then((res) => {
          setCandidates(rankSymbolCandidates(query, res.candidates));
          setHighlighted(0);
        })
        .catch(() => setCandidates([]))
        .finally(() => setLoading(false));
    }, 200);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query]);

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  function previewSymbol(candidate: SymbolCandidate | string) {
    const ticker = typeof candidate === "string" ? candidate : candidate.ticker;
    const sym = (ticker || "").trim().toUpperCase();
    if (!sym) return;
    setPreview(typeof candidate === "string"
      ? { ticker: sym, source: "typed" }
      : { ticker: sym, name: candidate.name, exchange: candidate.exchange, source: "lookup" });
    setQuery(sym);
    setCandidates([]);
    setOpen(false);
    inputRef.current?.blur();
  }

  function openPreviewSymbol() {
    if (!preview?.ticker) return;
    onSelectSymbol(preview.ticker);
    setPreview(null);
    setQuery("");
    setCandidates([]);
    setOpen(false);
  }

  async function runScreen(qOverride?: string) {
    const q = (qOverride ?? query).trim();
    if (!q || screening) return;
    if (qOverride) setQuery(qOverride); // reflect the preset in the input
    setOpen(false);
    setPreview(null);
    setScreening(true);
    onScreenLoading(true);
    onScreenResults(null);
    const myReq = ++reqIdRef.current;
    try {
      const res = await nlScreen(q);
      if (myReq === reqIdRef.current) onScreenResults(res as NlScreenResult);
    } catch (e: any) {
      if (myReq === reqIdRef.current) {
        onScreenResults({ ok: false, error: e?.message || "Screen failed", query: q });
      }
    } finally {
      if (myReq === reqIdRef.current) {
        setScreening(false);
        onScreenLoading(false);
      }
    }
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      if (isScreen) {
        runScreen();
      } else if (candidates.length) {
        previewSymbol(candidates[highlighted] || candidates[0]);
      } else if (query.trim()) {
        // No candidates but a plausible single token → treat as ticker.
        previewSymbol(query.trim().toUpperCase());
      }
      return;
    }
    if (!candidates.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlighted((h) => Math.min(h + 1, candidates.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlighted((h) => Math.max(h - 1, 0));
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  const showDropdown = open && (loading || candidates.length > 0 || isScreen);

  return (
    <div ref={wrapRef} style={{ position: "relative", width: "100%" }}>
      <input
        ref={inputRef}
        type="text"
        value={query}
        placeholder={placeholder}
        disabled={screening}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
          if (preview && e.target.value.trim().toUpperCase() !== preview.ticker) setPreview(null);
        }}
        onKeyDown={onKeyDown}
        autoComplete="off"
        spellCheck={false}
        aria-label="Research or filter candidates"
        style={{
          width: "100%", padding: "8px 12px", height: 36, lineHeight: "20px",
          boxSizing: "border-box", fontSize: "0.88rem", color: "var(--text)",
          background: "var(--bg-inset)",
          border: "1px solid var(--border, rgba(255,255,255,0.10))",
          borderRadius: 8, fontFamily: "inherit", outlineOffset: 2,
        }}
      />
      {showDropdown && (
        <div
          role="listbox"
          style={{
            position: "absolute", top: "calc(100% + 4px)", left: 0, right: 0, zIndex: 50,
            background: "var(--card, #16181c)",
            border: "1px solid var(--border, rgba(255,255,255,0.10))",
            borderRadius: 8, overflow: "hidden", boxShadow: "0 8px 24px rgba(0,0,0,0.4)",
          }}
        >
          {isScreen && (
            <button
              type="button"
              onMouseDown={(e) => { e.preventDefault(); runScreen(); }}
              style={{
                width: "100%", display: "flex", alignItems: "center", gap: 10,
                padding: "10px 12px", minHeight: 44, background: "rgba(26,143,212,0.10)",
                border: "none", borderBottom: "1px solid var(--border)",
                cursor: "pointer", textAlign: "left", fontFamily: "inherit", color: "var(--text)",
              }}
            >
              <span style={{ fontSize: "0.9rem" }}>⏎</span>
              <span style={{ flex: 1, fontSize: "0.82rem" }}>
                Filter for: <strong>{query.trim()}</strong>
              </span>
              <span style={{ fontSize: "0.62rem", fontWeight: 600, letterSpacing: "0.06em",
                textTransform: "uppercase", color: "var(--accent, #1A8FD4)" }}>
                Filter
              </span>
            </button>
          )}
          {loading && candidates.length === 0 && !isScreen && (
            <div style={{ padding: "10px 12px", fontSize: "0.78rem", color: "var(--muted)", fontStyle: "italic" }}>
              Searching…
            </div>
          )}
          {candidates.map((c, i) => {
            const isHi = !isScreen && i === highlighted;
            return (
              <button
                key={c.ticker + i}
                type="button"
                role="option"
                aria-selected={isHi}
                onMouseDown={(e) => { e.preventDefault(); previewSymbol(c); }}
                onMouseEnter={() => setHighlighted(i)}
                style={{
                  width: "100%", display: "flex", alignItems: "center", gap: 10,
                  padding: "8px 12px", minHeight: 44,
                  background: isHi ? "rgba(26,143,212,0.10)" : "transparent",
                  border: "none", borderBottom: "1px solid var(--border)",
                  cursor: "pointer", textAlign: "left", fontFamily: "inherit", color: "var(--text)",
                }}
              >
                <span style={{ fontSize: "0.84rem", fontWeight: 700, minWidth: 60, fontVariantNumeric: "tabular-nums" }}>
                  {c.ticker}
                </span>
                <span style={{ flex: 1, fontSize: "0.78rem", color: "var(--muted)", overflow: "hidden",
                  textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {c.name}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {preview && (
        <div className="researchSearchPreview" role="status" aria-live="polite">
          <div className="researchSearchPreviewMain">
            <span className="researchSearchPreviewEyebrow">Cheap lookup · no full run yet</span>
            <div className="researchSearchPreviewTitle">
              <span className="rd-num">{preview.ticker}</span>
              {preview.name && <span>{preview.name}</span>}
            </div>
            <p>
              Open the existing read if Dawo already has one, or start the full analyst pipeline only when you are ready.
            </p>
          </div>
          <div className="researchSearchPreviewActions">
            <button type="button" onClick={() => setPreview(null)}>
              Keep browsing
            </button>
            <button type="button" className="researchSearchPreviewPrimary" onClick={openPreviewSymbol}>
              Open full read →
            </button>
          </div>
        </div>
      )}

      {/* Preset one-click filters. On mobile the chip row scrolls horizontally;
          ScrollHint fades the right edge so it's clear more presets sit offscreen
          (mobile review). On desktop the inner row flex-wraps → no overflow → no
          fade. */}
      {presets && presets.length > 0 && (
        <ScrollHint fadeColor="var(--card)" style={{ marginTop: 8 }}>
        <div className="screenerPresetRow">
          {presets.map((p) => (
            <button
              key={p.label}
              type="button"
              disabled={screening}
              title={p.query}
              onClick={() => runScreen(p.query)}
              style={{
                fontSize: "0.72rem", fontWeight: 500, color: "var(--text)",
                background: "var(--bg-inset)",
                border: "1px solid var(--border, rgba(255,255,255,0.10))",
                borderRadius: 14, padding: "4px 11px",
                cursor: screening ? "default" : "pointer",
                opacity: screening ? 0.5 : 1, whiteSpace: "nowrap",
              }}
            >
              {p.label}
            </button>
          ))}
        </div>
        </ScrollHint>
      )}
    </div>
  );
}
