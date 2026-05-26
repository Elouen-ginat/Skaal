"""Deploy preflight checks run before Pulumi starts."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeAlias

from skaal.preflight.api_requirements import ApiRequirementSet, compute_requirements
from skaal.preflight.aws import PreflightFinding, PreflightReport, preflight_aws_target
from skaal.preflight.docker import ensure_docker_ready
from skaal.preflight.gcp import preflight_gcp_target
from skaal.resources import BoundPlan, Environment, Target

OutputHook: TypeAlias = "Callable[[str], None] | None"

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


def run_preflight(*, bound: BoundPlan, env: Environment, on_output: OutputHook = None) -> None:
    """Run the current target's pre-Pulumi checks.

    Progress and non-blocking warnings flow through `on_output` so the
    caller (the CLI, a notebook, a test harness) decides how to render
    them. Blocking findings still raise `SkaalDeployError`.
    """
    if env.target is not Target.LOCAL:
        ensure_docker_ready()
    if env.target is Target.GCP:
        preflight_gcp_target(bound, env, on_output=on_output)
    elif env.target is Target.AWS:
        preflight_aws_target(bound, env, on_output=on_output)
