/**
 * /connect — the documentation page both directory listings point to
 * (connector plan, phase 5). What the connector does, how to connect from
 * Claude and ChatGPT, every tool with what it returns, what it can never do,
 * and how to end it. Server-rendered, no data.
 */
import { LandingNav } from "@/components/landing/LandingNav";
import { CONNECTOR } from "@/lib/trust";

const TOOLS: { name: string; title: string; does: string; ask: string }[] = [
  { name: "get_read", title: "Get the read on a name", does: "For each driver the company reports: the last print with its date, the driver's own trend, the rate today's price needs it to run at, and where the evidence in filings and calls leans, with sources.", ask: "What does NVDA's price need from its drivers?" },
  { name: "reprice", title: "Reprice on your own rates", does: "The model price at the rates you believe for one or more drivers, the rest at trend, against today's spot. A growth rate is the first-year rate.", ask: "Reprice NVDA with data-center growth at 30%." },
  { name: "list_holdings", title: "List your holdings", does: "Your holdings with weights, and for each whether a read exists and whether you have recorded a view.", ask: "Which of my holdings have no view yet?" },
  { name: "true_exposure", title: "True exposure to the largest company", does: "Your largest single company as a share of the portfolio, counting unvested grants and what your funds hold of it.", ask: "How concentrated am I, really?" },
  { name: "price_a_cut", title: "Price cutting a name to a weight", does: "What reducing one holding to a share of the portfolio would cost: which lots, the realised gain, the estimated tax, in the order with the least tax. The figure, never an instruction.", ask: "What would cutting NVDA to 10% cost me?" },
  { name: "get_watches", title: "Get the watches on a name", does: "The conditions being watched on a name, each with its last print, its source and whether it has fired.", ask: "What would change the picture on NVDA?" },
  { name: "get_ledger", title: "Get the read ledger", does: "Dawo's public ledger: for each past read and driver, the rate the price needed, what the company printed next, and whether the stock moved as if that driver mattered.", ask: "How have Dawo's reads on NVDA held up?" },
  { name: "record_view", title: "Record your view on a name", does: "Your own stance (hold, add, trim, exit), your reason in your words, and what would change your mind. With a driver and a rate, Dawo watches that print and tells you when it crosses. The one tool that writes; the assistant asks before it runs.", ask: "Record that I hold NVDA because the data-center print stayed above what the price needs; revisit if the next print is under 24%." },
];

export default function ConnectPage() {
  const h2: React.CSSProperties = { fontSize: "1.25rem", margin: "36px 0 8px", letterSpacing: "-0.01em" };
  const p: React.CSSProperties = { margin: "0 0 10px", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "70ch" };
  const code: React.CSSProperties = { fontFamily: "ui-monospace, monospace", fontSize: "0.85em", background: "var(--card2)", padding: "1px 5px", borderRadius: 4 };
  const th: React.CSSProperties = { textAlign: "left", fontSize: "0.62rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700, padding: "8px 10px", borderBottom: "1px solid var(--border)" };
  const td: React.CSSProperties = { padding: "9px 10px", borderBottom: "1px solid var(--border-soft)", fontSize: "0.86rem", verticalAlign: "top", color: "var(--text-2)" };
  return (
    <div className="landing">
      <LandingNav current="home" />
      <main style={{ maxWidth: 980, margin: "0 auto", padding: "40px 24px 64px" }}>
        <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 700 }}>Connector</div>
        <h1 style={{ fontSize: "1.9rem", lineHeight: 1.15, margin: "6px 0 10px", letterSpacing: "-0.02em" }}>Use Dawo from Claude or ChatGPT</h1>
        <p style={p}>
          Dawo is the desk over the stocks you own: what each price needs from the drivers the company reports, what a change would
          cost, and the view you write down. The connector puts that inside the assistant you already use. Every figure comes with
          its date and its source; nothing is executed and nothing is recommended. The view is yours to write, and Dawo keeps the record.
        </p>

        <h2 style={h2}>Connect</h2>
        <p style={p}><b>Claude.</b> Settings, Connectors, Add custom connector. Server URL <span style={code}>https://mcp.dawo.ai/mcp</span>. Choose Sign in now. You will land on Dawo&apos;s consent screen; sign in to Dawo if asked, then Allow. Set the read-only tools to Always allow and leave the one write, Record your view, on Needs approval.</p>
        <p style={p}><b>ChatGPT.</b> Settings, Apps and Connectors, add an app with the same server URL and OAuth. The same consent screen follows.</p>
        <p style={p}>You need a Dawo account with holdings in it, imported by CSV or screenshot or connected read-only through a broker. A name gets its read on first open, so a name you have never looked at answers &quot;no read yet&quot; the first time.</p>

        <h2 style={h2}>The tools</h2>
        <div style={{ overflowX: "auto" }}>
          <table style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead><tr><th style={th}>Tool</th><th style={th}>Returns</th><th style={th}>Ask, for example</th></tr></thead>
            <tbody>
              {TOOLS.map((t) => (
                <tr key={t.name}>
                  <td style={td}><b style={{ color: "var(--text)" }}>{t.title}</b><div style={{ ...code, display: "inline-block", marginTop: 4 }}>{t.name}</div></td>
                  <td style={td}>{t.does}</td>
                  <td style={{ ...td, fontStyle: "italic" }}>&ldquo;{t.ask}&rdquo;</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <h2 style={h2}>What it can never do</h2>
        <ul style={{ ...p, paddingLeft: 20 }}>{CONNECTOR.never.map((t) => <li key={t}>{t}</li>)}</ul>
        <p style={p}>Ask it to buy, sell or move money and it says so in a sentence and shows the figure that matters instead. Ask which stock to buy and it declines and shows your own book through Dawo&apos;s figures.</p>

        <h2 style={h2}>What is shared, and with whom</h2>
        <ul style={{ ...p, paddingLeft: 20 }}>{CONNECTOR.shares.map((t) => <li key={t}>{t}</li>)}</ul>
        <p style={p}>{CONNECTOR.where}</p>

        <h2 style={h2}>Ending the connection</h2>
        <p style={p}>{CONNECTOR.revoke}</p>

        <h2 style={h2}>How a read is made, and how it is scored</h2>
        <p style={p}>
          The method is on the <a href="/methodology" style={{ color: "var(--accent-text)" }}>methodology page</a>: company-reported drivers, every figure a dated print
          from a filing, no model writing a number, a person reviewing each structure. Every read is sealed on the day and scored by the company&apos;s next print on{" "}
          <a href="/ledger" style={{ color: "var(--accent-text)" }}>the ledger</a>. The full terms are in the <a href="/privacy" style={{ color: "var(--accent-text)" }}>privacy policy</a>.
        </p>
        <p style={{ ...p, fontSize: "0.8rem", color: "var(--muted)" }}>Dawo Software, the Netherlands. Support: contact@example.com. Research, not advice.</p>
      </main>
    </div>
  );
}
