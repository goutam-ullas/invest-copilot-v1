from typing import List, Dict


def rule_based_answer(
    question: str,
    rows: List[Dict],
    portfolio_symbols: set[str] | None = None,
) -> dict:
    portfolio_symbols = portfolio_symbols or set()
    q = question.lower()

    if "low risk" in q or "safe" in q:
        picks = [r for r in rows if r.get("risk_band") in ("low", "medium")]
    elif "growth" in q:
        picks = sorted(rows, key=lambda r: r.get("score_growth", 0), reverse=True)
    elif "value" in q:
        picks = sorted(rows, key=lambda r: r.get("score_value", 0), reverse=True)
    else:
        picks = rows

    picks = picks[:5]

    candidates = []
    for r in picks:
        already_owned = r["symbol"] in portfolio_symbols
        rationale = (
            "Already in your portfolio; ranks well on fundamentals."
            if already_owned
            else "Ranks well on fundamentals with acceptable risk."
        )

        candidates.append(
            {
                "symbol": r["symbol"],
                "name": r.get("name"),
                "risk_band": r.get("risk_band"),
                "score_total": round(r.get("score_total", 0), 2),
                "rationale": rationale,
            }
        )

    return {
        "insight": "These suggestions are based on quantitative screening and portfolio fit.",
        "key_points": [
            "Uses latest screener results",
            "Prefers lower risk where requested",
            "Accounts for existing holdings",
        ],
        "candidates": candidates,
        "mode": "rules",
    }
