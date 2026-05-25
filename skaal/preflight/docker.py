"""Shared Docker preflight helpers for cloud deploys."""

from __future__ import annotations

from skaal.binding._probe import detect_docker_daemon
from skaal.errors import SkaalDeployError

__all__ = ["ensure_docker_ready"]


def ensure_docker_ready() -> None:
    """Fail fast when the local Docker daemon is unavailable."""
    state = detect_docker_daemon()
    if state == "running":
        return
    if state == "not-installed":
        raise SkaalDeployError(
            "Docker is required to build container images for cloud deploys, "
            "but the `docker` CLI is not on PATH. Install Docker Desktop "
            "(https://www.docker.com/products/docker-desktop) and try again."
        )
    raise SkaalDeployError(
        "Docker is installed but the daemon is not responding. Start Docker "
        "Desktop (or `systemctl start docker` on Linux) and try again."
    )
