"""Machine-readable planning policy for the lean fund program.

This package describes governance constraints and validation gates. It does not
select securities, generate orders, or provide trading advice.
"""

from .policy import (
    MandateInputs,
    PolicySnapshot,
    ValidationIssue,
    build_policy_snapshot,
    policy_for_aum,
    validate_policy_definition,
)
from .deployment import (
    DeploymentInputs,
    DeploymentPlan,
    build_deployment_plan,
    evaluate_allocation_regret,
)

__all__ = [
    "MandateInputs",
    "PolicySnapshot",
    "ValidationIssue",
    "build_policy_snapshot",
    "policy_for_aum",
    "validate_policy_definition",
    "DeploymentInputs",
    "DeploymentPlan",
    "build_deployment_plan",
    "evaluate_allocation_regret",
]
