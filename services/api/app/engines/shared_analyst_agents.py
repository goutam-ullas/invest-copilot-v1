from __future__ import annotations

from typing import Any

from .analyst import get_ideas_today, run_analyst_latest
from .analyst_deep_dive import run_analyst_deep_dive
from .industry_analyst import run_industry_analyst_latest
from .quality_eval import run_quality_eval


def run_shared_core_analyst_tool(
    *,
    region: str | None,
    user_id: str | None,
    top_n: int | None = None,
    process_limit: int | None = None,
    valuation_methodology: str | None = None,
) -> dict[str, Any]:
    out = run_analyst_latest(
        top_n=top_n,
        process_limit=process_limit,
        region=region,
        user_id=user_id,
        valuation_methodology=valuation_methodology,
    )
    return {
        "ok": bool(out.get("ok")),
        "tool": "shared_core_analyst",
        "region": region or "us",
        "result": out,
    }


def run_shared_deep_dive_tool(
    *,
    region: str | None,
    user_id: str | None,
    symbols: list[str] | None = None,
    top_n: int | None = None,
    run_ref: str | None = None,
    changed_only: bool | None = None,
    max_symbols: int | None = None,
    runtime_budget_seconds: int | None = None,
) -> dict[str, Any]:
    out = run_analyst_deep_dive(
        user_id=user_id,
        region=region,
        symbols=symbols,
        top_n=top_n,
        run_ref=run_ref,
        changed_only=changed_only,
        max_symbols=max_symbols,
        runtime_budget_seconds=runtime_budget_seconds,
    )
    return {
        "ok": bool(out.get("ok")),
        "tool": "shared_deep_dive_analyst",
        "region": region or "us",
        "result": out,
    }


def run_shared_quality_eval_tool(
    *,
    region: str | None,
    user_id: str | None,
    sample_size: int = 25,
    data_ready_only: bool = True,
) -> dict[str, Any]:
    out = run_quality_eval(
        user_id=user_id,
        region=region,
        sample_size=sample_size,
        data_ready_only=data_ready_only,
    )
    return {
        "ok": bool(out.get("ok")),
        "tool": "shared_quality_eval",
        "region": region or "us",
        "result": out,
    }


def run_shared_industry_analyst_tool(
    *,
    region: str | None,
    user_id: str | None,
    top_n: int | None = 500,
    min_symbols_per_industry: int = 3,
) -> dict[str, Any]:
    out = run_industry_analyst_latest(
        region=region,
        user_id=user_id,
        top_n=top_n,
        min_symbols_per_industry=min_symbols_per_industry,
    )
    return {
        "ok": bool(out.get("ok")),
        "tool": "shared_industry_analyst",
        "region": region or "us",
        "result": out,
    }


def run_shared_ideas_tool(
    *,
    region: str | None,
    user_id: str | None,
    limit: int = 10,
) -> dict[str, Any]:
    out = get_ideas_today(limit=limit, region=region, user_id=user_id)
    return {
        "ok": True,
        "tool": "shared_ideas",
        "region": region or "us",
        "result": out,
    }


def run_shared_analyst_refresh(
    *,
    region: str | None,
    user_id: str | None,
    top_n: int | None,
    process_limit: int | None,
    ideas_limit: int = 10,
    valuation_methodology: str | None = None,
    run_industry_step: bool = True,
    industry_top_n: int | None = 500,
    industry_min_symbols: int = 3,
    run_quality_eval_step: bool = False,
    quality_eval_sample_size: int = 25,
    quality_eval_data_ready_only: bool = True,
) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    core = run_shared_core_analyst_tool(
        region=region,
        user_id=user_id,
        top_n=top_n,
        process_limit=process_limit,
        valuation_methodology=valuation_methodology,
    )
    steps.append(core)
    if run_industry_step and bool(core.get("ok")):
        steps.append(
            run_shared_industry_analyst_tool(
                region=region,
                user_id=user_id,
                top_n=industry_top_n,
                min_symbols_per_industry=int(industry_min_symbols or 3),
            )
        )
    steps.append(run_shared_ideas_tool(region=region, user_id=user_id, limit=int(ideas_limit or 10)))
    if run_quality_eval_step:
        steps.append(
            run_shared_quality_eval_tool(
                region=region,
                user_id=user_id,
                sample_size=max(5, int(quality_eval_sample_size or 25)),
                data_ready_only=bool(quality_eval_data_ready_only),
            )
        )
    return {
        "ok": all(bool(s.get("ok")) for s in steps),
        "agent": "shared_analyst_agents",
        "region": region or "us",
        "steps": steps,
    }
