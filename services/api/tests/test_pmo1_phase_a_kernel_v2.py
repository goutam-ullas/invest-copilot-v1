from calendar import monthrange
from dataclasses import replace
from datetime import date, timedelta
import math

import pytest

from app.fund_policy import pmo1_phase_a_kernel_v2 as kernel


def _row(series, observed, start, end, value):
    return kernel.VintageObservation(
        series, date.fromisoformat(observed), date.fromisoformat(start),
        date.fromisoformat(end), value,
    )


def _monthly_rows(series, origin_old="100", origin_new="120", target="130"):
    return [
        _row(series, "2019-01-01", "2019-01-01", "9999-12-31", "100"),
        _row(series, "2020-01-01", "2020-01-01", "2020-12-31", origin_old),
        _row(series, "2020-01-01", "2021-01-01", "9999-12-31", origin_new),
        _row(series, "2021-01-01", "2021-01-01", "9999-12-31", target),
    ]


def test_origin_and_target_monthly_vintages_are_separate_and_origin_is_frozen():
    outcome = kernel.construct_oos_outcome(
        _monthly_rows("INDPRO", origin_old="110", origin_new="200", target="130"),
        "growth_lower", "F2", date(2020, 1, 31),
    )
    assert outcome is not None
    assert outcome.origin_measure == pytest.approx(10.0)
    assert outcome.target_measure == pytest.approx(-35.0)
    assert outcome.label == 1


def test_inflation_formula_and_strict_tie_rule():
    outcome = kernel.construct_oos_outcome(
        _monthly_rows("CPIAUCSL", origin_old="110", origin_new="120", target="132"),
        "inflation_higher", "F2", date(2020, 1, 31),
    )
    assert outcome is not None
    assert outcome.origin_measure == pytest.approx(10.0)
    assert outcome.target_measure == pytest.approx(10.0)
    assert outcome.label == 0


def test_zero_denominator_and_nonunique_vintage_are_unresolved():
    rows = _monthly_rows("INDPRO")
    rows[0] = _row("INDPRO", "2019-01-01", "2019-01-01", "9999-12-31", "0")
    assert kernel.construct_oos_outcome(rows, "growth_lower", "F2", date(2020, 1, 31)) is None
    rows = _monthly_rows("INDPRO")
    rows.append(_row("INDPRO", "2020-01-01", "2020-01-01", "2020-12-31", "111"))
    assert kernel.construct_oos_outcome(rows, "growth_lower", "F2", date(2020, 1, 31)) is None


def test_credit_outcome_resolves_without_any_credit_feature_input():
    rows = [
        _row("BAMLH0A0HYM2", "2020-01-15", "2020-01-15", "9999-12-31", "3"),
        _row("BAMLH0A0HYM2", "2021-01-20", "2021-01-20", "9999-12-31", "4"),
    ]
    outcome = kernel.construct_oos_outcome(rows, "credit_wider", "F2", date(2020, 1, 31))
    assert outcome is not None and outcome.label == 1
    assert outcome.origin_measure == 300.0 and outcome.target_measure == 400.0
    components = {"M_credit_HYOAS": None}
    pool_components = {"M_credit_HYOAS": None, "M_real_yield": 0.7}
    assert kernel.candidate_probability(kernel.CANDIDATES[0], "credit_wider", components, 0.4) is None
    assert kernel.candidate_probability(kernel.CANDIDATES[1], "credit_wider", pool_components, 0.4) is not None
    assert kernel.candidate_probability(kernel.CANDIDATES[2], "credit_wider", pool_components, 0.4) is not None


def test_real_yield_requires_shared_dates_and_no_one_leg_fallback():
    rows = [
        _row("DGS10", "2020-01-30", "2020-01-30", "9999-12-31", "2"),
        _row("T10YIE", "2020-01-30", "2020-01-30", "9999-12-31", "1"),
        _row("DGS10", "2021-01-29", "2021-01-29", "9999-12-31", "3"),
    ]
    assert kernel.construct_oos_outcome(rows, "real_yield_higher", "F2", date(2020, 1, 31)) is None
    rows.append(_row("T10YIE", "2021-01-29", "2021-01-29", "9999-12-31", "1"))
    outcome = kernel.construct_oos_outcome(rows, "real_yield_higher", "F2", date(2020, 1, 31))
    assert outcome is not None and outcome.label == 1


