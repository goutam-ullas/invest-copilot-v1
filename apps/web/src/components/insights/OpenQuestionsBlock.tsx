"use client";

/**
 * OpenQuestionsBlock — the passive "reason to return" (ACC M1.B).
 *
 * A read-only list of the user's *open questions*: held positions with no
 * fresh authored conviction, biggest-first. The infinite pool of "what do I
 * do about what I own?" made FINITE + personal — a daily reason to come back
 * that is NOT a price-check.
 *
 * IMPORTANT — this is a passive LIST, NOT a notification. No push, no badge,
 * no streak, no alert. It reads GET /engines/thesis/open-questions and renders
 * the top few; one tap opens that symbol's Brief, where the user can record
 * what they believe. Research, not advice: the user authors the call; Dawo
 * keeps the record. Renders a calm "all caught up" line when there are none,
 * and nothing at all while loading or on failure (never disrupts Today).
 */

import { useEffect, useState } from "react";
import { getOpenQuestions } from "@/lib/client";
import type { OpenQuestionPosition } from "@/lib/types";
import { useFormat } from "@/lib/useFormat";

const MAX_SHOWN = 5;

export function OpenQuestionsBlock({
  onOpenSymbol,
}: {
  /** Open a symbol's Brief (same callback Today uses for everything else). */
  onOpenSymbol: (symbol: string) => void;
}) {
  const { fmtCC } = useFormat();
  const [open, setOpen] = useState<OpenQuestionPosition[] | null>(null);
  const [heldCount, setHeldCount] = useState<number>(0);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    getOpenQuestions()
      .then((res) => {
        if (!alive) return;
        if (res?.ok) {
          setOpen(Array.isArray(res.open) ? res.open : []);
          setHeldCount(typeof res.held_count === "number" ? res.held_count : 0);
        } else {
          setOpen([]);
        }
      })
      .catch(() => {
        if (alive) setOpen([]);
      })
      .finally(() => {
        if (alive) setLoaded(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  // Stay invisible until the fetch resolves (no layout flash on Today).
  if (!loaded || open === null) return null;

  const total = open.length;

  // All caught up — a calm, positive line (only worth showing if they actually
  // hold something; an empty portfolio has no open questions to celebrate).
  if (total === 0) {
    if (heldCount === 0) return null;
    return (
      <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            fontSize: "0.8rem",
            color: "var(--text-2)",
          }}
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="var(--tone-good)"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden
          >
            <polyline points="20 6 9 17 4 12" />
          </svg>
          You&apos;ve recorded a view on every holding. Dawo will tell you if the facts change.
        </div>
      </div>
    );
  }

  const shown = open.slice(0, MAX_SHOWN);

  return (
    <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
      <div className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 4 }}>
        Open questions
      </div>

      <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.4 }}>
        {total === 1
          ? "1 of your holdings has an open question"
          : `${total} of your holdings have an open question`}
      </div>
      <div style={{ fontSize: "0.76rem", color: "var(--muted)", marginTop: 2, lineHeight: 1.5 }}>
        You own these but haven&apos;t recorded what you believe. One click to weigh in.
      </div>

      <div style={{ display: "flex", flexDirection: "column", marginTop: 10 }}>
        {shown.map((p) => {
          const weight =
            typeof p.weight_pct === "number" && Number.isFinite(p.weight_pct)
              ? `${p.weight_pct.toFixed(1)}% of portfolio`
              : typeof p.mkt_value === "number" && Number.isFinite(p.mkt_value)
                ? fmtCC(p.mkt_value)
                : null;
          return (
            <button
              key={p.symbol}
              type="button"
              onClick={() => onOpenSymbol(p.symbol)}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                width: "100%",
                textAlign: "left",
                background: "none",
                border: "none",
                borderBottom: "1px solid var(--border-soft, var(--border))",
                padding: "9px 2px",
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              <span
                className="rd-num"
                style={{ fontSize: "0.86rem", fontWeight: 700, color: "var(--text)", minWidth: 56 }}
              >
                {p.symbol}
              </span>
              {weight && (
                <span style={{ fontSize: "0.76rem", color: "var(--text-2)" }}>{weight}</span>
              )}
              <span
                style={{
                  marginLeft: "auto",
                  fontSize: "0.76rem",
                  fontWeight: 600,
                  color: "var(--accent-text, var(--accent))",
                }}
              >
                Weigh in ›
              </span>
            </button>
          );
        })}
      </div>

      {total > MAX_SHOWN && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 8 }}>
          + {total - MAX_SHOWN} more in your portfolio.
        </div>
      )}
    </div>
  );
}
