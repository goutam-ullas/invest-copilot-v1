"""Account type utilities — normalize broker strings, validate, upsert metadata."""
from __future__ import annotations

import logging
from sqlalchemy import text
from sqlalchemy.engine import Connection

log = logging.getLogger(__name__)

VALID_ACCOUNT_TYPES = {
    "taxable",
    "traditional_ira",
    "roth_ira",
    "401k",
    "403b",
    "hsa",
    "529",
    "trust",
    "joint",
    "custodial",
    "other",
}

ACCOUNT_TYPE_LABELS: dict[str, str] = {
    "taxable": "Taxable Brokerage",
    "traditional_ira": "Traditional IRA",
    "roth_ira": "Roth IRA",
    "401k": "401(k)",
    "403b": "403(b)",
    "hsa": "HSA",
    "529": "529 Plan",
    "trust": "Trust",
    "joint": "Joint",
    "custodial": "Custodial",
    "other": "Other",
}

# Maps broker-reported strings (Plaid subtype, SnapTrade type) to our enum
_BROKER_TYPE_MAP: dict[str, str] = {
    # Plaid subtypes
    "401a": "401k",
    "401k": "401k",
    "403b": "403b",
    "457b": "other",
    "brokerage": "taxable",
    "cash isa": "other",
    "cash management": "taxable",
    "crypto exchange": "taxable",
    "education savings account": "529",
    "fixed annuity": "other",
    "gic": "other",
    "health reimbursement arrangement": "hsa",
    "hsa": "hsa",
    "ira": "traditional_ira",
    "isa": "other",
    "keogh": "other",
    "lif": "other",
    "life insurance": "other",
    "lira": "other",
    "lrif": "other",
    "lrsp": "other",
    "mutual fund": "taxable",
    "non-custodial wallet": "other",
    "non-taxable brokerage account": "other",
    "other": "other",
    "other annuity": "other",
    "other insurance": "other",
    "pension": "other",
    "prif": "other",
    "profit sharing plan": "other",
    "qshr": "other",
    "rdsp": "other",
    "resp": "529",
    "retirement": "traditional_ira",
    "rlif": "other",
    "roth": "roth_ira",
    "roth 401k": "roth_ira",
    "roth_ira": "roth_ira",
    "rrif": "other",
    "rrsp": "other",
    "sarsep": "other",
    "sep ira": "traditional_ira",
    "simple ira": "traditional_ira",
    "sipp": "other",
    "stock plan": "taxable",
    "taxable": "taxable",
    "tfsa": "other",
    "traditional_ira": "traditional_ira",
    "trust": "trust",
    "ugma": "custodial",
    "utma": "custodial",
    "variable annuity": "other",
    # SnapTrade types
    "individual": "taxable",
    "joint": "joint",
    "custodial": "custodial",
}


def normalize_account_type(raw: str | None) -> str:
    """Map a broker-reported account type string to our canonical enum.
    Returns 'other' for unknown strings, 'taxable' for None/empty."""
    if not raw:
        return "taxable"
    key = raw.lower().strip()
    return _BROKER_TYPE_MAP.get(key, "other" if key else "taxable")


def upsert_account_type(
    user_id: str,
    account_id: str,
    account_type: str,
    conn: Connection,
) -> None:
    """Set account_type on client_portfolio_metadata. Creates row if needed."""
    if account_type not in VALID_ACCOUNT_TYPES:
        log.warning("upsert_account_type: invalid type %r for %s/%s", account_type, user_id, account_id)
        return

    is_sqlite = conn.engine.dialect.name == "sqlite"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    if is_sqlite:
        conn.execute(text(f"""
            INSERT INTO client_portfolio_metadata (user_id, account_id, account_type, created_at, updated_at)
            VALUES (:uid, :aid, :atype, {now_expr}, {now_expr})
            ON CONFLICT (user_id, account_id) DO UPDATE SET
                account_type = :atype,
                updated_at = {now_expr}
        """), {"uid": user_id, "aid": account_id, "atype": account_type})
    else:
        conn.execute(text(f"""
            INSERT INTO client_portfolio_metadata (user_id, account_id, account_type, created_at, updated_at)
            VALUES (:uid, :aid, :atype, {now_expr}, {now_expr})
            ON CONFLICT (user_id, account_id) DO UPDATE SET
                account_type = EXCLUDED.account_type,
                updated_at = {now_expr}
        """), {"uid": user_id, "aid": account_id, "atype": account_type})

    log.info("account_type set: user=%s account=%s type=%s", user_id, account_id, account_type)


def get_account_type(user_id: str, account_id: str, conn: Connection) -> str:
    """Read account_type from metadata, defaults to 'taxable'."""
    row = conn.execute(text(
        "SELECT account_type FROM client_portfolio_metadata "
        "WHERE user_id = :uid AND account_id = :aid"
    ), {"uid": user_id, "aid": account_id}).fetchone()
    return (row[0] if row and row[0] else "taxable")