def test_maturity_cutoff_boundary_is_inclusive():
    outcome = kernel.construct_oos_outcome(_monthly_rows("INDPRO"), "growth_lower", "F2", date(2020, 1, 31))
    assert outcome is not None
    assert kernel.label_matured(outcome, outcome.resolution_cutoff) is True
    assert kernel.label_matured(outcome, date.fromordinal(outcome.resolution_cutoff.toordinal() - 1)) is False
    matured = kernel.construct_matured_training_outcome(
        _monthly_rows("INDPRO"), "growth_lower", "F3", date(2020, 1, 31),
    )
    assert matured == outcome
    with pytest.raises(kernel.PMO1PhaseAError, match="exact fold"):
        kernel.construct_matured_training_outcome(
            _monthly_rows("INDPRO"), "growth_lower", "F1", date(2020, 1, 31),
        )


def test_fold_climatology_class_floor_and_formula():
    assert kernel._fold_climatology([0] * 5 + [1] * 5) == 0.5
    assert kernel._fold_climatology([0] * 4 + [1] * 6) is None
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel._fold_climatology([0, 2] * 5)
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel._fold_climatology([False] * 5 + [True] * 5)


def test_component_fit_predicts_and_zero_variance_abstains():
    values = [str(item) for item in range(20)]
    labels = [0] * 10 + [1] * 10
    model = kernel._fit_logistic_component(values, labels, 0.5)
    assert model is not None
    assert model.predict("19") > model.predict("0")
    assert kernel._fit_logistic_component(["1"] * 20, labels, 0.5) is None


def test_component_class_floor_decimal_and_nonfinite_fail_closed():
    assert kernel._fit_logistic_component([str(item) for item in range(10)], [0] * 4 + [1] * 6, 0.5) is None
    assert kernel._fit_logistic_component(["NaN"] + [str(item) for item in range(1, 20)], [0] * 10 + [1] * 10, 0.5) is None
    with pytest.raises(kernel.PMO1PhaseAError, match="component rows"):
        kernel._fit_logistic_component([str(item) for item in range(20)], [False] * 10 + [True] * 10, 0.5)
    assert kernel._fit_logistic_component([" 1"] + [str(item) for item in range(1, 20)], [0] * 10 + [1] * 10, 0.5) is None
    assert kernel._fit_logistic_component(["1e0"] + [str(item) for item in range(1, 20)], [0] * 10 + [1] * 10, 0.5) is None
    for noncanonical in ("1.0", "1.00", "-0", "0.0"):
        assert kernel._fit_logistic_component(
            [noncanonical] + [str(item) for item in range(1, 20)],
            [0] * 10 + [1] * 10, 0.5,
        ) is None


def test_singular_Hessian_and_exp_exception_abstain(monkeypatch):
    values = [str(item) for item in range(20)]
    labels = [0] * 10 + [1] * 10
    original_sigmoid = kernel.stable_sigmoid
    monkeypatch.setattr(kernel, "stable_sigmoid", lambda _value: 1.0)
    assert kernel._fit_logistic_component(values, labels, 0.5) is None
    monkeypatch.setattr(kernel, "stable_sigmoid", original_sigmoid)
    monkeypatch.setattr(kernel.math, "exp", lambda _value: (_ for _ in ()).throw(OverflowError()))
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel.stable_sigmoid(1.0)


def test_iteration_100_convergence_boundary_is_inclusive():
    assert kernel.newton_converged(1e-12, -1e-12, 100) is True
    assert kernel.newton_converged(1.0000001e-12, 0.0, 100) is False
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel.newton_converged(0.0, 0.0, 101)


def test_stable_sigmoid_raw_and_export_clipping():
    assert kernel.stable_sigmoid(1000.0) == 1.0
    assert kernel.stable_sigmoid(-1000.0) == 0.0
    assert kernel.candidate_probability(
        kernel.CANDIDATES[0], "growth_lower", {"M_growth_INDPRO": 1.0}, 0.5,
    ) == 0.99
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel.stable_sigmoid(math.inf)


def test_C2_fixed_denominator_and_C3_identity_missing_slot():
    components = {"M_credit_HYOAS": None, "M_real_yield": 0.8}
    assert kernel.candidate_probability(kernel.CANDIDATES[1], "credit_wider", components, 0.4) == pytest.approx(0.6)
    c3 = kernel.candidate_probability(kernel.CANDIDATES[2], "credit_wider", components, 0.4)
    expected = kernel.stable_sigmoid(math.log(0.4 / 0.6) + 0.5 * (math.log(0.8 / 0.2) - math.log(0.4 / 0.6)))
    assert c3 == pytest.approx(expected)


