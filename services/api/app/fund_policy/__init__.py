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
from .tournament import (
    TournamentCandidate,
    TournamentConfig,
    default_candidates,
    run_tournament,
)
from .owner_config import (
    DEFAULT_OWNER_PROFILE_PATH,
    OwnerProfile,
    load_owner_profile,
    validate_owner_profile,
)
from .measurement_config import (
    DEFAULT_MEASUREMENT_PROFILE_PATH,
    MeasurementProfile,
    assess_measurement_profile,
    load_measurement_profile,
    measurement_profile_from_payload,
    validate_measurement_profile,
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
    "TournamentCandidate",
    "TournamentConfig",
    "default_candidates",
    "run_tournament",
    "DEFAULT_OWNER_PROFILE_PATH",
    "OwnerProfile",
    "load_owner_profile",
    "validate_owner_profile",
    "DEFAULT_MEASUREMENT_PROFILE_PATH",
    "MeasurementProfile",
    "assess_measurement_profile",
    "load_measurement_profile",
    "measurement_profile_from_payload",
    "validate_measurement_profile",
]
