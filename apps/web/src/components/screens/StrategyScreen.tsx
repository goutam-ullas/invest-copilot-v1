"use client";

import { useEffect, useState } from "react";
import {
  portfolioReview, portfolioRebalancePlan, portfolioXray,
} from "@/lib/client";
import type { PortfolioReviewAttentionItem, RebalancePlan, RebalanceTrade } from "@/lib/types";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";
import ContributionCard from "@/components/artifacts/ContributionCard";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
};

export function StrategyScreen({ onOpenResearch, onOpenHoldingDetail }: Props) {
  const [review, setReview] = useState<any>(null);
  const [rebalance, setRebalance] = useState<RebalancePlan | null>(null);
  const [xray, setXray] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [expandedFlag, setExpandedFlag] = useState<string | null>(null);
  const [showHoldTrades, setShowHoldTrades] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioReview().catch(() => null),
          portfolioRebalancePlan().catch(() => null),
          portfolioXray().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled" && results[0].value) {
          setReview(results[0].value?.review || results[0].value);
        }
        if (results[1].status === "fulfilled" && results[1].value) {
          setRebalance(results[1].value);
        }
        if (results[2].status === "fulfilled" && results[2].value) {
          setXray(results[2].value?.xray || results[2].value);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const attentionItems: PortfolioReviewAttentionItem[] = review?.attention_items || [];
  const overallStatus = review?.overall_status || (attentionItems.length > 0 ? "attention_needed" : "all_clear");
  const riskFlags = xray?.risk_flags || [];

  // Rebalance trades grouped by action
  const trades = rebalance?.trades || [];
  const trimTrades = trades.filter((t: RebalanceTrade) => t.trade_action === "sell");
  const addTrades = trades.filter((t: RebalanceTrade) => t.trade_action === "buy");
  const holdTrades = trades.filter((t: RebalanceTrade) => t.trade_action === "hold");
  const reviewTrades = trades.filter((t: RebalanceTrade) => t.trade_action === "review");
  const hasTrades = trimTrades.length > 0 || addTrades.length > 0 || reviewTrades.length > 0;

  const toggleFlag = (id: string) => setExpandedFlag(expandedFlag === id ? null : id);

  const onSymbolClick = (symbol: string) => {
    if (onOpenHoldingDetail) onOpenHoldingDetail(symbol);
    else onOpenResearch(symbol);
  };

  if (loading) return <div className="screenLoading">Building your strategy...</div>;

  return (
    <div className="strategyScreenRoot">
      {/* ══════════════════════════════════════════
          STATUS BANNER
          ══════════════════════════════════════════ */}
      <section className="strategyBanner">
        {overallStatus === "all_clear" ? (
          <div className="strategyBannerContent strategyBannerClear">
            <span className="strategyBannerIcon">✓</span>
            <div>
              <strong>Portfolio looks healthy</strong>
              <p>No urgent actions needed. Dawo is monitoring continuously.</p>
            </div>
          </div>
        ) : (
          <div className="strategyBannerContent strategyBannerAttention">
            <span className="strategyBannerIcon">!</span>
            <div>
              <strong>{attentionItems.length} {attentionItems.length === 1 ? "item needs" : "items need"} attention</strong>
              <p>Review the items below and decide what action to take.</p>
            </div>
          </div>
        )}
      </section>

      {/* ══════════════════════════════════════════
          ATTENTION ITEMS
          ══════════════════════════════════════════ */}
      {attentionItems.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Needs attention</h2>
          {attentionItems.map((item, i) => {
            const id = `attn-${i}`;
            const expanded = expandedFlag === id;
            const severityClass = item.severity === "high" ? "attnHigh" : item.severity === "medium" ? "attnMedium" : "attnLow";
            return (
              <div key={id} className={`insightCard ${severityClass}`}>
                <div className="insightHeader" onClick={() => toggleFlag(id)}>
                  <div>
                    <span className="insightHeadline">
                      {item.symbol && <span className="insightSymbol">{item.symbol} — </span>}
                      {item.title}
                    </span>
                    <span className="insightSub">
                      {item.severity === "high" ? "Needs attention" : item.severity === "medium" ? "Worth reviewing" : "Monitor"}
                      {item.urgency === "act_now" && " · Act now"}
                    </span>
                  </div>
                  <span className="insightExpand">{expanded ? "▾" : "▸"}</span>
                </div>
                {expanded && (
                  <div className="insightBody">
                    <ExplanationBlock
                      explanation={item.explanation}
                      if_act={item.if_act}
                      if_ignore={item.if_ignore}
                      assumptions={item.assumptions}
                      uncertainty={item.uncertainty}
                    />
                    <div className="insightActions">
                      {item.symbol && (
                        <button className="insightActionBtn" onClick={() => onOpenResearch(item.symbol!)}>
                          Research {item.symbol} ▸
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      )}

      {/* Fallback: xray risk flags if no review data */}
      {attentionItems.length === 0 && riskFlags.length > 0 && (
        <section className="strategySection">
          <h2 className="strategySectionTitle">Risk flags</h2>
          <div className="holdingsRiskFlags">
            {riskFlags.slice(0, 4).map((flag: any, i: number) => (
              <div key={i} className={`holdingsRiskFlag holdingsRiskFlag${flag.level || "info"}`}>
                <span className="holdingsRiskFlagDot" />
                <span>{typeof flag === "string" ? flag : flag.message || flag.label || JSON.stringify(flag)}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ══════════════════════════════════════════
          REBALANCE PLAN
          ══════════════════════════════════════════ */}
      {hasTrades && (
        <section className="strategySection">
          <div className="rebalanceHeader">
            <h2 className="strategySectionTitle">Rebalance plan</h2>
            {rebalance?.alignment_pct != null && (
              <div className="rebalanceAlignment">
                <div className="rebalanceAlignBar">
                  <div className="rebalanceAlignFill" style={{ width: `${Math.min(rebalance.alignment_pct, 100)}%` }} />
                </div>
                <span className="rebalanceAlignLabel">{rebalance.alignment_pct.toFixed(0)}% aligned</span>
              </div>
            )}
          </div>

          {/* Trim trades */}
          {trimTrades.length > 0 && (
            <div className="rebalanceGroup">
              <h3 className="rebalanceGroupTitle rebalanceGroupTrim">Trim</h3>
              {trimTrades.map((t: RebalanceTrade) => (
                <TradeCard key={t.symbol} trade={t} onClick={() => onSymbolClick(t.symbol)} />
              ))}
            </div>
          )}

          {/* Add trades */}
          {addTrades.length > 0 && (
            <div className="rebalanceGroup">
              <h3 className="rebalanceGroupTitle rebalanceGroupAdd">Add</h3>
              {addTrades.map((t: RebalanceTrade) => (
                <TradeCard key={t.symbol} trade={t} onClick={() => onSymbolClick(t.symbol)} />
              ))}
            </div>
          )}

          {/* Review trades */}
          {reviewTrades.length > 0 && (
            <div className="rebalanceGroup">
              <h3 className="rebalanceGroupTitle rebalanceGroupReview">Review</h3>
              {reviewTrades.map((t: RebalanceTrade) => (
                <TradeCard key={t.symbol} trade={t} onClick={() => onSymbolClick(t.symbol)} />
              ))}
            </div>
          )}

          {/* Hold trades (collapsed) */}
          {holdTrades.length > 0 && (
            <div className="rebalanceGroup">
              <button className="rebalanceHoldToggle" onClick={() => setShowHoldTrades(!showHoldTrades)}>
                {showHoldTrades ? "▾" : "▸"} {holdTrades.length} positions at target weight
              </button>
              {showHoldTrades && holdTrades.map((t: RebalanceTrade) => (
                <TradeCard key={t.symbol} trade={t} onClick={() => onSymbolClick(t.symbol)} />
              ))}
            </div>
          )}
        </section>
      )}

      {/* ══════════════════════════════════════════
          NEW MONEY ALLOCATOR
          ══════════════════════════════════════════ */}
      <section className="strategySection">
        <h2 className="strategySectionTitle">Put money to work</h2>
        <ContributionCard />
      </section>
    </div>
  );
}

/* ═══════════════════════════════════════════════
   TRADE CARD SUB-COMPONENT
   ═══════════════════════════════════════════════ */

function TradeCard({ trade, onClick }: { trade: RebalanceTrade; onClick: () => void }) {
  const actionColor = trade.trade_action === "sell" ? "rebalanceCardTrim"
    : trade.trade_action === "buy" ? "rebalanceCardAdd"
    : trade.trade_action === "review" ? "rebalanceCardReview"
    : "rebalanceCardHold";

  return (
    <div className={`rebalanceCard ${actionColor}`} onClick={onClick}>
      <div className="rebalanceCardTop">
        <span className="rebalanceCardSymbol">{trade.symbol}</span>
        {trade.forensic_flag && <span className="rebalanceCardFlag">⚠ Forensic flag</span>}
        {trade.est_dollars != null && (
          <span className={`rebalanceCardDollars ${trade.trade_action === "sell" ? "negative" : "positive"}`}>
            {trade.trade_action === "sell" ? "-" : "+"}${Math.abs(trade.est_dollars).toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </span>
        )}
      </div>
      <div className="rebalanceCardWeights">
        {trade.current_weight != null && trade.target_weight != null && (
          <span className="rebalanceCardWeight">
            {trade.current_weight.toFixed(1)}% → {trade.target_weight.toFixed(1)}%
          </span>
        )}
        {trade.delta_weight != null && (
          <span className="rebalanceCardDelta">
            ({trade.delta_weight >= 0 ? "+" : ""}{trade.delta_weight.toFixed(1)}pp)
          </span>
        )}
      </div>
      {trade.rationale && <p className="rebalanceCardRationale">{trade.rationale}</p>}
    </div>
  );
}