def test_candidate_registry_rejects_wrong_slots_and_credit_bypass():
    with pytest.raises(kernel.PMO1PhaseAError, match="slot universe"):
        kernel.candidate_probability(kernel.CANDIDATES[1], "credit_wider", {"M_real_yield": 0.8}, 0.4)
    with pytest.raises(kernel.PMO1PhaseAError, match="credit component"):
        kernel.candidate_probability(
            kernel.CANDIDATES[0], "credit_wider", {"M_credit_HYOAS": 0.8}, 0.4,
        )
    with pytest.raises(kernel.PMO1PhaseAError, match="probability type"):
        kernel.candidate_probability(
            kernel.CANDIDATES[0], "growth_lower", {"M_growth_INDPRO": True}, 0.4,
        )


def test_status_precedence_unresolved_then_unscoreable_then_abstain_then_probability():
    unresolved = kernel.score_row("x", "F1", None, 0.8, 0.5)
    unscoreable = kernel.score_row("x", "F1", 1, None, None)
    abstain = kernel.score_row("x", "F1", 1, None, 0.5)
    probability = kernel.score_row("x", "F1", 1, 0.8, 0.5)
    assert unresolved.status == "UNRESOLVED_LABEL" and unresolved.paired_skill is None
    assert unscoreable.status == "UNSCOREABLE_CLIMATOLOGY" and unscoreable.label == 1 and unscoreable.null_probability is None
    assert abstain.status == "ABSTAIN" and abstain.paired_skill == 0.0
    assert probability.status == "PROBABILITY" and probability.paired_skill > 0.0
    with pytest.raises(kernel.PMO1PhaseAError, match="candidate probability"):
        kernel.score_row("x", "F1", 1, 0.8, None)


def _cell_rows(abstain_every=0):
    rows = []
    index = 0
    for fold in kernel.FOLDS:
        for month in range(24):
            candidate = None if abstain_every and index % abstain_every == 0 else 0.8
            rows.append(kernel.score_row(f"{index:03d}", fold, 1, candidate, 0.5))
            index += 1
    return rows


def test_common_mask_counts_abstentions_as_zero_skill():
    panel = _family_panel()
    panel[kernel.CELL_ORDER[0]] = [
        kernel.score_row(origin, fold, 1, None if index % 4 == 0 else 0.8, 0.5)
        for index, (fold, origin) in enumerate(kernel.OUTER_ORIGINS)
    ]
    result = kernel.evaluate_family(panel, _training_rows())[kernel.CELL_ORDER[0]]
    assert result.common_mask_count == 72
    assert result.probability_count == 54
    assert result.selectable is True
    assert result.mean_skill == pytest.approx((54 * (0.25 - 0.04)) / 72)


def test_invalid_climatology_is_excluded_and_preserves_twelve_cells():
    training = _training_rows()
    claim = "credit_wider"
    training[claim] = [replace(row, label=None) for row in training[claim]]
    panel = _family_panel()
    for candidate in kernel.CANDIDATES:
        cell = f"{claim}__{candidate}"
        panel[cell] = [
            kernel.score_row(origin, fold, 1, None, None)
            for fold, origin in kernel.OUTER_ORIGINS
        ]
    results = kernel.evaluate_family(panel, training)
    assert set(results) == set(kernel.CELL_ORDER)
    for candidate in kernel.CANDIDATES:
        result = results[f"{claim}__{candidate}"]
        assert result.common_mask_count == 0
        assert result.probability_count == 0
        assert result.mean_skill == 0.0
        assert result.raw_p == 1.0
        assert result.selectable is False


def test_invalid_climatology_mask_must_match_all_three_candidates():
    training = _training_rows()
    claim = "credit_wider"
    training[claim] = [replace(row, label=None) for row in training[claim]]
    panel = _family_panel()
    for candidate in kernel.CANDIDATES:
        cell = f"{claim}__{candidate}"
        panel[cell] = [kernel.score_row(origin, fold, 1, None, None) for fold, origin in kernel.OUTER_ORIGINS]
    fold, origin = kernel.OUTER_ORIGINS[0]
    panel[f"{claim}__{kernel.CANDIDATES[0]}"][0] = kernel.score_row(origin, fold, None, None, None)
    with pytest.raises(kernel.PMO1PhaseAError, match="label mask"):
        kernel.evaluate_family(panel, training)


