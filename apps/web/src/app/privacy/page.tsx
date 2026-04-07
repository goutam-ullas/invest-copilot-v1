// apps/web/src/app/privacy/page.tsx
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Privacy Policy",
  description: "Privacy Policy for Dawo. Learn how we handle your portfolio data, AI processing, and account security.",
  alternates: { canonical: "/privacy" },
};

const EFFECTIVE_DATE = "February 25, 2026";
const CONTACT_EMAIL = "contact@example.com";

export default function PrivacyPage() {
  return (
    <main className="legalPage">
      <nav className="legalNav">
        <a href="/" className="legalNavBrand">Dawo</a>
        <div className="legalNavLinks">
          <a href="/#sample" className="legalNavLink">Sample</a>
          <a href="/#pricing" className="legalNavLink">Pricing</a>
          <a href="/login" className="legalNavLink">Sign in</a>
          <a href="/login" className="legalNavCta">Get started</a>
        </div>
      </nav>

      <h1 className="legalTitle">Privacy Policy</h1>
      <p className="legalDate">Effective date: {EFFECTIVE_DATE}</p>

      <Section title="1. Who we are">
        <p>
          Dawo ("we", "us", or "our") is an AI-powered investment analysis platform. This Privacy Policy
          explains how we collect, use, store, and share information about you when you use Dawo.
        </p>
        <p>
          For privacy questions, contact us at <a href={`mailto:${CONTACT_EMAIL}`} className="legalLink">{CONTACT_EMAIL}</a>.
        </p>
      </Section>

      <Section title="2. Information we collect">
        <h3 style={h3Style}>Account information</h3>
        <p>
          When you create an account we collect your email address and, if you sign in through a third-party
          provider (Google or Apple), a profile identifier from that provider. We do not store your
          password — authentication is managed by Supabase.
        </p>

        <h3 style={h3Style}>Portfolio data</h3>
        <p>
          We store portfolio data you provide: position snapshots (ticker, quantity, average cost, market
          value), transaction lots (symbol, action, quantity, price, date), and any CSV files you upload.
          This data is scoped to your user account and never shared with other users.
        </p>

        <h3 style={h3Style}>Broker connection data</h3>
        <p>
          If you connect a brokerage account via Plaid or Schwab OAuth, we store encrypted OAuth access and
          refresh tokens, account identifiers, institution names, and synced positions and transactions.
          Tokens are encrypted at rest using AES-128-CBC (Fernet). We do not store your broker login
          credentials.
        </p>

        <h3 style={h3Style}>Usage and log data</h3>
        <p>
          We collect standard server logs including IP addresses, request paths, HTTP status codes, and
          timestamps. These are used for security monitoring, debugging, and abuse prevention. Logs are
          retained for 30 days.
        </p>
      </Section>

      <Section title="3. Legal basis for processing (GDPR)">
        <p>We process your data under the following legal bases as defined by Article 6 of the GDPR:</p>
        <ul style={ulStyle}>
          <li><strong>Contract performance (Art. 6(1)(b))</strong> — Processing necessary to provide the Dawo service you signed up for, including portfolio analysis, AI chat, and strategy recommendations.</li>
          <li><strong>Legitimate interest (Art. 6(1)(f))</strong> — Security monitoring, fraud prevention, service improvement through anonymized usage analytics.</li>
          <li><strong>Consent (Art. 6(1)(a))</strong> — Marketing communications, optional data sharing, and any processing beyond core service delivery.</li>
        </ul>
        <h3 style={h3Style}>International data transfers</h3>
        <p>
          Your data may be transferred to and processed in the United States by our sub-processors
          (Supabase, Neon, OpenAI, Anthropic). These transfers are protected by Standard Contractual
          Clauses (SCCs) approved by the European Commission, or equivalent safeguards under UK GDPR.
        </p>
      </Section>

      <Section title="4. How we use your information">
        <ul style={ulStyle}>
          <li><strong>Provide the service</strong> — display your portfolio, compute performance metrics, and generate AI-powered analysis.</li>
          <li><strong>Sync broker data</strong> — fetch positions and transactions from connected brokers on your behalf.</li>
          <li><strong>Improve accuracy</strong> — use aggregate, anonymized usage patterns to improve screener models and AI prompts. We do not train AI models on your personal portfolio data.</li>
          <li><strong>Security</strong> — detect and prevent unauthorized access or abuse.</li>
          <li><strong>Communication</strong> — send transactional emails (password reset, email confirmation) via Supabase. We do not send marketing email without your explicit consent.</li>
        </ul>
      </Section>

      <Section title="4. Third-party services">
        <p>We rely on the following sub-processors to operate the service:</p>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14, marginTop: 8 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border)" }}>
              <th style={thStyle}>Service</th>
              <th style={thStyle}>Purpose</th>
              <th style={thStyle}>Data shared</th>
            </tr>
          </thead>
          <tbody>
            {[
              ["Supabase", "Authentication & user management", "Email, auth tokens"],
              ["Neon (Postgres)", "Database hosting", "All structured data"],
              ["Fly.io", "Application hosting", "Request traffic, logs"],
              ["Plaid", "Broker account linking", "OAuth tokens, account IDs"],
              ["Schwab", "Direct broker OAuth", "OAuth tokens, account IDs"],
              ["OpenAI", "AI analysis & summaries", "Anonymized market data, portfolio metrics — not PII"],
              ["Anthropic (Claude)", "AI analysis, chat, & portfolio strategy", "Anonymized portfolio metrics, market data — not PII"],
            ].map(([svc, purpose, data]) => (
              <tr key={svc} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                <td style={tdStyle}><strong>{svc}</strong></td>
                <td style={tdStyle}>{purpose}</td>
                <td style={tdStyle}>{data}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p style={{ marginTop: 12, fontSize: 13, color: "var(--muted)" }}>
          Each sub-processor is bound by their own privacy policy and data processing agreements.
        </p>
      </Section>

      <Section title="5. Data sharing">
        <p>
          We do not sell, rent, or trade your personal information. We share data only as described in
          Section 4 (sub-processors), or when required by law (e.g., valid court order or regulatory
          request), or to protect the rights and safety of our users and the public.
        </p>
      </Section>

      <Section title="6. Data retention">
        <ul style={ulStyle}>
          <li><strong>Account data</strong>: retained until you delete your account.</li>
          <li><strong>Portfolio positions and lots</strong>: retained until you delete them or your account.</li>
          <li><strong>Broker connections and tokens</strong>: deleted when you disconnect the broker or delete your account.</li>
          <li><strong>Server logs</strong>: 30 days.</li>
          <li><strong>Deleted accounts</strong>: residual data purged within 30 days of account deletion.</li>
        </ul>
      </Section>

      <Section title="7. Security">
        <p>
          We apply industry-standard security measures including TLS in transit, encrypted storage for
          OAuth tokens, bcrypt-hashed credentials at the auth provider level, and strict user-scoped
          data access at the database layer. No internet transmission is 100% secure; we cannot guarantee
          absolute security.
        </p>
      </Section>

      <Section title="8. Your rights">
        <p>Depending on your jurisdiction, you may have the right to:</p>
        <ul style={ulStyle}>
          <li>Access the personal data we hold about you</li>
          <li>Request correction of inaccurate data</li>
          <li>Request deletion of your data (right to erasure)</li>
          <li>Object to or restrict certain processing</li>
          <li>Data portability (receive your data in a machine-readable format)</li>
        </ul>
        <p>
          To exercise any of these rights, email us at{" "}
          <a href={`mailto:${CONTACT_EMAIL}`} className="legalLink">{CONTACT_EMAIL}</a>. We will
          respond within 30 days.
        </p>
      </Section>

      <Section title="9. Cookies and local storage">
        <p>
          Dawo uses browser local storage to cache your authentication session token (managed by Supabase).
          We do not use third-party advertising cookies or tracking pixels.
        </p>
      </Section>

      <Section title="10. Children">
        <p>
          Dawo is not directed at children under 16. We do not knowingly collect personal data from
          children. If you believe a child has provided us data, contact us and we will delete it promptly.
        </p>
      </Section>

      <Section title="11. Changes to this policy">
        <p>
          We may update this Privacy Policy. When we do, we will update the effective date at the top and,
          for material changes, notify you by email or in-app notice. Continued use of Dawo after changes
          constitutes acceptance.
        </p>
      </Section>

      <Section title="12. Contact">
        <p>
          Questions or requests: <a href={`mailto:${CONTACT_EMAIL}`} className="legalLink">{CONTACT_EMAIL}</a>
        </p>
      </Section>
    </main>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="legalSection">
      <h2 className="legalSectionTitle">{title}</h2>
      <div className="legalSectionBody">{children}</div>
    </section>
  );
}

const h3Style: React.CSSProperties = { fontSize: 15, fontWeight: 600, marginTop: 16, marginBottom: 6, color: "var(--text)" };
const ulStyle: React.CSSProperties = { paddingLeft: 20, margin: "8px 0" };
const thStyle: React.CSSProperties = { textAlign: "left", padding: "8px 12px", color: "var(--muted)", fontWeight: 500 };
const tdStyle: React.CSSProperties = { padding: "8px 12px", verticalAlign: "top" };
