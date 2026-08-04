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

try:
    from snaptrade_client import SnapTradeAuth
except ImportError:  # SDK v11 compatibility
    SnapTradeAuth = None

from ...core.config import settings

logger = logging.getLogger(__name__)


def _client() -> SnapTrade:
    """Initialise the SnapTrade SDK client with config credentials."""
    if SnapTradeAuth is not None:
        return SnapTrade(auth=SnapTradeAuth.commercial_api_key(
            consumer_key=settings.SNAPTRADE_CONSUMER_KEY,
            client_id=settings.SNAPTRADE_CLIENT_ID,
        ))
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


def trigger_transaction_sync(
    snaptrade_user_id: str,
    user_secret: str,
) -> None:
    """Trigger SnapTrade to pull transaction history from the brokerage.

    Some brokers (e.g. IBKR) don't provide transactions until this is called.
    The pull is async on SnapTrade's side; activities appear after a delay.
    """
    client = _client()
    try:
        auths = client.connections.list_brokerage_authorizations(
            user_id=snaptrade_user_id,
            user_secret=user_secret,
        )
        for auth in auths.body:
            a = auth if isinstance(auth, dict) else auth.to_dict()
            auth_id = a.get("id")
            if not auth_id:
                continue
            client.connections.sync_brokerage_authorization_transactions(
                authorization_id=auth_id,
                user_id=snaptrade_user_id,
                user_secret=user_secret,
            )
            logger.info("SnapTrade transaction sync triggered for auth=%s", auth_id)
    except Exception as e:
        logger.warning("trigger_transaction_sync failed: %s", e)


_BUY_TYPES = {"BUY", "REINVEST", "BUY_TO_COVER"}
_SELL_TYPES = {"SELL", "SELL_SHORT"}


def _normalise_activity(a: dict, fallback_end_date: str) -> dict | None:
    """Convert a raw SnapTrade activity/order dict into a normalised lot dict."""
    action_raw = (a.get("type") or a.get("action") or "").upper().strip()
    if action_raw in _BUY_TYPES:
        action = "buy"
    elif action_raw in _SELL_TYPES:
        action = "sell"
    else:
        return None

    # Try universal_symbol first (orders use UUID in "symbol", real ticker in
    # "universal_symbol"), then fall back to "symbol" for activities.
    ticker = _extract_ticker(a.get("universal_symbol")) or _extract_ticker(a.get("symbol"))
    if not ticker or len(ticker) > 10:
        return None

    qty = abs(float(a.get("units") or a.get("quantity") or a.get("filled_quantity") or a.get("total_quantity") or 0))
    price = float(a.get("price") or a.get("execution_price") or 0)
    if qty <= 0 or price <= 0:
        return None

    activity_id = (
        a.get("id") or a.get("activity_id")
        or a.get("brokerage_order_id") or ""
    )
    trade_date = (
        a.get("trade_date") or a.get("settlement_date")
        or a.get("time_executed") or a.get("time_placed")
        or fallback_end_date
    )
    if isinstance(trade_date, str):
        trade_date = trade_date[:10]

    return {
        "lot_id": f"snaptrade_{activity_id}",
        "symbol": ticker,
        "action": action,
        "qty": qty,
        "price": price,
        "trade_date": trade_date,
    }


def get_activities(
    snaptrade_user_id: str,
    user_secret: str,
    account_id: str,
    start_date: date,
    end_date: date,
) -> list[dict]:
    """
    Fetch transaction activities for a SnapTrade account.
    Uses the newer paginated get_account_activities endpoint, then fills
    in from get_user_account_orders for any recent executed orders not
    already covered (some brokers populate orders before activities).
    Returns normalised lot list: [{lot_id, symbol, action, qty, price, trade_date}]
    """
    client = _client()
    fallback = str(end_date)
    lots: list[dict] = []
    seen_ids: set[str] = set()
    # Content-based dedup key to prevent the same trade from being imported
    # twice via different sources (activities use activity_id, orders use
    # brokerage_order_id — different IDs for the same underlying trade).
    seen_trades: set[tuple] = set()

    def _trade_key(lot: dict) -> tuple:
        return (lot["symbol"], lot["action"], lot["qty"], lot["price"], lot["trade_date"])

    # 1. Paginated activities (primary source — full history)
    try:
        offset = 0
        limit = 1000
        while True:
            response = client.account_information.get_account_activities(
                user_id=snaptrade_user_id,
                user_secret=user_secret,
                account_id=account_id,
                start_date=str(start_date),
                end_date=str(end_date),
                offset=offset,
                limit=limit,
            )
            body = response.body
            data = body.get("data", []) if isinstance(body, dict) else (body if isinstance(body, list) else [])
            for act in data:
                a = act if isinstance(act, dict) else act.to_dict()
                lot = _normalise_activity(a, fallback)
                if lot and lot["lot_id"] not in seen_ids:
                    lots.append(lot)
                    seen_ids.add(lot["lot_id"])
                    seen_trades.add(_trade_key(lot))
            if len(data) < limit:
                break
            offset += limit
    except Exception as e:
        logger.warning("get_account_activities failed, trying fallback: %s", e)

    # 2. Orders fallback — catches recent executed orders that may not
    #    yet appear in the activities feed. Dedup by content so the same
    #    trade isn't double-counted when it later appears in activities.
    try:
        response = client.account_information.get_user_account_orders(
            user_id=snaptrade_user_id,
            user_secret=user_secret,
            account_id=account_id,
        )
        orders = response.body if isinstance(response.body, list) else response.body.get("data", [])
        for order in orders:
            o = order if isinstance(order, dict) else order.to_dict()
            status = (o.get("status") or "").upper()
            if status not in ("EXECUTED", "FILLED"):
                continue
            lot = _normalise_activity(o, fallback)
            if not lot or lot["lot_id"] in seen_ids:
                continue
            tk = _trade_key(lot)
            if tk in seen_trades:
                continue
            lots.append(lot)
            seen_ids.add(lot["lot_id"])
            seen_trades.add(tk)
    except Exception as e:
        logger.warning("get_user_account_orders fallback failed: %s", e)

    return lots
