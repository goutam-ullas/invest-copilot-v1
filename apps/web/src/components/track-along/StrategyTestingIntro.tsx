"use client";

/**
 * The opening of the Strategy Testing section: what the track is, and where
 * it stands. Lifted out of TrackAlongVerifiability so the *evidence* — the
 * sealed ledgers and digests — can sit after the approach and the results
 * rather than in front of them. A reader met the fingerprinting machinery
 * three sections before learning what was being fingerprinted or why.
 */

const card: React.CSSProperties = {
  background: "var(--card)", border: "1px solid var(--border)",
  borderRadius: 12, padding: "18px 20px",
};
const h2: React.CSSProperties = {
  fontSize: "1.1rem", fontWeight: 700, margin: "0 0 6px", color: "var(--text)",
};
const sub: React.CSSProperties = {
  fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.6, margin: 0,
};

export function StrategyTestingIntro() {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 20, marginBottom: 32 }}>
      <div>
      <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>Testing strategies in public</h2>
      <p style={{ ...sub, fontSize: "0.9rem" }}>
        Separately from the company-by-company research above, Dawo tests whole
        investment strategies — rules for what to hold and when. This section is the
        record of that work, published as it happens rather than after the fact.
      </p>
      <p style={{ ...sub, fontSize: "0.9rem", marginTop: 10 }}>
        The method is simple and deliberately awkward for us: every set of positions is
        written down, fingerprinted and timestamped <em>before</em> anyone can know how it
        performed. That makes it impossible to quietly drop the tests that went badly,
        which is the usual way published track records flatter themselves. No real money
        is involved.
      </p>
      <p style={{ ...sub, fontSize: "0.86rem", marginTop: 10, color: "var(--muted)" }}>
        Two words recur below. A <strong>strategy</strong> is one set of rules — say,
        &ldquo;hold the cheapest quality companies&rdquo;. The <strong>combined
        portfolio</strong> is what you get from running several together, which is the
        thing actually being measured. Nothing here is investable today.
      </p>
      </div>

      <div style={{ ...card, borderLeft: "3px solid var(--accent)" }}>
      <h2 style={h2}>Where this stands</h2>
      <p style={{ ...sub, marginTop: 6 }}>
        <strong style={{ color: "var(--text)" }}>Nothing has finished yet.</strong> Every
        forward test needs a year to run and the first ones settle in 2027, so there is no
        live performance to report and none is claimed anywhere below.
      </p>
      <p style={{ ...sub, marginTop: 10 }}>
        <strong style={{ color: "var(--text)" }}>The backtests below are deliberately
        conservative.</strong> They assume real trading costs, exclude positions that could
        not actually have been traded, and only assume a short where the shares could really
        have been borrowed. Measured that way most strategies do not clear the bar, and the
        ones that do clear it by less than a backtest usually suggests.
      </p>
      </div>
    </section>
  );
}
