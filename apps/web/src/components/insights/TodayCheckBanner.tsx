"use client";

/**
 * The calm answer, at the top of Today.
 *
 * This customer is anxious and flooded, and the job of this screen is
 * subtraction. Its best possible outcome is **nothing** — "nothing that
 * touches your money changed" is not an empty state to apologise for or fill
 * with suggestions, it is the product working. It is also the software form
 * of the single most valuable thing an adviser does: the industry prices
 * behavioural coaching at 100-200 basis points against 14 for rebalancing,
 * and nearly all of it is stopping somebody reacting to a headline.
 *
 * Which is why the coverage line is not a footnote. An all-clear that
 * examined nothing is reassurance nobody earned, so what was checked — and
 * what could not be — is always on screen beside the verdict. A reader who
 * cannot tell "we looked and it is fine" from "we did not look" has been
 * given false comfort, and false comfort about money is worse than none.
 */

import React from "react";
import { getTodayCheck, type TodayCheck } from "@/lib/client";

export function TodayCheckBanner() {
  const [check, setCheck] = React.useState<TodayCheck | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    getTodayCheck()
      .then((res) => !cancelled && res?.ok && setCheck(res))
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, []);

  if (!check?.ok || !check.has_portfolio) return null;

  const clear = check.all_clear;
  const ran = check.checked.filter((c) => c.ran);
  const missed = check.checked.filter((c) => !c.ran);

  return (
    <section
      style={{
        border: `1px solid ${clear ? "var(--tone-good-border)" : "var(--tone-warn-border)"}`,
        background: clear ? "var(--tone-good-bg)" : "var(--tone-warn-bg)",
        borderRadius: 12, padding: "14px 16px",
        display: "grid", gap: 8, marginBottom: 14,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
        <span
          aria-hidden
          style={{
            width: 8, height: 8, borderRadius: "50%", flexShrink: 0,
            background: clear ? "var(--tone-good)" : "var(--tone-warn)",
          }}
        />
        <span
          style={{
            fontSize: "0.98rem", fontWeight: 600, lineHeight: 1.45,
            color: clear ? "var(--tone-good)" : "var(--text)",
          }}
        >
          {check.headline}
        </span>
      </div>

      {/* The coverage line. Without it an all-clear is unfalsifiable. */}
      {ran.length > 0 && (
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.55 }}>
          Checked: {ran.map((c) => c.detail).join(" ")}
        </div>
      )}

      {missed.length > 0 && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
          Not checked: {missed.map((c) => c.detail).join(" ")}
        </div>
      )}
    </section>
  );
}
