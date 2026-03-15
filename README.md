# Invest Copilot / Onyx

Multi-tenant, evidence-first buy-side research platform for individual investors.
SEC filings + market data → analyst engine → personalized recommendations.

**Holistic eval score: 74.6 / 100** — G1–G4 gates passing, G5 aging out (2026-03-01).

---

## Documentation

| File | Purpose |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | System design, agent/engine topology, data flow, signal pipeline |
| [ROADMAP.md](ROADMAP.md) | Phase status (1–7 all built), current eval score, next priorities |
| [OPS_GUIDE.md](OPS_GUIDE.md) | Deployment, secrets, scheduler jobs, manual runs, incidents |
| [USER_GUIDE.md](USER_GUIDE.md) | End-user workflow and recommendation card guide |
| [CLAUDE.md](CLAUDE.md) | Developer guide for Claude Code — engine patterns, migrations, test patterns |
| [tasks/](tasks/) | Phase implementation specs (1A–7C), all completed |

---

## Quick Start

```bash
# Backend
cd services/api && source .venv/bin/activate
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Frontend
cd apps/web && npm run dev

# Tests
cd services/api && ./scripts/test_local.sh
```

---

## Methodology and Disclosures

- Research software, not personalized financial advice.
- Signals combine deterministic SEC/XBRL fundamentals with LLM-synthesized narrative evidence grounded in primary filings.
- Price targets are scenario ranges, not guarantees.
- Every recommendation claim is evidence-linked and timestamped.
- Disclosure: Not investment advice. For informational purposes only.
