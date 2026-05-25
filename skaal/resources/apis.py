"""`ApiRequirement` / `ApiRequirementSet` — backend-declared cloud-API needs.

Each `BackendWiring` (see `connection.py`) declares its
`api_requirements`; `compute_requirements(bound)` in `skaal.preflight`
unions them deterministically per target.

`service` is target-specific:
- GCP: a `<name>.googleapis.com` service-usage id.
- AWS: a sentinel like ``"aws:rds"`` that the preflight uses as the key
  for caller-permission probes.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from skaal.resources._models import Target


class ApiRequirement(BaseModel):
    """One cloud API a backend declares it needs enabled before deploy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    target: Target
    service: str
    reason: str = ""


class ApiRequirementSet(BaseModel):
    """An immutable, deterministically-ordered set of `ApiRequirement`s."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    requirements: tuple[ApiRequirement, ...] = ()


__all__ = ["ApiRequirement", "ApiRequirementSet"]
