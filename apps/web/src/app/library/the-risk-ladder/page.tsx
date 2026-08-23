import type { Metadata } from "next";
import Link from "next/link";
import { FRONTIER, SHOW_DERIVED_FRONTIER_FIGURES } from "../content";
import { L, LIBRARY_DISCLOSURE } from "../styles";

export const metadata: Metadata = {
  title: "The risk ladder",
  description:
    "Why the benefit of taking more investment risk flattens well before the top of the range, and why low volatility is not the same thing as safety once inflation is counted.",
  alternates: { canonical: "/library/the-risk-ladder" },
};

export default function TheRiskLadder() {
  return (
    <main style={L.page}>
      <div style={L.wrap}>
        <Link href="/library" style={L.back}>← Research library</Link>
        <p style={L.eyebrow}>Strategic allocation</p>
        <h1 style={L.h1}>The risk ladder</h1>
        <p style={L.stand}>
          The most useful result from the strategic work is not a single recommended portfolio.
          It is the shape of the trade-off — and in particular where that trade-off stops paying.
        </p>

        <h2 style={L.h2}>Two findings that survived</h2>
        <p style={L.p}>
          <strong>The benefit of more risk flattens early.</strong> Across the tested range, the
          improvement in clearing a long-run spending target levelled off around the middle of the
          ladder, while drawdowns and the regret of a badly timed start kept rising. Beyond that
          region you are reliably buying more pain and unreliably buying more outcome.
        </p>
        <p style={L.p}>
          <strong>Low volatility is not safety.</strong> This is the one that surprises people.
          Measured over a century rather than a decade, portfolios dominated by bonds and cash
          suffered severe losses in real terms and took a very long time to recover them. A
          portfolio that barely moves in nominal terms can still quietly destroy purchasing power
          for years. Choosing the bottom of the ladder is a decision with its own risk, not an
          absence of one.
        </p>

        <h2 style={L.h2}>What it does not establish</h2>
        <p style={L.p}>
          It does not identify a correct risk level for any particular person — that depends on
          circumstances this research knows nothing about. It identifies a broad region where the
          historical trade-off was most favourable, which is a different and much weaker claim
          than a recommendation.
        </p>
        <p style={L.p}>
          The modern portion of the record also covers an unusually strong period for equities
          with mostly helpful bond behaviour. It is useful for understanding how these portfolios
          behave to hold and to trade; it is not a forecast.
        </p>

        {SHOW_DERIVED_FRONTIER_FIGURES ? (
          <>
            <h2 style={L.h2}>The measured ladder</h2>
            <div style={L.tableWrap}>
              <table style={L.table}>
                <thead>
                  <tr>
                    <th style={L.th}>Point</th>
                    <th style={{ ...L.th, textAlign: "right" }}>Return</th>
                    <th style={{ ...L.th, textAlign: "right" }}>Volatility</th>
                    <th style={{ ...L.th, textAlign: "right" }}>Max drawdown</th>
                  </tr>
                </thead>
                <tbody>
                  {FRONTIER.map((row) => (
                    <tr key={row.point}>
                      <td style={L.td}>{row.point}</td>
                      <td style={{ ...L.td, ...L.num }}>{row.ret}</td>
                      <td style={{ ...L.td, ...L.num }}>{row.vol}</td>
                      <td style={{ ...L.td, ...L.num }}>{row.drawdown}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p style={L.p}>
              Nominal, before implementation costs and before tax. Neither is a rounding detail:
              costs and tax are precisely where a paper result stops resembling what an investor
              actually keeps.
            </p>
          </>
        ) : (
          <div style={L.notice}>
            <strong>The underlying figures are held back for now.</strong> The measured ladder is
            derived from long-run academic datasets licensed for non-commercial research, and
            whether publishing statistics derived from them constitutes commercial use is an open
            question we have not yet settled. Rather than assume the answer, the numbers stay
            unpublished until the licensing position is resolved. The findings above stand on
            their own; they are our conclusions, not anyone else&rsquo;s data.
          </div>
        )}

        <footer style={L.footer}>{LIBRARY_DISCLOSURE}</footer>
      </div>
    </main>
  );
}
