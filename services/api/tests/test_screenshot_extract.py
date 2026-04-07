"""Tests for screenshot portfolio extraction engine."""
from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_positions_response():
    """Simulate Claude returning extract_positions tool call."""
    block = MagicMock()
    block.type = "tool_use"
    block.name = "extract_positions"
    block.input = {
        "rows": [
            {"symbol": "AAPL", "qty": 10, "avg_cost": 180.5},
            {"symbol": "MSFT", "qty": 5, "avg_cost": 340.0},
        ]
    }
    resp = MagicMock()
    resp.content = [block]
    return resp


def _mock_transactions_response():
    """Simulate Claude returning extract_transactions tool call."""
    block = MagicMock()
    block.type = "tool_use"
    block.name = "extract_transactions"
    block.input = {
        "rows": [
            {"symbol": "TSLA", "action": "buy", "qty": 20, "price": 250.0, "trade_date": "2025-06-15"},
            {"symbol": "TSLA", "action": "sell", "qty": 10, "price": 300.0, "trade_date": "2025-09-01"},
        ]
    }
    resp = MagicMock()
    resp.content = [block]
    return resp


def _mock_no_tool_response():
    """Simulate Claude returning a text block with no tool call."""
    block = MagicMock()
    block.type = "text"
    block.text = "I cannot extract data from this image."
    resp = MagicMock()
    resp.content = [block]
    return resp


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestScreenshotExtract:

    def test_positions_extraction(self, monkeypatch):
        """Claude returns extract_positions → engine returns positions format."""
        mock_client = MagicMock()
        mock_client.messages.create.return_value = _mock_positions_response()

        import app.engines.screenshot_extract as mod
        monkeypatch.setattr(mod, "SCREENSHOT_EXTRACT_ENABLED", True)

        with patch("app.integrations.anthropic_client.get_anthropic_client", return_value=mock_client):
            result = mod.extract_portfolio_from_screenshot(b"fake_png_bytes", "image/png")

        assert result["ok"] is True
        assert result["format"] == "positions"
        assert result["row_count"] == 2
        assert result["rows"][0]["symbol"] == "AAPL"
        assert result["rows"][1]["qty"] == 5

    def test_transactions_extraction(self, monkeypatch):
        """Claude returns extract_transactions → engine returns transactions format."""
        mock_client = MagicMock()
        mock_client.messages.create.return_value = _mock_transactions_response()

        import app.engines.screenshot_extract as mod
        monkeypatch.setattr(mod, "SCREENSHOT_EXTRACT_ENABLED", True)

        with patch("app.integrations.anthropic_client.get_anthropic_client", return_value=mock_client):
            result = mod.extract_portfolio_from_screenshot(b"fake_png_bytes", "image/png")

        assert result["ok"] is True
        assert result["format"] == "transactions"
        assert result["row_count"] == 2
        assert result["rows"][0]["action"] == "buy"
        assert result["rows"][1]["trade_date"] == "2025-09-01"

    def test_feature_disabled(self, monkeypatch):
        """When feature is disabled, returns skipped."""
        import app.engines.screenshot_extract as mod
        monkeypatch.setattr(mod, "SCREENSHOT_EXTRACT_ENABLED", False)

        result = mod.extract_portfolio_from_screenshot(b"fake_png_bytes", "image/png")

        assert result["ok"] is True
        assert result["skipped"] is True
        assert result["reason"] == "feature_disabled"

    def test_no_tool_use_in_response(self, monkeypatch):
        """Claude returns text only (no tool call) → error result."""
        mock_client = MagicMock()
        mock_client.messages.create.return_value = _mock_no_tool_response()

        import app.engines.screenshot_extract as mod
        monkeypatch.setattr(mod, "SCREENSHOT_EXTRACT_ENABLED", True)

        with patch("app.integrations.anthropic_client.get_anthropic_client", return_value=mock_client):
            result = mod.extract_portfolio_from_screenshot(b"fake_png_bytes", "image/png")

        assert result["ok"] is False
        assert "extract" in result["error"].lower() or "image" in result["error"].lower()

    def test_api_exception(self, monkeypatch):
        """If the Anthropic API raises, engine catches and returns error dict."""
        mock_client = MagicMock()
        mock_client.messages.create.side_effect = RuntimeError("API timeout")

        import app.engines.screenshot_extract as mod
        monkeypatch.setattr(mod, "SCREENSHOT_EXTRACT_ENABLED", True)

        with patch("app.integrations.anthropic_client.get_anthropic_client", return_value=mock_client):
            result = mod.extract_portfolio_from_screenshot(b"fake_png_bytes", "image/png")

        assert result["ok"] is False
        assert "API timeout" in result["error"]
