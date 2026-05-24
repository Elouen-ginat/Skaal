"""Per-target IAM planning derived from inferred permissions.

ADR 043 §5. The package owns:

- `RuntimeIdentity` / `IdentityOverride` — the target-agnostic identity model
  one or more compute resources bind to.
- `IamAction` / `GcpRoleSpec` — the closed per-`(backend, verb)` tables the
  AWS and GCP planners consume.

The per-target planners (`iam_role_for`, `service_account_for`) sit on
top of that foundation so the synths can delegate provider-specific IAM
construction to one package.
"""

from __future__ import annotations

from typing import Any

from skaal.iam.actions import (
    AWS_IAM_ACTIONS,
    GCP_ROLES,
    GcpRoleSpec,
    IamAction,
    actions_for,
    roles_for,
)
from skaal.iam.identity import IdentityOverride, RuntimeIdentity

__all__ = [
    "AWS_IAM_ACTIONS",
    "GCP_ROLES",
    "GcpRoleSpec",
    "IamAction",
    "IdentityOverride",
    "RuntimeIdentity",
    "actions_for",
    "iam_role_for",
    "plan_identities",
    "roles_for",
    "service_account_for",
]


def plan_identities(*args: Any, **kwargs: Any) -> Any:
    from skaal.iam.planner import plan_identities as _plan_identities

    return _plan_identities(*args, **kwargs)


def iam_role_for(*args: Any, **kwargs: Any) -> Any:
    from skaal.iam.aws import iam_role_for as _iam_role_for

    return _iam_role_for(*args, **kwargs)


def service_account_for(*args: Any, **kwargs: Any) -> Any:
    from skaal.iam.gcp import service_account_for as _service_account_for

    return _service_account_for(*args, **kwargs)


def __getattr__(name: str) -> Any:
    if name == "PlannedRole":
        from skaal.iam import aws as _aws

        return _aws.PlannedRole
    if name == "PlannedServiceAccount":
        from skaal.iam import gcp as _gcp

        return _gcp.PlannedServiceAccount
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
