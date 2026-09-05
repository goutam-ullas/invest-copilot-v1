"""Shared fail-closed runtime controls for read-only IBKR research collectors."""

from __future__ import annotations


def classify_failure(exc: BaseException) -> str:
    """Return a stable, non-sensitive reason code for collector receipts."""
    message = str(exc).lower()
    if "attestation" in message or "broad ibkr" in message:
        return "READ_ONLY_ATTESTATION_INVALID"
    if "qualify uniquely" in message or "did not qualify" in message:
        return "CONTRACT_QUALIFICATION_FAILED"
    if "identity differs" in message:
        return "CONTRACT_IDENTITY_MISMATCH"
    if "restricted adapter audit" in message:
        return "RESTRICTED_ADAPTER_AUDIT_FAILED"
    if any(token in message for token in ("connection refused", "connect call failed", "timed out")):
        return "GATEWAY_UNAVAILABLE"
    return "INTERNAL_ERROR"
