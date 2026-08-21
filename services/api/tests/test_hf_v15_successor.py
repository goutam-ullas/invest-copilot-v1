from scripts.build_hf_v15_hard_benchmark import chunks
from scripts.run_hf_v15_haiku import answer_correct, citation_support_correct, observed_numbers, strict_bool, support_metrics
from scripts.run_hf_v15_pit_diagnosis import classify, fiscal_focus


def test_chunks_merge_tiny_tail():
    result = chunks(" ".join(f"w{i}" for i in range(386)), size=220, overlap=55)
    assert min(len(value.split()) for value in result) >= 60
    assert max(len(value.split()) for value in result) <= 220


def test_haiku_grading_handles_strict_boolean_and_parenthetical_decline():
    assert strict_bool("true") is True
    assert strict_bool(False) is False
    assert -8.0 in observed_numbers("Greater China was 66,952 million, (8)% lower")
    question = {
        "expected_numbers": [66952, -8], "required_terms": ["greater china"],
        "must_abstain": False,
    }
    assert answer_correct(question, "Greater China was 66,952 million, (8)% lower", False)
    assert answer_correct({"must_abstain": True}, "", True)


def test_complete_support_metrics_require_every_gold_document():
    out = support_metrics([[1, 2, 3], [4, 6, 5]], [{1, 2}, {4, 5}], ks=(1, 2, 3))
    assert out["all_support_recall_at_1"] == 0.0
    assert out["all_support_recall_at_2"] == 0.5
    assert out["all_support_recall_at_3"] == 1.0


def test_citation_requires_the_supporting_passage_not_merely_the_filing():
    question = {"gold_doc_ids": [7], "support_terms": {"7": ["revenue 100", "income 20"]}}
    passages = {
        "7:0": {"doc_id": 7, "text": "revenue 100 and income 20"},
        "7:1": {"doc_id": 7, "text": "operating expenses were 80"},
    }
    assert citation_support_correct(question, ["7:0"], passages)
    assert not citation_support_correct(question, ["7:1"], passages)


def test_pit_calendar_period_is_not_misread_as_issuer_fiscal_focus():
    assert fiscal_focus("2009Q2") is None
    assert fiscal_focus("FY2009") == "FY"
    row = {"knowledge_date": "2009-07-22", "form": "10-Q", "fiscal_period": "2009Q2"}
    exact = [{"value": 10.0, "filed": "2009-07-22", "unit": "USD", "form": "10-Q", "fp": "Q3", "frame": None}]
    assert classify(10.0, row, "revenue", exact, exact, exact) == "VALUE_DATE_UNIT_FORM_JOIN_MATCH_CONTEXT_UNVERIFIED"
