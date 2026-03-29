"use client";

type EarningsItem = {
  symbol: string;
  date: string;
  when?: string;
  beat_probability?: number;
  expected_surprise?: string;
  historical_beat_rate?: number;
};

type Props = {
  items: EarningsItem[];
  onOpenResearch: (symbol: string) => void;
};

function beatColor(prob: number | undefined): string {
  if (!prob) return "var(--muted)";
  if (prob >= 0.7) return "var(--tone-good)";
  if (prob >= 0.5) return "var(--tone-caution)";
  return "var(--tone-concern)";
}

export function EarningsModule({ items, onOpenResearch }: Props) {
  if (!items || items.length === 0) {
    return <p className="wbModuleEmpty">No upcoming earnings for your holdings.</p>;
  }

  return (
    <div className="earningsModule">
      {items.map((e) => (
        <div key={e.symbol} className="earningsRow" onClick={() => onOpenResearch(e.symbol)}>
          <div className="earningsLeft">
            <span className="earningsSymbol">{e.symbol}</span>
            <span className="earningsDate">{e.date} {e.when ? `· ${e.when}` : ""}</span>
          </div>
          <div className="earningsRight">
            {e.beat_probability != null && (
              <div className="earningsBeat" style={{ color: beatColor(e.beat_probability) }}>
                <span className="earningsBeatPct">{(e.beat_probability * 100).toFixed(0)}%</span>
                <span className="earningsBeatLabel">beat prob</span>
              </div>
            )}
            {e.expected_surprise && (
              <span className="earningsSurprise">{e.expected_surprise}</span>
            )}
          </div>
        </div>
      ))}
      <p className="earningsFooter">
        Beat probability based on historical patterns, estimate revisions, and management sentiment. Not a prediction.
      </p>
    </div>
  );
}