def test_cell_floor_requires_five_probabilities_in_every_fold():
    panel = _family_panel()
    panel[kernel.CELL_ORDER[0]] = [
        kernel.score_row(origin, fold, 1, None if fold == "F2" else 0.8, 0.5)
        for fold, origin in kernel.OUTER_ORIGINS
    ]
    result = kernel.evaluate_family(panel, _training_rows())[kernel.CELL_ORDER[0]]
    assert result.selectable is False and result.raw_p == 1.0


def _family_panel():
    panel = {}
    for cell in kernel.CELL_ORDER:
        panel[cell] = [
            kernel.score_row(origin, fold, 1, 0.8, 0.5)
            for fold, origin in kernel.OUTER_ORIGINS
        ]
    return panel


def _shift_month(period, offset):
    ordinal = period[0] * 12 + period[1] - 1 + offset
    return ordinal // 12, ordinal % 12 + 1


def _training_rows():
    output = {}
    for claim in kernel.CLAIMS:
        modules = tuple(dict.fromkeys(
            module
            for candidate in kernel.CANDIDATES
            for module in kernel.SLOTS[candidate][claim]
        ))
        rows = []
        for index, origin in enumerate(kernel.TRAINING_ORIGINS):
            reference = (origin.year, origin.month)
            target = _shift_month(reference, 12)
            resolution = date(target[0], target[1], monthrange(*target)[1]) + timedelta(days=120)
            for module in modules:
                rejected = module == "M_credit_HYOAS"
                rows.append(kernel.TrainingRow(
                    origin, claim, module, reference, resolution,
                    None if index == 104 else index % 2,
                    "ABSTAIN" if rejected else "AVAILABLE",
                    None if rejected else str(index + 1),
                ))
        output[claim] = rows
    return output


def test_family_evaluator_requires_complete_ordered_common_mask():
    panel = _family_panel()
    results = kernel.evaluate_family(panel, _training_rows())
    assert set(results) == set(kernel.CELL_ORDER)
    assert all(result.common_mask_count == 72 for result in results.values())
    bad = _family_panel()
    bad[kernel.CELL_ORDER[0]][0], bad[kernel.CELL_ORDER[0]][1] = bad[kernel.CELL_ORDER[0]][1], bad[kernel.CELL_ORDER[0]][0]
    with pytest.raises(kernel.PMO1PhaseAError, match="identity"):
        kernel.evaluate_family(bad, _training_rows())


def test_family_evaluator_rejects_candidate_specific_label_masks_and_tampering():
    panel = _family_panel()
    cell = f"growth_lower__{kernel.CANDIDATES[0]}"
    fold, origin = kernel.OUTER_ORIGINS[0]
    panel[cell][0] = kernel.score_row(origin, fold, None, None, None)
    with pytest.raises(kernel.PMO1PhaseAError, match="label mask"):
        kernel.evaluate_family(panel, _training_rows())
    panel = _family_panel()
    original = panel[kernel.CELL_ORDER[0]][0]
    panel[kernel.CELL_ORDER[0]][0] = kernel.ScoreRow(
        original.origin, original.fold_id, original.status, original.label,
        original.candidate_probability, original.null_probability,
        original.candidate_brier, original.null_brier, 99.0,
    )
    with pytest.raises(kernel.PMO1PhaseAError, match="arithmetic"):
        kernel.evaluate_family(panel, _training_rows())


def test_family_evaluator_recomputes_fold_climatology():
    panel = {
        cell: [
            kernel.score_row(origin, fold, 1, 0.8, 0.4)
            for fold, origin in kernel.OUTER_ORIGINS
        ] for cell in kernel.CELL_ORDER
    }
    with pytest.raises(kernel.PMO1PhaseAError, match="fold climatology"):
        kernel.evaluate_family(panel, _training_rows())


def test_only_guarded_outcome_constructors_are_exported():
    assert "construct_claim_outcome" not in kernel.__all__
    assert "construct_oos_outcome" in kernel.__all__
    assert "construct_matured_training_outcome" in kernel.__all__
    assert "fold_climatology" not in kernel.__all__
    assert "fit_logistic_component" not in kernel.__all__


