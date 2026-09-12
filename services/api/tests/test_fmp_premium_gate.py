"""FMP entitlement (register items 2 and 19): the two segmentation endpoints are
not requested on the current plan, and a 402 for a symbol is remembered per
(path, symbol) so the same pair is not requested again in the process."""
from __future__ import annotations

from app.integrations import fmp


class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text
    def json(self):
        return self._payload


def test_segmentation_is_not_requested_when_the_flag_is_off(monkeypatch):
    calls = []
    monkeypatch.setattr(fmp, "_api_key", lambda: "k")
    monkeypatch.setattr(fmp, "FMP_PREMIUM_ENDPOINTS_ENABLED", False)
    monkeypatch.setattr(fmp, "_throttle", lambda: None)
    monkeypatch.setattr(fmp.requests, "get", lambda url, params=None, timeout=None: (calls.append(url), _Resp(200, [{"ok": 1}]))[1])
    fmp._denied.clear()
    assert fmp.get_revenue_segmentation("NVDA") is None
    assert fmp.get_geographic_segmentation("NVDA") is None
    assert calls == []                                                             # no network
    assert fmp.get_price_target_consensus("NVDA") == {"ok": 1} and len(calls) == 1  # a plan endpoint still goes out


def test_a_402_is_remembered_per_path_and_symbol(monkeypatch):
    calls = []
    monkeypatch.setattr(fmp, "_api_key", lambda: "k")
    monkeypatch.setattr(fmp, "_throttle", lambda: None)
    def fake_get(url, params=None, timeout=None):
        calls.append((url.rsplit("/", 1)[-1], params.get("symbol")))
        return _Resp(402, text="Premium Query Parameter") if params.get("symbol") == "APPL" else _Resp(200, [{"price": 1}])
    monkeypatch.setattr(fmp.requests, "get", fake_get)
    fmp._denied.clear()
    assert fmp.get_price_target_consensus("APPL") is None and len(calls) == 1
    assert fmp.get_price_target_consensus("APPL") is None and len(calls) == 1        # the pair is remembered
    assert fmp.get_price_target_consensus("NVDA") == {"price": 1} and len(calls) == 2   # the path still works for a real name
    assert ("price-target-consensus", "APPL") in fmp._denied
    fmp._denied.clear()
