import type { CSSProperties } from "react";
import { PUBLIC_FOOTER_LINKS } from "@/lib/publicNav";

export function PublicFooter({
  style,
  betaText,
  disclaimer,
}: {
  style?: CSSProperties;
  betaText?: string;
  disclaimer?: string;
}) {
  return (
    <footer className="landingFooter" style={style}>
      <div className="landingFooterLinks">
        {PUBLIC_FOOTER_LINKS.map((link) => (
          <a key={link.href} href={link.href}>{link.label}</a>
        ))}
      </div>
      <div className="landingFooterCopy">&copy; 2026 Dawo</div>
      {betaText ? (
        <div className="landingFooterBeta">
          <span className="landingFooterBetaTag">BETA</span>
          <span>{betaText}</span>
          <a href="/contact" className="landingFooterBetaLink">Send feedback -&gt;</a>
        </div>
      ) : null}
      {disclaimer ? <p className="landingDisclaimer">{disclaimer}</p> : null}
    </footer>
  );
}
