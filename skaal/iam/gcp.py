"""GCP IAM planner placeholders and shared result types.

The full Cloud Run service-account planner is the next ADR 043 follow-up.
This module already exports the target result type so callers can import
the closed public surface from `skaal.iam`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pulumi
import pulumi_gcp as gcp

from skaal.binding.model import PlannedResource
from skaal.deploy._protocol import SynthContext
from skaal.deploy.gcp._config import GcpConfig
from skaal.iam.identity import RuntimeIdentity


@dataclass(frozen=True)
class PlannedServiceAccount:
    """Result placeholder for `service_account_for`.

    The GCP planner lands in the next slice; this keeps the public type
    surface stable as the AWS planner starts using its counterpart.
    """

    service_account: gcp.serviceaccount.Account | None
    principal: pulumi.Input[str] | None
    bindings: tuple[Any, ...] = ()

    def as_extras(self) -> tuple[Any, ...]:
        extras: list[Any] = []
        if self.service_account is not None:
            extras.append(self.service_account)
        extras.extend(self.bindings)
        return tuple(extras)


def service_account_for(
    identity: RuntimeIdentity,
    resources_by_id: dict[str, PlannedResource],
    *,
    ctx: SynthContext[GcpConfig],
) -> PlannedServiceAccount:
    """Placeholder for the upcoming GCP planner.

    The Cloud Run synth continues using its existing IAM path until the
    GCP role-binding implementation lands.
    """

    del identity, resources_by_id, ctx
    return PlannedServiceAccount(service_account=None, principal=None, bindings=())


__all__ = ["PlannedServiceAccount", "service_account_for"]
