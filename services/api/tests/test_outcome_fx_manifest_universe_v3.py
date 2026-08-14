import copy
import inspect

import pytest

from app.fund_policy.outcome_fx_manifest_universe_v3 import (
    ENDPOINT_QUERY, FXRunActivationClosed, REGISTRY_HASH,
    _select_complete_universe_for_synthetic_test,
    execute_authorized_outcome_fx_reconciliation,
)

DATES = ("2025-11-28", "2025-12-31")

def _row(day, **changes):
    row={"research_profile_id":"account_independent_v1","source_registry_hash":REGISTRY_HASH,"source_id":"fred_alfred","series_id":"DEXUSEU","observation_date":day,"available_at":"2026-01-02T12:00:00+00:00","retrieved_at":"2026-01-03T12:00:00+00:00","release_id":"17","revision_id":f"r-{day}","value":"1.05","source_payload_hash":"1"*64}
    row.update(changes);return row

def test_public_entrypoint_has_no_arguments_and_fails_before_database_access(monkeypatch):
    assert tuple(inspect.signature(execute_authorized_outcome_fx_reconciliation).parameters)==()
    monkeypatch.delenv("DATABASE_URL",raising=False)
    with pytest.raises(FXRunActivationClosed,match="remains closed"):
        execute_authorized_outcome_fx_reconciliation()

def test_query_is_unlimited_fixed_scope_and_ordered():
    assert "LIMIT" not in ENDPOINT_QUERY.upper() and "OFFSET" not in ENDPOINT_QUERY.upper()
    for token in ("research_profile_id = :research_profile_id","source_registry_hash = :source_registry_hash","observation_date IN :observation_dates","available_at <= :manifest_cutoff","retrieved_at <= :manifest_cutoff","ORDER BY observation_date"):
        assert token in ENDPOINT_QUERY

def test_complete_two_endpoint_universe_selects_latest_and_emits_proof():
    rows=[_row(DATES[0],available_at="2025-12-01T00:00:00+00:00",revision_id="old",value="1.01",source_payload_hash="0"*64),_row(DATES[0]),_row(DATES[1])]
    result=_select_complete_universe_for_synthetic_test(rows,requested_dates=DATES)
    assert tuple(result)==DATES
    assert result[DATES[0]]["proof"]["complete_candidate_count"]==2
    assert result[DATES[0]]["proof"]["distinct_revision_id_count_at_latest_available_at"]==1

def test_distinct_revision_ids_at_latest_available_abstain():
    rows=[_row(DATES[0],revision_id="a"),_row(DATES[0],revision_id="b",source_payload_hash="2"*64),_row(DATES[1])]
    with pytest.raises(ValueError,match="ambiguous latest revision IDs"):_select_complete_universe_for_synthetic_test(rows,requested_dates=DATES)

def test_same_revision_conflicting_content_abstains():
    rows=[_row(DATES[0]),_row(DATES[0],value="1.06",source_payload_hash="2"*64),_row(DATES[1])]
    with pytest.raises(ValueError,match="conflicting winning semantic"):_select_complete_universe_for_synthetic_test(rows,requested_dates=DATES)

def test_exact_semantic_duplicate_selects_minimum_retrieval():
    later=_row(DATES[0],retrieved_at="2026-01-04T00:00:00+00:00");earlier=_row(DATES[0],retrieved_at="2026-01-03T00:00:00+00:00")
    result=_select_complete_universe_for_synthetic_test([later,earlier,_row(DATES[1])],requested_dates=DATES)
    assert result[DATES[0]]["proof"]["winning_revision_row_count"]==2
    assert result[DATES[0]]["proof"]["selected_retrieved_at"]==earlier["retrieved_at"]

@pytest.mark.parametrize("change",[{"research_profile_id":"other"},{"source_registry_hash":"0"*64},{"source_id":"other"},{"series_id":"OTHER"},{"observation_date":"2025-12-30"},{"available_at":"2026-08-07T00:00:00+00:00"},{"retrieved_at":"2026-08-07T00:00:00+00:00"},{"revision_id":""},{"source_payload_hash":"bad"},{"value":"nan"},{"value":"0"}])
def test_scope_cutoff_lineage_and_value_attacks_fail(change):
    rows=[_row(DATES[0],**change),_row(DATES[1])]
    with pytest.raises(ValueError):_select_complete_universe_for_synthetic_test(rows,requested_dates=DATES)

def test_missing_endpoint_unsorted_dates_and_extra_fields_fail():
    with pytest.raises(ValueError):_select_complete_universe_for_synthetic_test([_row(DATES[0])],requested_dates=DATES)
    with pytest.raises(ValueError):_select_complete_universe_for_synthetic_test([_row(DATES[0]),_row(DATES[1])],requested_dates=tuple(reversed(DATES)))
    row=copy.deepcopy(_row(DATES[0]));row["extra"]=False
    with pytest.raises(ValueError):_select_complete_universe_for_synthetic_test([row,_row(DATES[1])],requested_dates=DATES)
