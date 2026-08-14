"""Dormant launcher for the accepted FX authenticated-runtime v25 construction."""


ACTIVATION_PROPOSAL_SHA256: str | None = None
OWNER_RUN_ACCEPTANCE_SHA256: str | None = None


def main() -> None:
    if ACTIVATION_PROPOSAL_SHA256 is None or OWNER_RUN_ACCEPTANCE_SHA256 is None:
        raise RuntimeError("FX authenticated runtime v25 activation remains closed")
    from app.fund_policy.outcome_fx_authenticated_runtime_v1 import launch_authenticated_runtime

    launch_authenticated_runtime()


if __name__ == "__main__":
    main()
