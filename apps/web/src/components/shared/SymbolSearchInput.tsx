"use client";

/**
 * SymbolSearchInput — debounced ticker type-ahead.
 *
 * User types a string (ticker prefix or company name); we hit
 * /engines/symbols/search with a 200ms debounce and show a dropdown
 * of candidates. Clicking a candidate fires `onSelect(canonical)`
 * with the canonical ticker. Hitting Enter with no selection picks
 * the top candidate.
 *
 * Prevents the "APPLE" / "ENOVIX" class of bug at the input boundary
 * — bad strings get visibly redirected to a real ticker before any
 * write hits the backend.
 *
 * Props are deliberately minimal so this can be dropped into watchlist
 * add, holding manual entry, research search, etc. without ceremony.
 */

import React, { useEffect, useRef, useState } from "react";
import { searchSymbols } from "@/lib/client";
import type { SymbolCandidate } from "@/lib/types";
import { rankSymbolCandidates } from "@/lib/symbolRanking";

type Props = {
  placeholder?: string;
  /** Called with the canonical ticker the user picked. */
  onSelect: (ticker: string, candidate?: SymbolCandidate) => void;
  /** Optional disabled state (e.g. while a write is in flight). */
  disabled?: boolean;
  /** Show the dropdown inline (default) or as an absolutely-positioned overlay. */
  variant?: "inline" | "overlay";
  autoFocus?: boolean;
};

const TIER_LABEL: Record<number, string> = {
  1: "exact",
  2: "match",
  3: "match",
  4: "fuzzy",
};

const TIER_COLOR: Record<number, string> = {
  1: "#4ade80",
  2: "#22d3ee",
  3: "var(--muted)",
  4: "var(--muted)",
};

export function SymbolSearchInput({
  placeholder = "Search ticker or company…",
  onSelect,
  disabled = false,
  variant = "inline",
  autoFocus = false,
}: Props) {
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<SymbolCandidate[]>([]);
  const [highlighted, setHighlighted] = useState(0);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Debounced fetch.
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (!query.trim()) {
      setCandidates([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    debounceRef.current = setTimeout(() => {
      searchSymbols(query, 8)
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

  // Click-outside dismiss.
  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  function pick(c: SymbolCandidate) {
    onSelect(c.ticker, c);
    setQuery("");
    setCandidates([]);
    setOpen(false);
    inputRef.current?.blur();
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!candidates.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlighted((h) => Math.min(h + 1, candidates.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlighted((h) => Math.max(h - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const c = candidates[highlighted];
      if (c) pick(c);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  return (
    <div ref={wrapRef} style={{ position: "relative", width: "100%" }}>
      <input
        ref={inputRef}
        type="text"
        value={query}
        placeholder={placeholder}
        disabled={disabled}
        autoFocus={autoFocus}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
        autoComplete="off"
        spellCheck={false}
        aria-label="Search ticker"
        aria-expanded={open && candidates.length > 0}
        aria-haspopup="listbox"
        style={{
          width: "100%",
          padding: "8px 12px",
          height: 36,
          lineHeight: "20px",
          boxSizing: "border-box",
          fontSize: "0.88rem",
          color: "var(--text)",
          background: "var(--bg-inset)",
          border: "1px solid var(--border, rgba(255,255,255,0.10))",
          borderRadius: 8,
          fontFamily: "inherit",
          outlineOffset: 2,
        }}
      />
      {open && (loading || candidates.length > 0) && (
        <div
          role="listbox"
          style={{
            position: variant === "overlay" ? "absolute" : "relative",
            top: variant === "overlay" ? "calc(100% + 4px)" : undefined,
            left: 0,
            right: 0,
            zIndex: 50,
            marginTop: variant === "inline" ? 4 : 0,
            background: "var(--card, #16181c)",
            border: "1px solid var(--border, rgba(255,255,255,0.10))",
            borderRadius: 8,
            overflow: "hidden",
            boxShadow: variant === "overlay" ? "0 8px 24px rgba(0,0,0,0.4)" : "none",
          }}
        >
          {loading && candidates.length === 0 && (
            <div
              style={{
                padding: "10px 12px",
                fontSize: "0.78rem",
                color: "var(--muted)",
                fontStyle: "italic",
              }}
            >
              Searching…
            </div>
          )}
          {candidates.map((c, i) => {
            const isHi = i === highlighted;
            return (
              <button
                key={c.ticker + i}
                type="button"
                role="option"
                aria-selected={isHi}
                onMouseDown={(e) => {
                  e.preventDefault(); // keep focus on input
                  pick(c);
                }}
                onMouseEnter={() => setHighlighted(i)}
                style={{
                  width: "100%",
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  padding: "8px 12px",
                  minHeight: 44,
                  background: isHi ? "rgba(26,143,212,0.10)" : "transparent",
                  border: "none",
                  borderBottom: "1px solid var(--border)",
                  cursor: "pointer",
                  textAlign: "left",
                  fontFamily: "inherit",
                  color: "var(--text)",
                }}
              >
                <span
                  style={{
                    fontSize: "0.84rem",
                    fontWeight: 700,
                    minWidth: 60,
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {c.ticker}
                </span>
                <span
                  style={{
                    flex: 1,
                    fontSize: "0.78rem",
                    color: "var(--muted)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {c.name}
                </span>
                <span
                  style={{
                    fontSize: "0.62rem",
                    fontWeight: 600,
                    letterSpacing: "0.06em",
                    textTransform: "uppercase",
                    color: TIER_COLOR[c.match_tier] || "var(--muted)",
                    flexShrink: 0,
                  }}
                >
                  {TIER_LABEL[c.match_tier] || ""}
                </span>
              </button>
            );
          })}
          {!loading && candidates.length === 0 && query.trim() && (
            <div
              style={{
                padding: "10px 12px",
                fontSize: "0.78rem",
                color: "var(--muted)",
                fontStyle: "italic",
              }}
            >
              No matches for "{query}".
            </div>
          )}
        </div>
      )}
    </div>
  );
}
