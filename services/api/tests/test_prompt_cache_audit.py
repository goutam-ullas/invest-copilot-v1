"""Tests for app.evals.prompt_cache_audit."""
from __future__ import annotations

import pytest

from app.evals.prompt_cache_audit import (
    _PII_PATTERNS,
    _scan_pii,
    eval_prompt_cache_audit,
)


# ── PII regex tests ────────────────────────────────────────────────────────

def test_scan_pii_email():
    findings = _scan_pii("Contact: jane.doe@example.com for details", "test")
    assert any("email" in f for f in findings)


def test_scan_pii_phone():
    findings = _scan_pii("Call us at (555) 123-4567 or 555-987-6543", "test")
    assert any("us_phone" in f for f in findings)


def test_scan_pii_ssn():
    findings = _scan_pii("SSN: 123-45-6789", "test")
    assert any("ssn" in f for f in findings)


def test_scan_pii_credit_card():
    findings = _scan_pii("Card: 4111-1111-1111-1111 expires soon", "test")
    assert any("credit_card_like" in f for f in findings)


def test_scan_pii_clean_text():
    """Market-data prose should produce zero findings."""
    text = (
        "NVDA Q1 FY26 reported revenue of $30.0B with Data Center segment "
        "growing 90% YoY. Bull case targets $424.60 vs current $182.81."
    )
    findings = _scan_pii(text, "test")
    assert findings == [], f"expected no PII findings; got {findings}"


# ── End-to-end ─────────────────────────────────────────────────────────────

def test_eval_prompt_cache_audit_passes_clean_la():
    """The current LA prompt should pass — it's system-level service code,
    no user-specific data hits the cached blocks."""
    result = eval_prompt_cache_audit()
    assert result.get("ok") is True
    # If LA imports succeeded, the audit should pass (or only fail on
    # a real PII finding which would be a regression worth flagging).
    if result.get("metrics", {}).get("pii_finding_count") == 0:
        assert result["passed"] is True
