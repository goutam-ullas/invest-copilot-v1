from datetime import date,datetime,timezone
from decimal import Decimal
import inspect
import pytest
from app.fund_policy.outcome_fx_manifest_universe_v4 import (
    DATASET_HASH, FXRunActivationClosed, MANIFEST_HASH, MANIFEST_ROW_COUNT,
    PROFILE_ID, REGISTRY_HASH, SERIES_ID, SOURCE_ID, _OWNED_TRANSACTION_TOKEN,
    _query_in_owned_repeatable_read_transaction, canonicalize_typed_row,
    execute_authorized_outcome_fx_reconciliation_v4, select_complete_typed_universe,
)

DATES=(date(2025,11,28),date(2025,12,31));VERIFY={"verified":True,"manifest_hash":MANIFEST_HASH,"dataset_hash":DATASET_HASH,"row_count":MANIFEST_ROW_COUNT}
def _row(day,**changes):
 row={"research_profile_id":PROFILE_ID,"source_registry_hash":REGISTRY_HASH,"source_id":SOURCE_ID,"series_id":SERIES_ID,"observation_date":day,"available_at":datetime(2026,1,2,12,tzinfo=timezone.utc),"retrieved_at":datetime(2026,1,3,12,tzinfo=timezone.utc),"release_id":17,"revision_id":f"r-{day}","value":Decimal("1.0500"),"source_payload_hash":"1"*64};row.update(changes);return row
def test_public_entrypoint_no_args_and_closed():
 assert tuple(inspect.signature(execute_authorized_outcome_fx_reconciliation_v4).parameters)==()
 with pytest.raises(FXRunActivationClosed,match="remains closed"):execute_authorized_outcome_fx_reconciliation_v4()
def test_SQLAlchemy_typed_rows_canonicalize_and_proof_binds_universe_snapshot_manifest():
 result=select_complete_typed_universe([_row(DATES[0]),_row(DATES[1])],requested_dates=DATES,snapshot_id="100:100:",manifest_verification=VERIFY)
 proof=result[DATES[0].isoformat()]["proof"]
 assert proof["complete_candidate_count"]==1 and len(proof["complete_candidate_universe_hash"])==64
 assert len(proof["transaction_snapshot_hash"])==len(proof["manifest_verification_result_hash"])==64
def test_datetime_date_decimal_and_string_equivalence():
 typed=_row(DATES[0]);strings={**typed,"observation_date":DATES[0].isoformat(),"available_at":"2026-01-02T12:00:00+00:00","retrieved_at":"2026-01-03T12:00:00Z","release_id":"17","value":"1.05"}
 assert canonicalize_typed_row(typed)==canonicalize_typed_row(strings)
@pytest.mark.parametrize("change",[{"value":True},{"value":Decimal("NaN")},{"value":0},{"available_at":datetime(2026,8,7,tzinfo=timezone.utc)},{"retrieved_at":datetime(2026,8,7,tzinfo=timezone.utc)},{"observation_date":date(2025,12,30)},{"revision_id":""}])
def test_typed_scope_attacks_fail(change):
 with pytest.raises(ValueError):select_complete_typed_universe([_row(DATES[0],**change),_row(DATES[1])],requested_dates=DATES,snapshot_id="s",manifest_verification=VERIFY)
def test_multiple_latest_revisions_and_semantic_conflicts_abstain():
 with pytest.raises(ValueError,match="ambiguous"):select_complete_typed_universe([_row(DATES[0],revision_id="a"),_row(DATES[0],revision_id="b",source_payload_hash="2"*64),_row(DATES[1])],requested_dates=DATES,snapshot_id="s",manifest_verification=VERIFY)
 with pytest.raises(ValueError,match="conflicts"):select_complete_typed_universe([_row(DATES[0]),_row(DATES[0],value=Decimal("1.06"),source_payload_hash="2"*64),_row(DATES[1])],requested_dates=DATES,snapshot_id="s",manifest_verification=VERIFY)
def test_manifest_snapshot_and_complete_date_universe_attacks_fail():
 with pytest.raises(ValueError):select_complete_typed_universe([_row(DATES[0]),_row(DATES[1])],requested_dates=DATES,snapshot_id="",manifest_verification=VERIFY)
 bad=dict(VERIFY);bad["row_count"]-=1
 with pytest.raises(ValueError):select_complete_typed_universe([_row(DATES[0]),_row(DATES[1])],requested_dates=DATES,snapshot_id="s",manifest_verification=bad)
 with pytest.raises(ValueError):select_complete_typed_universe([_row(DATES[0])],requested_dates=DATES,snapshot_id="s",manifest_verification=VERIFY)
class _Result:
 def __init__(self,scalar=None,rows=None):self.scalar=scalar;self.rows=rows
 def scalar_one(self):return self.scalar
 def mappings(self):return self.rows
class _Conn:
 def __init__(self,isolation="repeatable read",read_only="on"):self.isolation=isolation;self.read_only=read_only;self.calls=[]
 def execute(self,query,params=None):
  sql=str(query);self.calls.append((sql,params))
  if "SHOW transaction_isolation" in sql:return _Result(self.isolation)
  if "SHOW transaction_read_only" in sql:return _Result(self.read_only)
  if "txid_current_snapshot" in sql:return _Result("100:100:")
  return _Result(rows=[_row(DATES[0]),_row(DATES[1])])
def test_owned_token_and_transaction_characteristics_are_mandatory(monkeypatch):
 monkeypatch.setattr("app.fund_policy.outcome_fx_manifest_universe_v4.verify_stored_vintage_manifest",lambda conn,h:VERIFY)
 with pytest.raises(ValueError,match="implementation owned"):_query_in_owned_repeatable_read_transaction(_Conn(),requested_dates=DATES,ownership_token=object())
 for conn in (_Conn(isolation="read committed"),_Conn(read_only="off")):
  with pytest.raises(ValueError,match="repeatable-read read-only"):_query_in_owned_repeatable_read_transaction(conn,requested_dates=DATES,ownership_token=_OWNED_TRANSACTION_TOKEN)
 result=_query_in_owned_repeatable_read_transaction(_Conn(),requested_dates=DATES,ownership_token=_OWNED_TRANSACTION_TOKEN)
 assert tuple(result)==tuple(day.isoformat() for day in DATES)
def test_manifest_failure_stops_before_endpoint_query(monkeypatch):
 conn=_Conn();monkeypatch.setattr("app.fund_policy.outcome_fx_manifest_universe_v4.verify_stored_vintage_manifest",lambda c,h:{"verified":False})
 with pytest.raises(ValueError,match="before endpoint query"):_query_in_owned_repeatable_read_transaction(conn,requested_dates=DATES,ownership_token=_OWNED_TRANSACTION_TOKEN)
 assert not any("FROM fund_macro_source_vintages" in sql for sql,_ in conn.calls)
