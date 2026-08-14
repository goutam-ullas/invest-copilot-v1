"""Dormant entrypoint for a future authenticated wheel-inventory acquisition.

Operational activation is intentionally absent. A later, separately governed
change must supply and bind exact run-authority and resolution evidence.
"""

from app.fund_policy.authenticated_wheel_inventory_acquisition_v1 import (
    ContractError,
    validate_resolution_evidence,
)


class DormantAcquisitionError(ContractError):
    """The acquisition has no accepted external run integration."""


def require_external_run_integration(
    run_authority, resolution_evidence, manifest, ordered_tags
):
    """Validate injected evidence before a future provider operation exists."""
    if any(
        value is None
        for value in (run_authority, resolution_evidence, manifest, ordered_tags)
    ):
        raise DormantAcquisitionError(
            "exact external run authority and resolution evidence are required"
        )
    if type(run_authority) is not dict or run_authority != {
        "accepted": True,
        "single_bounded_run": True,
    }:
        raise DormantAcquisitionError("external run authority is not accepted")
    validate_resolution_evidence(
        resolution_evidence,
        manifest=manifest,
        ordered_tags=ordered_tags,
    )
    raise DormantAcquisitionError("operational activation is absent")


def acquire_authenticated_fund_wheel_inventory_v1():
    """Argument-free, fail-closed acquisition entrypoint."""
    return require_external_run_integration(None, None, None, None)


def main():
    return acquire_authenticated_fund_wheel_inventory_v1()


if __name__ == "__main__":
    main()
