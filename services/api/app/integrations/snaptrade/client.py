# app/integrations/snaptrade/client.py
"""
SnapTrade SDK wrapper.

Provides functions analogous to our Plaid client module:
  register_user    → one-time per-user registration
  delete_user      → cleanup
  get_redirect_uri → Connection Portal URL (replaces Plaid Link token)
  list_accounts    → enumerate connected accounts
  get_holdings     → fetch positions
  get_activities   → fetch transactions (lots)
"""
from __future__ import annotations

import logging
from datetime import date

from snaptrade_client import SnapTrade

from ...core.config import settings

logger = logging.getLogger(__name__)


def _client() -> SnapTrade:
    """Initialise the SnapTrade SDK client with config credentials."""
    return SnapTrade(
        consumer_key=settings.SNAPTRADE_CONSUMER_KEY,
        client_id=settings.SNAPTRADE_CLIENT_ID,
    )


# ---------------------------------------------------------------------------
# User registration
# ---------------------------------------------------------------------------

def register_user(user_id: str) -> tuple[str, str]:
    """
    Register a Dawo user with SnapTrade.
    Returns (snaptrade_user_id, user_secret).
    """
    client = _client()
    response = client.authentication.register_snap_trade_user(
        user_id=user_id,
    )
    snap_user_id = response.body.get("userId") or response.body.get("user_id", "")
    user_secret = response.body.get("userSecret") or response.body.get("user_secret", "")
    logger.info("SnapTrade user registered: dawo_user=%s snap_user=%s", user_id, snap_user_id)
    return snap_user_id, user_secret


def delete_user(snaptrade_user_id: str, user_secret: str) -> None:
    """Delete a SnapTrade user (cleanup)."""
    client = _client()
    client.authentication.delete_snap_trade_user(
        user_id=snaptrade_user_id,
        user_secret=user_secret,
    )
    logger.info("SnapTrade user deleted: %s", snaptrade_user_id)


# ---------------------------------------------------------------------------
# Connection Portal
# ---------------------------------------------------------------------------

def get_redirect_uri(
    snaptrade_user_id: str,
    user_secret: str,
    custom_redirect: str | None = None,
) -> str:
    """
    Get the SnapTrade Connection Portal redirect URL.
    The user visits this URL to link their brokerage.
    """
    client = _client()
    redirect_uri = custom_redirect or settings.SNAPTRADE_REDIRECT_URI
    kwargs: dict = {
        "user_id": snaptrade_user_id,
        "user_secret": user_secret,
    }
    if redirect_uri:
        kwargs["custom_redirect"] = redirect_uri
    # Newer SDK versions support dark_mode and connection_portal_version;
    # pass them only if the SDK accepts them to avoid TypeError.
    import inspect
    sig_params = set(inspect.signature(client.authentication.login_snap_trade_user).parameters.keys())
    if "dark_mode" in sig_params:
        kwargs["dark_mode"] = True
    if "connection_portal_version" in sig_params:
        kwargs["connection_portal_version"] = "v4"
    response = client.authentication.login_snap_trade_user(**kwargs)
    url = response.body.get("redirectURI") or response.body.get("loginLink", "")
    return url


# ---------------------------------------------------------------------------
# Accounts & holdings
# ---------------------------------------------------------------------------

def list_accounts(
    snaptrade_user_id: str,
    user_secret: str,
) -> list[dict]:
    """
    List brokerage accounts connected via SnapTrade.
    Returns list of dicts with id, name, institution_name, number.
    """
    client = _client()
    response = client.account_information.list_user_accounts(
        user_id=snaptrade_user_id,
        user_secret=user_secret,
    )
    accounts = []
    for acct in response.body:
        a = acct if isinstance(acct, dict) else acct.to_dict()
        accounts.append({
            "id": a.get("id", ""),
            "name": a.get("name", ""),
            "institution_name": a.get("institution_name", "") or a.get("brokerage", {}).get("name", ""),
            "number": a.get("number", ""),
        })
    return accounts


