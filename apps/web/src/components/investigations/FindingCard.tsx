"use client";

import type { Finding } from "@/lib/chat-types";

type Props = {
  finding: Finding;
  onInvestigate?: (question: string) => void;
  onDismiss?: (findingId: string) => void;
  onAcknowledge?: (findingId: string) => void;
  compact?: boolean;
};

const SEVERITY_ICON: Record<string, string> = {
  critical: "\u26A0",
  warning: "\u26A0",
  info: "\u2139",
  positive: "\u2713",
};

const SEVERITY_CLASS: Record<string, string> = {
  critical: "findingCardCritical",
  warning: "findingCardWarning",
  info: "findingCardInfo",
  positive: "findingCardPositive",
};

export function FindingCard({ finding, onInvestigate, onDismiss, onAcknowledge, compact }: Props) {
  const icon = SEVERITY_ICON[finding.severity] || "\u2022";
  const cls = SEVERITY_CLASS[finding.severity] || "";
  const nextInvs = finding.next_investigations_json || [];

  return (
    <div className={`findingCard ${cls}`}>
      <div className="findingCardHeader">
        <span className="findingCardIcon">{icon}</span>
        <span className="findingCardTitle">{finding.title}</span>
      </div>

      {!compact && finding.description && (
        <div className="findingCardDesc">{finding.description}</div>
      )}

      <div className="findingCardMeta">
        <span className="findingCardType">{finding.finding_type.replace(/_/g, " ")}</span>
        <span className={`findingCardSev findingCardSev--${finding.severity}`}>{finding.severity}</span>
        {finding.symbols && <span className="findingCardSymbols">{finding.symbols}</span>}
      </div>

      {!compact && nextInvs.length > 0 && (
        <div className="findingCardNext">
          {nextInvs.slice(0, 2).map((ni: any, i: number) => (
            <button
              key={i}
              className="findingCardNextBtn"
              onClick={() => onInvestigate?.(ni.question)}
            >
              {ni.question} &rarr;
            </button>
          ))}
        </div>
      )}

      {!compact && (onDismiss || onAcknowledge) && (
        <div className="findingCardActions">
          {onAcknowledge && (
            <button className="findingCardActBtn" onClick={() => onAcknowledge(finding.finding_id)}>
              Acknowledge
            </button>
          )}
          {onDismiss && (
            <button className="findingCardActBtn findingCardActBtnDim" onClick={() => onDismiss(finding.finding_id)}>
              Dismiss
            </button>
          )}
        </div>
      )}
    </div>
  );
}
