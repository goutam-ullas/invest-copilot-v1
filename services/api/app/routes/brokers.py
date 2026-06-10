# app/routes/brokers.py
"""
Broker integration API routes.
Handles Plaid and Schwab OAuth flows, connection management, and sync.
"""
from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

# require_api_key removed — next.config.js rewrites bypass the Vercel API
# route handler that injects X-API-Key. Bearer token auth via
# get_authenticated_user_id is sufficient for user-facing endpoints.
from ..core.config import settings
from ..core.user_scope import get_authenticated_user_id
from ..db import get_engine
from ..integrations.broker_crypto import decrypt_token, encrypt_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/portfolio/brokers", tags=["brokers"])


# ---------------------------------------------------------------------------
# Helpers — tier-gated account + connection limits
# ---------------------------------------------------------------------------

def _resolve_account_id(user_id: str, requested: str | None) -> str:
    """Return the target account_id, forcing primary for Starter users."""
    acct = requested or settings.DEFAULT_ACCOUNT_ID
    if acct != settings.DEFAULT_ACCOUNT_ID:
        from ..engines.billing import is_plan_at_least
        if not is_plan_at_least(user_id, "pro"):
            acct = settings.DEFAULT_ACCOUNT_ID
    return acct


def _check_broker_limit(user_id: str) -> None:
    """Raise 403 if user has reached broker connection limit for their tier."""
    from ..engines.billing import get_user_plan
    plan = get_user_plan(user_id)
    tier = plan.get("tier", "starter")
    limits = {
        "starter": settings.STARTER_MAX_BROKER_CONNECTIONS,
        "investor": settings.PRO_MAX_BROKER_CONNECTIONS,
        "pro": settings.PRO_MAX_BROKER_CONNECTIONS,
        "advisor": settings.ADVISOR_MAX_BROKER_CONNECTIONS,
    }
    max_conns = limits.get(tier, 1)
    eng = get_engine()
    with eng.connect() as conn:
        count = conn.execute(
            text(
                "SELECT COUNT(*) FROM broker_connections "
                "WHERE user_id = :uid AND status NOT IN ('disconnected', 'pending')"
            ),
            {"uid": user_id},
        ).scalar() or 0
    if count >= max_conns:
        raise HTTPException(
            status_code=403,
            detail=f"Broker connection limit reached ({max_conns} for {tier} plan)",
        )


def _check_account_limit(user_id: str, account_id: str) -> None:
    """Raise 403 if user exceeds account limit for their tier. Pro = unlimited."""
    if account_id == settings.DEFAULT_ACCOUNT_ID:
        return
    from ..engines.billing import get_user_plan
    plan = get_user_plan(user_id)
    tier = plan.get("tier", "starter") if plan else "starter"
    # Pro/Advisor: unlimited accounts
    if tier in ("pro", "investor", "advisor"):
        return
    # Starter: only primary account allowed
    raise HTTPException(
        status_code=403,
        detail="upgrade_required",
        headers={"X-Upgrade-Reason": "multi-account"},
    )


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class PlaidExchangeReq(BaseModel):
    public_token: str
    metadata: dict | None = None   # institution info from Plaid Link onSuccess
    account_id: str | None = None  # target portfolio account (Advisor only)


class SchwabCallbackReq(BaseModel):
    code: str
    state: str


class SnapTradeCallbackReq(BaseModel):
    authorization_id: str


# ---------------------------------------------------------------------------
# Plaid endpoints
# ---------------------------------------------------------------------------

