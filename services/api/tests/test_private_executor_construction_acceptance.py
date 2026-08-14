from app.fund_policy.private_executor_construction_acceptance import load_and_validate


def test_owner_acceptance_opens_construction_only():
    assert load_and_validate() == {"valid": True, "executor_construction": True, "private_access": False, "real_execution": False, "result_use": False, "trades": False}
