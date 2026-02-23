# Invest Copilot / Onyx

Multi-tenant, evidence-first buy-side research factory for individual investors.

## Documentation
- Goals and workplan: `GOALS_WORKPLAN.md`
- User guide: `USER_GUIDE.md`
- Ops guide: `OPS_GUIDE.md`
- Eval progression runbook: `EVAL_PROGRESSION_RUNBOOK.md`
- Eval remediation plan: `EVAL_REMEDIATION_PLAN.md`
- Deployment plan: `DEPLOYMENT_PLAN.md`
- Architecture flow: `ARCHITECTURE_FLOW.md`
- Architecture nomenclature: `ARCHITECTURE_NOMENCLATURE.md`

## Methodology and Disclosures
- This product provides investment ideas and research summaries, not personalized financial advice.
- Signals combine deterministic fundamentals (SEC/XBRL facts) with narrative summaries grounded in primary filings.
- Price-aware outputs use market snapshots and valuation anchors; targets are scenario ranges, not guarantees.
- Live price snapshots use a provider policy with fallback chains and freshness checks.
- Recommendations are gated by confidence, freshness, data-quality, and evidence thresholds before approval.
- Every major recommendation claim should be evidence-linked and timestamped.
- Disclosure: Not investment advice. For informational purposes only.
