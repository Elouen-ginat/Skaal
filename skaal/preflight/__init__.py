"""Deploy preflight checks run before Pulumi starts."""

from __future__ import annotations

from skaal.binding.model import Environment, Plan, Target
from skaal.preflight.docker import ensure_docker_ready
from skaal.preflight.gcp import preflight_gcp_target

__all__ = ["ensure_docker_ready", "preflight_gcp_target", "run_preflight"]


def run_preflight(*, bound: Plan, env: Environment) -> None:
    """Run the current target's pre-Pulumi checks."""
    if env.target is not Target.LOCAL:
        ensure_docker_ready()
    if env.target is Target.GCP:
        preflight_gcp_target(bound, env)
