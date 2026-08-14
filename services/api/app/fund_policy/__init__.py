"""Governed fund-policy modules.

Import public APIs from their defining modules so each research execution has
an explicit, reviewable dependency graph.
"""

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

_POLICY_EXPORTS = frozenset(__all__[:6])
_DEPLOYMENT_EXPORTS = frozenset(__all__[6:10])
_TOURNAMENT_EXPORTS = frozenset(__all__[10:14])
_OWNER_EXPORTS = frozenset(__all__[14:18])
_MEASUREMENT_EXPORTS = frozenset(__all__[18:])


def __getattr__(name: str):
    """Resolve the legacy API through explicit lazy module branches."""

    if name in _POLICY_EXPORTS:
        from . import policy as module
    elif name in _DEPLOYMENT_EXPORTS:
        from . import deployment as module
    elif name in _TOURNAMENT_EXPORTS:
        from . import tournament as module
    elif name in _OWNER_EXPORTS:
        from . import owner_config as module
    elif name in _MEASUREMENT_EXPORTS:
        from . import measurement_config as module
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(module, name)
    globals()[name] = value
    return value