@router.post("/plaid/link-token")
def plaid_link_token(user_id: str = Depends(get_authenticated_user_id)):
    if not settings.PLAID_ENABLED:
        raise HTTPException(status_code=503, detail="Plaid integration not enabled")
    try:
        from ..integrations.plaid.client import create_link_token
        link_token = create_link_token(user_id)
    except Exception as exc:
        logger.error("Plaid link-token creation failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=502, detail=f"Plaid error: {exc}") from exc
    return {"link_token": link_token}


@router.post("/plaid/exchange")
def plaid_exchange(req: PlaidExchangeReq, user_id: str = Depends(get_authenticated_user_id)):
    if not settings.PLAID_ENABLED:
        raise HTTPException(status_code=503, detail="Plaid integration not enabled")
    from ..integrations.plaid.client import exchange_public_token, get_accounts

    access_token, item_id = exchange_public_token(req.public_token)
    enc_token = encrypt_token(access_token)

    # Extract institution info from Plaid Link metadata
    metadata = req.metadata or {}
    institution_name = metadata.get("institution", {}).get("name") if isinstance(metadata.get("institution"), dict) else None

    # Enforce broker connection + account limits before proceeding
    _check_broker_limit(user_id)
    target_account = _resolve_account_id(user_id, req.account_id)
    _check_account_limit(user_id, target_account)

    accounts = get_accounts(access_token)
    eng = get_engine()
    created = 0
    now = datetime.now(timezone.utc)

    for acct in accounts:
        acct_type = acct.get("subtype") or acct.get("type") or "brokerage"
        display_name = f"{institution_name} – {acct_type.title()}" if institution_name else acct_type.title()
        connection_id = f"plaid_{item_id}_{acct['account_id']}"
        account_id = target_account

        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO broker_connections
                        (connection_id, user_id, broker, display_name, account_id,
                         broker_account_ref, access_token_enc, plaid_item_id,
                         plaid_institution_name, status, created_at, updated_at)
                    VALUES
                        (:cid, :uid, 'plaid', :display_name, :account_id,
                         :broker_acct_ref, :token_enc, :item_id,
                         :institution_name, 'active', :now, :now)
                    ON CONFLICT (connection_id) DO UPDATE SET
                        access_token_enc = EXCLUDED.access_token_enc,
                        display_name = EXCLUDED.display_name,
                        status = 'active',
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "cid": connection_id,
                    "uid": user_id,
                    "display_name": display_name,
                    "account_id": account_id,
                    "broker_acct_ref": acct["account_id"],
                    "token_enc": enc_token,
                    "item_id": item_id,
                    "institution_name": institution_name,
                    "now": now,
                },
            )
        created += 1

    # Trigger immediate sync for each new connection (best-effort)
    if created > 0:
        from ..integrations.plaid.client import get_accounts as _get_accounts  # already imported
        # Re-fetch connection_ids we just created
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT connection_id FROM broker_connections WHERE user_id = :uid AND plaid_item_id = :item_id"
                ),
                {"uid": user_id, "item_id": item_id},
            ).all()
        from ..integrations.plaid.sync import sync_plaid_connection
        for (cid,) in rows:
            try:
                sync_plaid_connection(cid, user_id, engine=eng)
            except Exception as e:
                logger.warning("Initial Plaid sync failed for %s: %s", cid, e)

    return {"ok": True, "connections_created": created}


# ---------------------------------------------------------------------------
# Schwab endpoints
# ---------------------------------------------------------------------------

