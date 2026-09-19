// apps/web/src/app/terms/page.tsx
import type { Metadata } from "next";
import LegalNav from "@/components/legal/LegalNav";
import { PRODUCT_CONTRACT } from "@/lib/productContract";

export const metadata: Metadata = {
  title: "Terms of Service",
  description: "Terms of Service for Dawo — sourced investment research for concentrated taxable portfolios.",
  alternates: { canonical: "/terms" },
};

const EFFECTIVE_DATE = "March 3, 2026";
const CONTACT_EMAIL = "contact@example.com";

export default function TermsPage() {
  return (
    <main className="legalPage">
      <LegalNav />

      <h1 className="legalTitle">Terms of Service</h1>
      <p className="legalDate">Effective date: {EFFECTIVE_DATE}</p>

      <Section title="1. Acceptance of terms">
        <p>
          By creating an account or using Dawo ("the Service"), you agree to these Terms of Service
          ("Terms"). If you do not agree, do not use the Service. These Terms form a binding agreement
          between you and Dawo Software, a business established in the Netherlands ("Dawo", "we"),
          which operates the Service.
        </p>
      </Section>

      <Section title="2. Description of the service">
        <p>
          Dawo is an investment research service for concentrated taxable portfolios. The Service
          helps you inspect exposure, market-implied assumptions, evidence behind company drivers,
          user-directed scenarios, tax-cost estimates, and research notes. The Service aggregates
          publicly available market data, SEC filings, broker data you authorize, and other financial
          information to generate sourced analysis and computations.
        </p>
      </Section>

      <Section title="3. Not financial advice">
        <p style={{ fontWeight: 600, color: "var(--text)" }}>
          Nothing on Dawo constitutes financial advice, investment advice, trading advice, or any other
          form of professional financial guidance.
        </p>
        <p>
          {PRODUCT_CONTRACT.researchOnly} All reads, price-needs calculations, scenario results,
          tax-cost estimates, thesis notes, ledger entries, and other outputs are provided for
          informational and educational purposes only. You should not make investment decisions based
          solely on information provided by Dawo.
        </p>
        <p>
          Always conduct your own research and consult a qualified financial advisor before making
          investment decisions. Past performance of any analysis or signal is not indicative of future
          results. Investing involves risk, including possible loss of principal.
        </p>
      </Section>

      <Section title="4. Eligibility">
        <p>
          You must be at least 18 years old to use the Service. By using Dawo, you represent that you
          meet this requirement and that the information you provide is accurate and complete.
        </p>
      </Section>

      <Section title="5. Account responsibilities">
        <ul style={ulStyle}>
          <li>You are responsible for maintaining the confidentiality of your account credentials.</li>
          <li>You are responsible for all activity that occurs under your account.</li>
          <li>You must notify us immediately if you suspect unauthorized access to your account.</li>
          <li>You may not share your account with others or use another person&apos;s account.</li>
          <li>You may not use the Service for any unlawful purpose or in violation of these Terms.</li>
        </ul>
      </Section>

      <Section title="6. Acceptable use">
        <p>You agree not to:</p>
        <ul style={ulStyle}>
          <li>Scrape, crawl, or systematically extract data from the Service by automated means</li>
          <li>Reverse-engineer, decompile, or attempt to extract the source code of the Service</li>
          <li>Use the Service to manipulate markets or engage in any form of market abuse</li>
          <li>Attempt to interfere with the integrity or performance of the Service</li>
          <li>Circumvent any access controls or security measures</li>
          <li>Resell, sublicense, or commercially redistribute outputs from the Service without permission</li>
        </ul>
      </Section>

      <Section title="7. Broker connections and data">
        <p>
          If you connect a brokerage account, you authorize Dawo to access your portfolio data
          (positions, transactions, account balances) solely for the purpose of providing the Service.
          We do not place trades on your behalf. You can revoke access at any time via Settings.
        </p>
        <p>
          You represent that you are authorized to connect any accounts you link to the Service.
        </p>
      </Section>

      <Section title="8. Intellectual property">
        <p>
          All software, designs, models, and content comprising the Service are owned by or licensed to
          us and protected by applicable intellectual property laws. These Terms do not grant you any
          ownership rights in the Service.
        </p>
        <p>
          You retain ownership of any data you upload (portfolio positions, transaction lots, etc.).
          You grant us a limited license to process that data solely to provide the Service to you.
        </p>
      </Section>

      <Section title="9. Disclaimers">
        <p>
          THE SERVICE IS PROVIDED "AS IS" AND "AS AVAILABLE" WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
          IMPLIED, INCLUDING WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, OR
          NON-INFRINGEMENT. WE DO NOT WARRANT THAT THE SERVICE WILL BE UNINTERRUPTED, ERROR-FREE, OR
          FREE OF INACCURACIES.
        </p>
        <p>
          Market data, company financials, and AI-generated analysis may contain errors, omissions, or
          delays. We make no guarantees about the accuracy, completeness, or timeliness of any
          information provided.
        </p>
      </Section>

      <Section title="10. Limitation of liability">
        <p>
          TO THE MAXIMUM EXTENT PERMITTED BY APPLICABLE LAW, WE SHALL NOT BE LIABLE FOR ANY INDIRECT,
          INCIDENTAL, SPECIAL, CONSEQUENTIAL, OR PUNITIVE DAMAGES, INCLUDING LOSS OF PROFITS, LOSS OF
          DATA, OR INVESTMENT LOSSES, ARISING OUT OF OR IN CONNECTION WITH YOUR USE OF THE SERVICE,
          EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.
        </p>
        <p>
          OUR TOTAL LIABILITY TO YOU FOR ANY CLAIM ARISING FROM THESE TERMS OR YOUR USE OF THE SERVICE
          SHALL NOT EXCEED THE AMOUNT YOU PAID US IN THE THREE MONTHS PRECEDING THE CLAIM, OR £50,
          WHICHEVER IS GREATER.
        </p>
      </Section>

      <Section title="11. Termination">
        <p>
          You may close your account at any time via Settings. We may suspend or terminate your access
          if you violate these Terms or engage in behaviour that harms the Service or other users. Upon
          termination, your right to use the Service ceases immediately. Data deletion follows the
          schedule in our <a href="/privacy" className="legalLink">Privacy Policy</a>.
        </p>
      </Section>

      <Section title="12. Changes to these terms">
        <p>
          We may update these Terms from time to time. When we do, we will update the effective date
          at the top. For material changes we will notify you by email or in-app notice at least 7 days
          before they take effect. Continued use of the Service after changes take effect constitutes
          acceptance of the revised Terms.
        </p>
      </Section>

      <Section title="13. Governing law">
        <p>
          These Terms are governed by the laws of the Netherlands. Any dispute arising under these Terms
          shall be submitted to the competent court in Amsterdam, the Netherlands, without prejudice to any
          mandatory consumer protection you enjoy under the law of the country where you live.
        </p>
      </Section>

      <Section title="14. Contact">
        <p>
          Dawo Software, the Netherlands. Questions about these Terms:{" "}
          <a href={`mailto:${CONTACT_EMAIL}`} className="legalLink">{CONTACT_EMAIL}</a>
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

const ulStyle: React.CSSProperties = { paddingLeft: 20, margin: "8px 0" };
