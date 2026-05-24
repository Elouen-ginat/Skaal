"""Deploy preflight checks run before Pulumi starts."""

from __future__ import annotations

from skaal.preflight.api_requirements import ApiRequirementSet, compute_requirements
from skaal.preflight.aws import PreflightFinding, PreflightReport, preflight_aws_target
from skaal.preflight.docker import ensure_docker_ready
from skaal.preflight.gcp import preflight_gcp_target
from skaal.resources import BoundPlan, Environment, Target

__all__ = [
    "ApiRequirementSet",
    "PreflightFinding",
    "PreflightReport",
    "compute_requirements",
    "ensure_docker_ready",
    "preflight_aws_target",
    "preflight_gcp_target",
    "run_preflight",
]


def run_preflight(*, bound: BoundPlan, env: Environment) -> None:
    """Run the current target's pre-Pulumi checks."""
    if env.target is not Target.LOCAL:
        ensure_docker_ready()
    if env.target is Target.GCP:
        preflight_gcp_target(bound, env)
    elif env.target is Target.AWS:
        preflight_aws_target(bound, env)