@router.get("/schwab/auth-url")
def schwab_auth_url(
    user_id: str = Depends(get_authenticated_user_id),
    account_id: str | None = None,
):
    if not settings.SCHWAB_ENABLED:
        raise HTTPException(status_code=503, detail="Schwab integration not enabled")
    from ..integrations.schwab.client import get_auth_url

    # Enforce broker connection + account limits before proceeding
    _check_broker_limit(user_id)
    target_account = _resolve_account_id(user_id, account_id)
    _check_account_limit(user_id, target_account)

    state = secrets.token_urlsafe(24)
    eng = get_engine()
    now = datetime.now(timezone.utc)

    # Store a pending connection row so we can verify state on callback
    # account_id is persisted here so schwab_callback can read it after OAuth redirect
    connection_id = f"schwab_pending_{state}"
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO broker_connections
                    (connection_id, user_id, broker, account_id, status, created_at, updated_at)
                VALUES
                    (:cid, :uid, 'schwab', :account_id, 'pending', :now, :now)
                """
            ),
            {"cid": connection_id, "uid": user_id, "account_id": target_account, "now": now},
        )

    auth_url = get_auth_url(state)
    return {"auth_url": auth_url, "state": state}


@router.post("/schwab/callback")
def schwab_callback(req: SchwabCallbackReq, user_id: str = Depends(get_authenticated_user_id)):
    if not settings.SCHWAB_ENABLED:
        raise HTTPException(status_code=503, detail="Schwab integration not enabled")
    from ..integrations.schwab.client import exchange_code, get_accounts

    eng = get_engine()

    # Verify state — reject tokens older than 10 minutes
    # Also retrieve the target account_id stored during schwab_auth_url
    pending_cid = f"schwab_pending_{req.state}"
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT connection_id, account_id FROM broker_connections
                WHERE connection_id = :cid
                  AND user_id = :uid
                  AND created_at >= NOW() - INTERVAL '10 minutes'
                """
            ),
            {"cid": pending_cid, "uid": user_id},
        ).first()
    if not row:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")
    target_account = row[1] or settings.DEFAULT_ACCOUNT_ID

    # Exchange code for tokens
    tokens = exchange_code(req.code)
    access_token = tokens["access_token"]
    refresh_token = tokens.get("refresh_token", "")
    expires_in = int(tokens.get("expires_in", 1800))
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in)

    # Fetch accounts
    accounts = get_accounts(access_token)

    # Remove pending row
    with eng.begin() as conn:
        conn.execute(
            text("DELETE FROM broker_connections WHERE connection_id = :cid"),
            {"cid": pending_cid},
        )

    created = 0
    for acct in accounts:
        acct_num = acct.get("accountNumber", "")
        acct_hash = acct.get("accountNumberHash", "")
        display_name = f"Schwab – {acct.get('type', 'Account')} ...{acct_num[-4:] if len(acct_num) >= 4 else acct_num}"
        connection_id = f"schwab_{acct_hash or acct_num}"
        account_id = target_account

        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO broker_connections
                        (connection_id, user_id, broker, display_name, account_id,
                         broker_account_ref, access_token_enc, refresh_token_enc,
                         token_expires_at, status, created_at, updated_at)
                    VALUES
                        (:cid, :uid, 'schwab', :display_name, :account_id,
                         :broker_acct_ref, :atk_enc, :rtk_enc,
                         :expires_at, 'active', :now, :now)
                    ON CONFLICT (connection_id) DO UPDATE SET
                        access_token_enc = EXCLUDED.access_token_enc,
                        refresh_token_enc = EXCLUDED.refresh_token_enc,
                        token_expires_at = EXCLUDED.token_expires_at,
                        display_name = EXCLUDED.display_name,
                        status = 'active',
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "cid": connection_id,
                    "uid": user_id,
                    "display_name": display_name,
                    "account_id": account_id,
                    "broker_acct_ref": acct_hash,
                    "atk_enc": encrypt_token(access_token),
                    "rtk_enc": encrypt_token(refresh_token) if refresh_token else None,
                    "expires_at": expires_at,
                    "now": now,
                },
            )
        created += 1

    # Trigger immediate sync
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT connection_id FROM broker_connections
                WHERE user_id = :uid AND broker = 'schwab'
                  AND connection_id != :pending
                  AND created_at >= :after
                """
            ),
            {"uid": user_id, "pending": pending_cid, "after": now - timedelta(seconds=5)},
        ).all()
    from ..integrations.schwab.sync import sync_schwab_connection
    for (cid,) in rows:
        try:
            sync_schwab_connection(cid, user_id, engine=eng)
        except Exception as e:
            logger.warning("Initial Schwab sync failed for %s: %s", cid, e)

    return {"ok": True, "connections_created": created}


# ---------------------------------------------------------------------------
# SnapTrade endpoints
# ---------------------------------------------------------------------------

@router.post("/snaptrade/connect-url")
def snaptrade_connect_url(
    user_id: str = Depends(get_authenticated_user_id),
    account_id: str | None = None,
):
    if not settings.SNAPTRADE_ENABLED:
        raise HTTPException(status_code=503, detail="SnapTrade integration not enabled")

    # Enforce broker connection + account limits before proceeding
    _check_broker_limit(user_id)
    target_account = _resolve_account_id(user_id, account_id)
    _check_account_limit(user_id, target_account)

    eng = get_engine()
    now = datetime.now(timezone.utc)

    # Auto-register user with SnapTrade if not already registered
    with eng.connect() as conn:
        existing = conn.execute(
            text("SELECT snaptrade_user_id FROM snaptrade_user_secrets WHERE user_id = :uid"),
            {"uid": user_id},
        ).first()

    if existing:
        snap_user_id = existing[0]
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT user_secret_enc FROM snaptrade_user_secrets WHERE user_id = :uid"),
                {"uid": user_id},
            ).first()
        user_secret = decrypt_token(row[0])
    else:
        from ..integrations.snaptrade.client import register_user
        snap_user_id, user_secret = register_user(user_id)
        enc_secret = encrypt_token(user_secret)
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO snaptrade_user_secrets
                        (user_id, snaptrade_user_id, user_secret_enc, created_at, updated_at)
                    VALUES (:uid, :snap_uid, :secret_enc, :now, :now)
                    """
                ),
                {"uid": user_id, "snap_uid": snap_user_id, "secret_enc": enc_secret, "now": now},
            )

    # Store target_account in a pending connection so callback can retrieve it
    state_token = secrets.token_urlsafe(24)
    pending_cid = f"snaptrade_pending_{state_token}"
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO broker_connections
                    (connection_id, user_id, broker, account_id, status, created_at, updated_at)
                VALUES
                    (:cid, :uid, 'snaptrade', :account_id, 'pending', :now, :now)
                """
            ),
            {"cid": pending_cid, "uid": user_id, "account_id": target_account, "now": now},
        )

    # Get SnapTrade Connection Portal URL
    try:
        from ..integrations.snaptrade.client import get_redirect_uri
        redirect_url = get_redirect_uri(snap_user_id, user_secret)
    except Exception as exc:
        exc_body = getattr(exc, "body", None) or {}
        exc_code = exc_body.get("code", "") if isinstance(exc_body, dict) else ""
        # SnapTrade error 1083 = invalid userID/userSecret. The stored
        # credentials are stale (sandbox reset, account cleanup, etc.).
        # Auto-recover: delete the stale record, re-register, and retry.
        if str(exc_code) == "1083" or "Invalid userID or userSecret" in str(exc):
            logger.warning("SnapTrade 1083 for user %s — re-registering", user_id)
            try:
                with eng.begin() as conn:
                    conn.execute(
                        text("DELETE FROM snaptrade_user_secrets WHERE user_id = :uid"),
                        {"uid": user_id},
                    )
                from ..integrations.snaptrade.client import register_user
                snap_user_id, user_secret = register_user(user_id)
                enc_secret = encrypt_token(user_secret)
                with eng.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO snaptrade_user_secrets "
                            "(user_id, snaptrade_user_id, user_secret_enc, created_at, updated_at) "
                            "VALUES (:uid, :snap_uid, :secret_enc, :now, :now)"
                        ),
                        {"uid": user_id, "snap_uid": snap_user_id, "secret_enc": enc_secret, "now": now},
                    )
                redirect_url = get_redirect_uri(snap_user_id, user_secret)
            except Exception as retry_exc:
                logger.exception("SnapTrade re-register also failed: %s", retry_exc)
                raise HTTPException(status_code=502, detail=f"Brokerage connection error: {retry_exc}") from retry_exc
        else:
            logger.exception("SnapTrade connect URL failed: %s", exc)
            raise HTTPException(status_code=502, detail=f"Brokerage connection error: {exc}") from exc

    return {"redirect_url": redirect_url, "state": state_token}


@router.post("/snaptrade/callback")
def snaptrade_callback(req: SnapTradeCallbackReq, user_id: str = Depends(get_authenticated_user_id)):
    if not settings.SNAPTRADE_ENABLED:
        raise HTTPException(status_code=503, detail="SnapTrade integration not enabled")

    eng = get_engine()
    now = datetime.now(timezone.utc)

    # Load SnapTrade user secrets
    with eng.connect() as conn:
        secret_row = conn.execute(
            text("SELECT snaptrade_user_id, user_secret_enc FROM snaptrade_user_secrets WHERE user_id = :uid"),
            {"uid": user_id},
        ).mappings().first()

    if not secret_row:
        raise HTTPException(status_code=400, detail="No SnapTrade registration found. Call connect-url first.")

    snap_user_id = secret_row["snaptrade_user_id"]
    user_secret = decrypt_token(secret_row["user_secret_enc"])

    # Find the most recent pending SnapTrade connection for this user to get target_account
    with eng.connect() as conn:
        pending = conn.execute(
            text(
                """
                SELECT connection_id, account_id FROM broker_connections
                WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending'
                ORDER BY created_at DESC LIMIT 1
                """
            ),
            {"uid": user_id},
        ).first()

    target_account = (pending[1] if pending else None) or settings.DEFAULT_ACCOUNT_ID

    # List new accounts from SnapTrade
    from ..integrations.snaptrade.client import list_accounts
    accounts = list_accounts(snap_user_id, user_secret)

    # If brokerage hasn't finished processing yet (list_accounts empty),
    # keep the pending rows so the background resolver can pick them up later.
    if not accounts:
        return {"ok": True, "connections_created": 0, "status": "pending"}

    # Remove pending row(s) — only now that we have real accounts to replace them
    with eng.begin() as conn:
        conn.execute(
            text(
                "DELETE FROM broker_connections WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending'"
            ),
            {"uid": user_id},
        )

    created = 0
    for acct in accounts:
        snap_acct_id = acct.get("id", "")
        institution_name = acct.get("institution_name", "SnapTrade")
        acct_name = acct.get("name", "")
        display_name = f"{institution_name} – {acct_name}" if acct_name else institution_name
        connection_id = f"snaptrade_{snap_acct_id}"

        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO broker_connections
                        (connection_id, user_id, broker, display_name, account_id,
                         broker_account_ref, snaptrade_account_id, snaptrade_authorization_id,
                         status, created_at, updated_at)
                    VALUES
                        (:cid, :uid, 'snaptrade', :display_name, :account_id,
                         :broker_acct_ref, :snap_acct_id, :auth_id,
                         'active', :now, :now)
                    ON CONFLICT (connection_id) DO UPDATE SET
                        display_name = EXCLUDED.display_name,
                        snaptrade_authorization_id = EXCLUDED.snaptrade_authorization_id,
                        status = 'active',
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "cid": connection_id,
                    "uid": user_id,
                    "display_name": display_name,
                    "account_id": target_account,
                    "broker_acct_ref": snap_acct_id,
                    "snap_acct_id": snap_acct_id,
                    "auth_id": req.authorization_id,
                    "now": now,
                },
            )
        created += 1

    # Trigger immediate sync for each new connection
    from ..integrations.snaptrade.sync import sync_snaptrade_connection
    for acct in accounts:
        snap_acct_id = acct.get("id", "")
        cid = f"snaptrade_{snap_acct_id}"
        try:
            sync_snaptrade_connection(cid, user_id, engine=eng)
        except Exception as e:
            logger.warning("Initial SnapTrade sync failed for %s: %s", cid, e)

    return {"ok": True, "connections_created": created}


@router.post("/snaptrade/resolve-pending")
def snaptrade_resolve_pending(user_id: str = Depends(get_authenticated_user_id)):
    """Try to resolve pending SnapTrade connections for async brokerages.

    Some brokerages (e.g. IBKR) complete authorization asynchronously — the
    redirect back to our callback may not include an authorizationId.  This
    endpoint polls SnapTrade for accounts and promotes any pending connections
    that are now ready.
    """
    if not settings.SNAPTRADE_ENABLED:
        raise HTTPException(status_code=503, detail="SnapTrade integration not enabled")

    eng = get_engine()
    now = datetime.now(timezone.utc)

    # Check for pending connections
    with eng.connect() as conn:
        has_pending = conn.execute(
            text(
                "SELECT 1 FROM broker_connections "
                "WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending' "
                "LIMIT 1"
            ),
            {"uid": user_id},
        ).first()

    if not has_pending:
        return {"ok": True, "connections_created": 0, "status": "no_pending"}

    # Load SnapTrade credentials
    with eng.connect() as conn:
        secret_row = conn.execute(
            text("SELECT snaptrade_user_id, user_secret_enc FROM snaptrade_user_secrets WHERE user_id = :uid"),
            {"uid": user_id},
        ).mappings().first()

    if not secret_row:
        return {"ok": False, "error": "No SnapTrade registration found"}

    snap_user_id = secret_row["snaptrade_user_id"]
    user_secret = decrypt_token(secret_row["user_secret_enc"])

    # Check if SnapTrade has accounts for this user
    from ..integrations.snaptrade.client import list_accounts
    accounts = list_accounts(snap_user_id, user_secret)

    if not accounts:
        return {"ok": True, "connections_created": 0, "status": "pending"}

    # Get target_account from pending row
    with eng.connect() as conn:
        pending = conn.execute(
            text(
                "SELECT account_id FROM broker_connections "
                "WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending' "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"uid": user_id},
        ).first()
    target_account = (pending[0] if pending else None) or settings.DEFAULT_ACCOUNT_ID

    # Get authorization id
    auth_id = ""
    try:
        from ..integrations.snaptrade.client import _client
        client = _client()
        auths = client.connections.list_brokerage_authorizations(
            user_id=snap_user_id, user_secret=user_secret,
        )
        if auths.body:
            a = auths.body[0] if isinstance(auths.body[0], dict) else auths.body[0].to_dict()
            auth_id = a.get("id") or a.get("ID") or ""
    except Exception:
        pass

    # Clean up pending + create active connections
    with eng.begin() as conn:
        conn.execute(
            text("DELETE FROM broker_connections WHERE user_id = :uid AND broker = 'snaptrade' AND status = 'pending'"),
            {"uid": user_id},
        )

    created = 0
    for acct in accounts:
        snap_acct_id = acct.get("id", "")
        acct_name = acct.get("name", "")
        institution_name = acct.get("institution_name", "SnapTrade")
        display_name = f"{institution_name} – {acct_name}" if acct_name else institution_name
        connection_id = f"snaptrade_{snap_acct_id}"

        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO broker_connections "
                    "  (connection_id, user_id, broker, display_name, account_id, "
                    "   broker_account_ref, snaptrade_account_id, snaptrade_authorization_id, "
                    "   status, created_at, updated_at) "
                    "VALUES "
                    "  (:cid, :uid, 'snaptrade', :display_name, :account_id, "
                    "   :broker_acct_ref, :snap_acct_id, :auth_id, "
                    "   'active', :now, :now) "
                    "ON CONFLICT (connection_id) DO UPDATE SET "
                    "  display_name = EXCLUDED.display_name, "
                    "  snaptrade_authorization_id = EXCLUDED.snaptrade_authorization_id, "
                    "  status = 'active', updated_at = EXCLUDED.updated_at"
                ),
                {
                    "cid": connection_id, "uid": user_id,
                    "display_name": display_name, "account_id": target_account,
                    "broker_acct_ref": snap_acct_id, "snap_acct_id": snap_acct_id,
                    "auth_id": auth_id, "now": now,
                },
            )
        created += 1

    # Trigger sync
    from ..integrations.snaptrade.sync import sync_snaptrade_connection
    for acct in accounts:
        snap_acct_id = acct.get("id", "")
        cid = f"snaptrade_{snap_acct_id}"
        try:
            sync_snaptrade_connection(cid, user_id, engine=eng)
        except Exception as e:
            logger.warning("resolve-pending sync failed for %s: %s", cid, e)

    return {"ok": True, "connections_created": created, "status": "resolved"}


# ---------------------------------------------------------------------------
# Connection list, sync, delete
# ---------------------------------------------------------------------------

@router.get("/connections")
def list_connections(user_id: str = Depends(get_authenticated_user_id)):
    eng = get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT connection_id, broker, display_name, account_id,
                       plaid_institution_name, status, last_sync_at, last_error, created_at
                FROM broker_connections
                WHERE user_id = :uid AND status != 'disconnected'
                ORDER BY created_at DESC
                """
            ),
            {"uid": user_id},
        ).mappings().all()

    connections = [dict(r) for r in rows]
    # Convert datetime objects to ISO strings for JSON serialization
    for c in connections:
        for k in ("last_sync_at", "created_at"):
            v = c.get(k)
            if v and hasattr(v, "isoformat"):
                c[k] = v.isoformat()
    return {"ok": True, "connections": connections}


