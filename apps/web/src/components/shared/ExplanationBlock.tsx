"use client";

type Props = {
  explanation?: string;
  if_act?: string;
  if_ignore?: string;
  assumptions?: string;
  uncertainty?: "low" | "medium" | "high" | string;
};

export function ExplanationBlock({ explanation, if_act, if_ignore, assumptions, uncertainty }: Props) {
  if (!explanation && !if_act && !if_ignore) return null;

  return (
    <div className="explainBlock">
      {explanation && (
        <div className="explainRow">
          <span className="explainLabel">Why this matters</span>
          <p className="explainText">{explanation}</p>
        </div>
      )}
      {if_act && (
        <div className="explainRow">
          <span className="explainLabel">If you act</span>
          <p className="explainText">{if_act}</p>
        </div>
      )}
      {if_ignore && (
        <div className="explainRow">
          <span className="explainLabel">If you don&apos;t</span>
          <p className="explainText">{if_ignore}</p>
        </div>
      )}
      {assumptions && (
        <div className="explainRow">
          <span className="explainLabel">Assumptions</span>
          <p className="explainText">{assumptions}</p>
        </div>
      )}
      {uncertainty && (
        <div className="explainRow">
          <span className="explainLabel">Uncertainty</span>
          <span className={`explainUncertainty explainUncertainty${uncertainty}`}>
            {uncertainty.charAt(0).toUpperCase() + uncertainty.slice(1)}
          </span>
        </div>
      )}
    </div>
  );
}
