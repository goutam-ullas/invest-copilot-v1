"""Fetch exact-instrument research history from IBKR without account or order access."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ib_insync import Contract  # noqa: E402

from app.fund_policy.owner_config import load_owner_profile  # noqa: E402
from app.integrations.ibkr.market_data import (  # noqa: E402
    ALLOWED_SERIES,
    InstrumentRequest,
    fetch_history,
    validate_request,
    write_private_history,
)


def _load_service_env() -> None:
    """Load the repository service environment before settings are imported."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    service_env = pathlib.Path(__file__).resolve().parents[2] / ".env"
    if service_env.exists():
        load_dotenv(service_env, override=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only IBKR fund market-data fetch")
    parser.add_argument("--owner-config", type=pathlib.Path, required=True)
    parser.add_argument("--registry", type=pathlib.Path, required=True)
    parser.add_argument("--instrument-id", required=True)
    parser.add_argument("--duration", default="10 Y")
    parser.add_argument("--series", nargs="+", default=sorted(ALLOWED_SERIES))
    args = parser.parse_args()
    _load_service_env()

    # These modules bind environment-backed settings at import time.
    from app.core.config import settings
    from app.integrations.ibkr.client import connect_ibkr

    if not settings.IBKR_ENABLED:
        print("IBKR integration gate is disabled", file=sys.stderr)
        return 2
    if not settings.IBKR_MARKET_DATA_READ_ONLY_ENABLED:
        print("IBKR read-only market-data gate is disabled", file=sys.stderr)
        return 2
    profile = load_owner_profile(args.owner_config)
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    if registry.get("owner_profile_id") != profile.profile_id:
        raise ValueError("instrument registry owner mismatch")
    matches = [
        item for item in registry.get("instruments", [])
        if item.get("instrument_id") == args.instrument_id
    ]
    if len(matches) != 1:
        raise ValueError("instrument must resolve uniquely in registry")
    request = InstrumentRequest(**{
        field: matches[0][field]
        for field in InstrumentRequest.__dataclass_fields__
    })
    validate_request(request)
    contract = Contract(
        secType=request.security_type,
        symbol=request.symbol,
        exchange=request.exchange,
        primaryExchange=request.primary_exchange,
        currency=request.currency,
    )
    private_root = (
        pathlib.Path(__file__).resolve().parents[1]
        / ".fund-account-truth"
        / profile.profile_id
        / "market-data"
    )
    ib = connect_ibkr()
    try:
        histories = {
            series: fetch_history(ib, contract, series=series, duration=args.duration)
            for series in args.series
        }
        write_private_history(private_root, request, histories)
    finally:
        ib.disconnect()
    print(json.dumps({
        "ok": True,
        "instrument_id": request.instrument_id,
        "series": sorted(histories),
        "private_output": True,
        "orders_created": False,
        "database_mutation_performed": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
