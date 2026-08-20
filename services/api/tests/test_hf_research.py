from app.fund_policy.hf_research import (
    answer_equivalent,
    bm25_rank,
    canonical_repo_record,
    content_sanity,
    interval_score,
    horizon_last_residuals,
    horizon_origin_slices,
    mean_absolute_change_scale,
    normalized_accession,
    quantile_coverage,
    residual_quantiles,
    retrieval_metrics,
    truncate_words,
    values_close,
)


def test_canonical_repo_record_requires_commit_and_reports_loading_risk():
    out = canonical_repo_record({
        "id": "owner/repo", "sha": "a" * 40, "cardData": {"license": "apache-2.0"},
        "siblings": [{"rfilename": "model.safetensors"}, {"rfilename": "loader.py"}],
    }, kind="model")
    assert out["revision"] == "a" * 40
    assert out["safe_weight_files"] == ["model.safetensors"]
    assert out["executable_files"] == ["loader.py"]


def test_bm25_and_metrics_are_deterministic():
    docs = ["cash and equivalents were 100", "revenue increased to 200", "gold price"]
    ranking = bm25_rank("what was revenue", docs)
    assert ranking[0] == 1
    out = retrieval_metrics([ranking], [1])
    assert out["recall_at_1"] == 1.0
    assert out["mrr"] == 1.0


def test_financial_answer_equivalence_handles_units_and_percent():
    assert answer_equivalent("$1.577 billion", "$1577 million")
    assert not answer_equivalent("$1.577 million", "$1.577 billion")
    assert answer_equivalent("The answer is $1,577 million in FY2018", "$1577.00", unit_hint="million")
    assert answer_equivalent("12.5%", "0.125")
    assert not answer_equivalent("12.5%", "15%")
    assert not answer_equivalent("The total is $1,171 million, including $670 million of guarantees", "$670")
    assert not answer_equivalent("Yes, it increased", "Yes, it decreased")
    assert not answer_equivalent("Revenue was 999", "Revenue was 100")
    assert not answer_equivalent("Revenue was lower at 100", "Revenue was higher at 100")
    assert not answer_equivalent("The total includes 100", "The total excludes 100")
    assert not answer_equivalent("Revenue was not more than 100", "Revenue was more than 100")
    assert not answer_equivalent("Revenue was smaller at 100", "Revenue was larger at 100")
    assert not answer_equivalent("Boeing's customers in FY2022 were airlines", "Boeing's customers in FY2022 included airlines and the US government, which supplied 40% of revenue")


def test_content_sanity_and_pit_helpers():
    out = content_sanity([
        {"d": "2020-01-01", "x": -1.0}, {"d": "2021-01-01", "x": 2.0},
    ], numeric_fields=["x"], date_fields=["d"])
    assert out["numeric"]["x"]["negative"] == 1
    assert out["dates"]["d"]["max"] == "2021-01-01"
    assert normalized_accession("0001-22-000003") == "000122000003"
    assert values_close(100.0, 100.0000001)


def test_interval_scoring_and_coverage():
    assert interval_score(0.0, -1.0, 1.0) == 2.0
    assert interval_score(2.0, -1.0, 1.0) > 2.0
    assert quantile_coverage([0.0, 2.0], [-1.0, -1.0], [1.0, 1.0]) == 0.5


def test_common_corpus_truncation_and_residual_intervals():
    assert truncate_words("a  b\nc d", 3) == "a b c"
    lower, upper = residual_quantiles(range(-20, 21))
    assert lower < 0 < upper
    assert horizon_last_residuals([1, 2, 4, 8], 2) == [3.0, 6.0]
    assert horizon_origin_slices(6, 2, 3) == [(4, 3), (5, 4)]
    assert mean_absolute_change_scale([1, 2, 4]) == 1.5