def test_training_panel_rejects_missing_duplicate_reordered_and_oos_origins():
    panel = _training_rows()
    claim = "growth_lower"
    missing = {key: list(value) for key, value in panel.items()}
    missing[claim].pop()
    with pytest.raises(kernel.PMO1PhaseAError, match="cardinality"):
        kernel.fold_climatology_from_training(missing, claim, "F1")
    reordered = {key: list(value) for key, value in panel.items()}
    reordered[claim][0], reordered[claim][1] = reordered[claim][1], reordered[claim][0]
    with pytest.raises(kernel.PMO1PhaseAError, match="identity"):
        kernel.fold_climatology_from_training(reordered, claim, "F1")
    oos = {key: list(value) for key, value in panel.items()}
    oos[claim][-1] = replace(oos[claim][-1], origin=date(2021, 9, 30))
    with pytest.raises(kernel.PMO1PhaseAError, match="identity"):
        kernel.fold_climatology_from_training(oos, claim, "F3")


def test_training_panel_rejects_future_cutoff_and_substituted_module_label():
    panel = _training_rows()
    claim = "growth_lower"
    future = {key: list(value) for key, value in panel.items()}
    future[claim][0] = replace(future[claim][0], resolution_cutoff=date(2099, 1, 1))
    with pytest.raises(kernel.PMO1PhaseAError, match="resolution cutoff"):
        kernel.fold_climatology_from_training(future, claim, "F1")
    substituted = {key: list(value) for key, value in panel.items()}
    substituted[claim][1] = replace(substituted[claim][1], label=1)
    with pytest.raises(kernel.PMO1PhaseAError, match="outcome differs"):
        kernel.fold_climatology_from_training(substituted, claim, "F1")


def test_fold_training_is_intrinsically_expanding_and_component_fit_uses_it():
    panel = _training_rows()
    counts = [
        len(kernel._fold_training_rows(panel, "growth_lower", fold))
        for fold in kernel.FOLDS
    ]
    assert counts[0] < counts[1] < counts[2]
    assert kernel.fold_climatology_from_training(panel, "growth_lower", "F1") == 0.5
    assert kernel.fit_logistic_component_from_training(
        panel, "growth_lower", "F1", "M_growth_INDPRO",
    ) is not None
    assert kernel.fit_logistic_component_from_training(
        panel, "growth_lower", "F1", "M_credit_HYOAS",
    ) is None


def test_bootstrap_is_deterministic_and_wraps_short_series():
    skills = [0.1, -0.1, 0.2, 0.0, 0.3]
    first = kernel.bootstrap_raw_p(kernel.CELL_ORDER[0], skills)
    assert first == kernel.bootstrap_raw_p(kernel.CELL_ORDER[0], skills)
    assert 0.0001 <= first <= 1.0


def test_holm_ties_use_fixed_order_and_stop_after_first_failure():
    raw = {cell: 1.0 for cell in kernel.CELL_ORDER}
    raw[kernel.CELL_ORDER[0]] = 0.001
    raw[kernel.CELL_ORDER[1]] = 0.001
    result = kernel.holm_bonferroni(raw)
    assert result[kernel.CELL_ORDER[0]][1] is True
    assert result[kernel.CELL_ORDER[1]][1] is True
    assert all(not result[cell][1] for cell in kernel.CELL_ORDER[2:])


def _result(skill=0.0, selectable=True):
    return kernel.CellResult(skill, 0.001, 72 if selectable else 0, 72, {fold: 24 for fold in kernel.FOLDS}, selectable)


def test_global_selection_uses_one_candidate_across_claims():
    cells = {cell: _result(0.0) for cell in kernel.CELL_ORDER}
    holm = {cell: (1.0, False) for cell in kernel.CELL_ORDER}
    for claim in kernel.CLAIMS:
        cell = f"{claim}__{kernel.CANDIDATES[1]}"
        cells[cell] = _result(0.2)
    holm[f"growth_lower__{kernel.CANDIDATES[1]}"] = (0.01, True)
    selected, scores = kernel.select_global_candidate(cells, holm)
    assert selected == kernel.CANDIDATES[1]
    assert scores[kernel.CANDIDATES[1]] == pytest.approx(0.2)


def test_all_cells_fail_selects_global_climatology():
    cells = {cell: _result(0.2) for cell in kernel.CELL_ORDER}
    holm = {cell: (1.0, False) for cell in kernel.CELL_ORDER}
    assert kernel.select_global_candidate(cells, holm)[0] == "N0_matched_mask_expanding_climatology"