def _extract_ticker(symbol_data, _depth: int = 0) -> str:
    """Extract ticker string from various SnapTrade symbol formats.

    The SDK nests the symbol field: position["symbol"] is a dict whose
    "symbol" key is ANOTHER dict whose "symbol" key is the actual ticker.
    Recurse up to 3 levels to find the string.
    """
    if not symbol_data or _depth > 3:
        return ""
    if isinstance(symbol_data, str):
        return symbol_data
    if isinstance(symbol_data, dict):
        for key in ("raw_symbol", "RAW_SYMBOL", "symbol", "SYMBOL"):
            val = symbol_data.get(key)
            if val is None:
                continue
            if isinstance(val, str):
                return val
            # Nested dict/object — recurse
            nested = _extract_ticker(val, _depth + 1)
            if nested:
                return nested
        return ""
    # SDK model object — try attribute access
    for attr in ("raw_symbol", "symbol"):
        val = getattr(symbol_data, attr, None)
        if val is None:
            continue
        if isinstance(val, str):
            return val
        nested = _extract_ticker(val, _depth + 1)
        if nested:
            return nested
    try:
        d = symbol_data.to_dict()
        return _extract_ticker(d, _depth + 1)
    except Exception:
        pass
    return ""


def get_holdings(
    snaptrade_user_id: str,
    user_secret: str,
    account_id: str,
) -> list[dict]:
    """
    Fetch current positions for a SnapTrade account.
    Returns normalised list: [{symbol, qty, mkt_price, avg_cost}]
    """
    client = _client()
    response = client.account_information.get_user_account_positions(
        user_id=snaptrade_user_id,
        user_secret=user_secret,
        account_id=account_id,
    )
    positions = []
    for pos in response.body:
        p = pos if isinstance(pos, dict) else pos.to_dict()
        ticker = _extract_ticker(p.get("symbol"))
        if not ticker:
            continue

        qty = float(p.get("units") or p.get("quantity") or 0)
        mkt_price = float(p.get("price") or 0)
        avg_cost = float(p.get("average_purchase_price") or 0) or None

        positions.append({
            "symbol": ticker,
            "qty": qty,
            "mkt_price": mkt_price,
            "avg_cost": avg_cost,
        })
    return positions


def get_activities(
    snaptrade_user_id: str,
    user_secret: str,
    account_id: str,
    start_date: date,
    end_date: date,
) -> list[dict]:
    """
    Fetch transaction activities for a SnapTrade account.
    Returns normalised lot list: [{lot_id, symbol, action, qty, price, trade_date}]
    """
    client = _client()
    response = client.transactions_and_reporting.get_activities(
        user_id=snaptrade_user_id,
        user_secret=user_secret,
        start_date=str(start_date),
        end_date=str(end_date),
    )

    _BUY_TYPES = {"BUY", "REINVEST", "BUY_TO_COVER"}
    _SELL_TYPES = {"SELL", "SELL_SHORT"}

    lots: list[dict] = []
    for act in response.body:
        a = act if isinstance(act, dict) else act.to_dict()
        action_raw = (a.get("type") or a.get("action") or "").upper().strip()

        if action_raw in _BUY_TYPES:
            action = "buy"
        elif action_raw in _SELL_TYPES:
            action = "sell"
        else:
            continue  # skip dividends, fees, transfers, etc.

        ticker = _extract_ticker(a.get("symbol"))
        if not ticker:
            continue

        qty = abs(float(a.get("units") or a.get("quantity") or 0))
        price = float(a.get("price") or 0)
        if qty <= 0 or price <= 0:
            continue

        activity_id = a.get("id") or a.get("activity_id") or ""
        trade_date = a.get("trade_date") or a.get("settlement_date") or str(end_date)

        lots.append({
            "lot_id": f"snaptrade_{activity_id}",
            "symbol": ticker,
            "action": action,
            "qty": qty,
            "price": price,
            "trade_date": trade_date,
        })

    return lots