@router.post("/{connection_id}/sync")
def sync_connection(connection_id: str, user_id: str = Depends(get_authenticated_user_id)):
    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT broker FROM broker_connections WHERE connection_id = :cid AND user_id = :uid"),
            {"cid": connection_id, "uid": user_id},
        ).first()

    if not row:
        raise HTTPException(status_code=404, detail="Connection not found")

    broker = row[0]
    try:
        if broker == "plaid":
            from ..integrations.plaid.sync import sync_plaid_connection
            result = sync_plaid_connection(connection_id, user_id, engine=eng)
        elif broker == "schwab":
            from ..integrations.schwab.sync import sync_schwab_connection
            result = sync_schwab_connection(connection_id, user_id, engine=eng)
        elif broker == "snaptrade":
            from ..integrations.snaptrade.sync import sync_snaptrade_connection
            result = sync_snaptrade_connection(connection_id, user_id, engine=eng)
        else:
            raise HTTPException(status_code=400, detail=f"Unknown broker: {broker}")
    except Exception as e:
        # Record full error internally; expose only a generic message to callers
        logger.error("Sync failed for connection %s: %s", connection_id, e, exc_info=True)
        now = datetime.now(timezone.utc)
        with eng.begin() as conn:
            conn.execute(
                text(
                    "UPDATE broker_connections SET status='error', last_error=:err, updated_at=:now WHERE connection_id=:cid"
                ),
                {"err": str(e)[:500], "now": now, "cid": connection_id},
            )
        raise HTTPException(status_code=500, detail="Sync failed. Check the connection status for details.")

    return result


@router.delete("/{connection_id}")
def delete_connection(connection_id: str, user_id: str = Depends(get_authenticated_user_id)):
    eng = get_engine()
    with eng.begin() as conn:
        result = conn.execute(
            text(
                """
                UPDATE broker_connections
                SET status = 'disconnected', updated_at = :now
                WHERE connection_id = :cid AND user_id = :uid
                """
            ),
            {"cid": connection_id, "uid": user_id, "now": datetime.now(timezone.utc)},
        )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Connection not found")
    return {"ok": True, "deleted": connection_id}
