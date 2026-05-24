"""Backend-owned deploy API requirements."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from skaal.binding.registry import ApiRequirement, lookup
from skaal.resources import BoundPlan, Target

__all__ = ["ApiRequirementSet", "compute_requirements"]


class ApiRequirementSet(BaseModel):
    """An immutable, deterministically ordered set of API requirements."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    requirements: tuple[ApiRequirement, ...] = ()

    def services_for(self, target: Target) -> tuple[str, ...]:
        """Return the requirement service names for one deploy target."""
        return tuple(
            requirement.service for requirement in self.requirements if requirement.target is target
        )


def compute_requirements(bound: BoundPlan) -> ApiRequirementSet:
    """Union every non-external resource backend's API requirements."""
    seen: dict[tuple[Target, str], ApiRequirement] = {}
    for resource in bound.resources:
        if resource.external:
            continue
        for requirement in lookup(resource.backend).api_requirements:
            seen.setdefault((requirement.target, requirement.service), requirement)

    ordered = tuple(seen[key] for key in sorted(seen, key=lambda key: (key[0].value, key[1])))
    return ApiRequirementSet(requirements=ordered)
