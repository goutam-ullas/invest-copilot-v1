from app.evals import trust_shrink_overlay_sweep as sweep
from app.evals import journal_trust_shrink_overlay as journal


def test_attach_trust_scores_interpolates_from_notch_to_candidate():
    rows = [
        {"notch_proxy_z": 1.0, "pod_substrate_gate_z": 3.0},
        {"notch_proxy_z": -1.0, "pod_substrate_gate_z": -3.0},
    ]

    keys = sweep._attach_trust_scores(
        rows, ("pod_substrate_gate",), (0.0, 0.25, 1.0))

    assert keys == [
        "trust_pod_substrate_gate_lambda_0.00",
        "trust_pod_substrate_gate_lambda_0.25",
        "trust_pod_substrate_gate_lambda_1.00",
    ]
    assert rows[0]["trust_pod_substrate_gate_lambda_0.00"] == 1.0
    assert rows[0]["trust_pod_substrate_gate_lambda_0.25"] == 1.5
    assert rows[0]["trust_pod_substrate_gate_lambda_1.00"] == 3.0
    assert rows[1]["trust_pod_substrate_gate_lambda_0.25"] == -1.5


def test_leave_one_anchor_out_selects_on_train_only():
    rows = []
    for anchor in ("2021-01-04", "2022-01-03", "2023-01-03"):
        for i, realized in enumerate((0.1, 0.2, 0.3), start=1):
            rows.append({
                "anchor": anchor,
                "sector": "Tech",
                "realized_180": realized,
                "notch_proxy_z": float(4 - i),
                "pod_proxy_z": float(i),
            })
    keys = sweep._attach_trust_scores(rows, ("pod_proxy",), (0.0, 1.0))

    res = sweep._leave_one_anchor_out(rows, keys, 180)

    assert res["pooled_rank_ic"] == 1.0
    assert res["sign_test"]["positive"] == 3
    assert res["selected_signal_frequency"] == [
        {"signal": "trust_pod_proxy_lambda_1.00", "count": 3}
    ]


def test_trust_journal_rows_skip_missing_signal(monkeypatch):
    class Conn:
        pass

    rows = [
        {"symbol": "AAA", "anchor": "2020-01-02", "sector": "Tech",
         "trust_pod_regime_gate_lambda_0.75": 1.2},
        {"symbol": "BBB", "anchor": "2020-01-02", "sector": "Tech",
         "trust_pod_regime_gate_lambda_0.75": None},
    ]

    monkeypatch.setattr(journal.diag, "_load_rows",
                        lambda *args, **kwargs: rows)
    monkeypatch.setattr(journal.diag, "_attach_anchor_transforms",
                        lambda rows: None)
    monkeypatch.setattr(journal.trust, "_attach_trust_scores",
                        lambda rows, candidates, lambdas: None)
    monkeypatch.setattr(journal, "_spot_by_cell",
                        lambda *args, **kwargs: {("AAA", "2020-01-02"): 10.0})
    monkeypatch.setattr(journal.ri, "_resolve_hash",
                        lambda conn, h, region: h)

    out = journal._rows_for_trust_signal(
        Conn(),
        symbols=["AAA", "BBB"],
        anchors=["2020-01-02"],
        region="us",
        baseline_hash="base",
        pod_hash="pod",
        signal_key=journal.DEFAULT_SIGNAL,
    )

    assert len(out) == 1
    assert out[0]["symbol"] == "AAA"
    assert out[0]["trust_score"] == 1.2
    assert out[0]["spot"] == 10.0
    assert out[0]["source_seat_id"] == (
        "analyst_pod_substrate_trust_regime_lambda075")