def test_attempt_id_is_canonical_and_hash_order_sensitive():
    hashes = [f"{index:x}".rjust(64, "0") for index in range(5)]
    assert kernel.attempt_id(hashes) == kernel.attempt_id(list(hashes))
    assert kernel.attempt_id(hashes) != kernel.attempt_id(list(reversed(hashes)))
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel.attempt_id(hashes[:4])


def test_state_machine_allows_sealed_restart_but_no_second_acquisition():
    assert kernel.transition_allowed("OUTCOMES_SEALED", "OUTCOMES_SEALED") is True
    assert kernel.transition_allowed("OUTCOMES_SEALED", "RESULT_PENDING") is True
    assert kernel.transition_allowed("OUTCOMES_SEALED", "OUTCOME_SNAPSHOT_PENDING") is False
    assert kernel.transition_allowed("FAILED_AFTER_ACCESS", "PREPARED") is False


def test_protected_holdout_is_rejected():
    assert kernel.phase_a_origin_allowed(date(2023, 8, 31)) is True
    assert kernel.phase_a_origin_allowed(date(2023, 9, 30)) is False
    assert kernel.phase_a_origin_allowed(date(2026, 7, 31)) is False
    assert kernel.phase_a_origin_allowed(date(2020, 1, 15)) is False
    with pytest.raises(kernel.PMO1PhaseAError, match="outside"):
        kernel.construct_oos_outcome([], "growth_lower", "F3", date(2023, 9, 30))


def test_public_payload_rejects_private_or_investment_fields_recursively():
    payload = _public_payload()
    kernel.validate_public_payload(payload)
    with pytest.raises(kernel.PMO1PhaseAError):
        kernel.validate_public_payload({"labels": [0, 1], "outcome_values": [1.2]})
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["active_weight"] = 1
        kernel.validate_public_payload(changed)
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["authority"]["phase_B"] = True
        kernel.validate_public_payload(changed)
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["artifact_hashes"]["unknown"] = "0" * 64
        kernel.validate_public_payload(changed)
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["per_cell"][kernel.CELL_ORDER[0]]["mean_skill"] = 1.1
        kernel.validate_public_payload(changed)
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["per_cell"][kernel.CELL_ORDER[0]]["holm_rejected"] = True
        kernel.validate_public_payload(changed)
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["global_scores"][kernel.CANDIDATES[0]] = 0.5
        changed["selected_global_candidate"] = kernel.CANDIDATES[1]
        kernel.validate_public_payload(changed)
    with pytest.raises(kernel.PMO1PhaseAError):
        changed = _public_payload()
        changed["active_weight"] = False
        kernel.validate_public_payload(changed)


def _public_payload():
    per_cell = {
        cell: {
            "oos_count": 72, "fold_oos_counts": {"F1": 24, "F2": 24, "F3": 24},
            "mean_skill": 0.0, "raw_p": 1.0,
            "holm_adjusted_p": 1.0, "holm_rejected": False,
        } for cell in kernel.CELL_ORDER
    }
    return {
        "artifact": "PMO1_phase_A_v4_public_receipt", "schema_version": "1.0",
        "status": "completed_pending_independent_terminal_review",
        "artifact_hashes": {
            "preregistration_composite": "a" * 64,
            "implementation_review": "b" * 64,
            "private_manifest": "c" * 64,
            "run_state": "d" * 64,
            "outcome_source_manifest": "e" * 64,
            "anchor_acceptance": "f" * 64,
        },
        "row_and_status_counts": {
            "candidate_rows": 864, "selected_rows": 288,
            "PROBABILITY": 864, "ABSTAIN": 0, "UNRESOLVED_LABEL": 0,
            "UNSCOREABLE_CLIMATOLOGY": 0,
        },
        "availability_mask_hashes": {
            "M_growth_INDPRO": "a" * 64, "M_inflation_CPI": "b" * 64,
            "M_credit_HYOAS": "c" * 64, "M_real_yield": "d" * 64,
        },
        "per_cell": per_cell,
        "global_scores": {candidate: 0.0 for candidate in kernel.CANDIDATES},
        "selected_global_candidate": "N0_matched_mask_expanding_climatology",
        "forecast_labels_accessed": True,
        "authority": {"phase_B": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
        "active_weight": 0,
    }
