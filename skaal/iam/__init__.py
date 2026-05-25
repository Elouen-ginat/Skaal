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

from importlib import import_module
from typing import TYPE_CHECKING, Any

from skaal.iam.actions import (
    AWS_IAM_ACTIONS,
    GCP_ROLES,
    GcpRoleSpec,
    IamAction,
    actions_for,
    roles_for,
)
from skaal.iam.identity import IdentityOverride, RuntimeIdentity

if TYPE_CHECKING:
    from skaal.iam.aws import PlannedRole, iam_role_for
    from skaal.iam.gcp import PlannedServiceAccount, service_account_for
    from skaal.iam.planner import plan_identities

__all__ = [
    "AWS_IAM_ACTIONS",
    "GCP_ROLES",
    "GcpRoleSpec",
    "IamAction",
    "IdentityOverride",
    "PlannedRole",
    "PlannedServiceAccount",
    "RuntimeIdentity",
    "actions_for",
    "iam_role_for",
    "plan_identities",
    "roles_for",
    "service_account_for",
]

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "PlannedRole": ("skaal.iam.aws", "PlannedRole"),
    "PlannedServiceAccount": ("skaal.iam.gcp", "PlannedServiceAccount"),
    "iam_role_for": ("skaal.iam.aws", "iam_role_for"),
    "plan_identities": ("skaal.iam.planner", "plan_identities"),
    "service_account_for": ("skaal.iam.gcp", "service_account_for"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value
