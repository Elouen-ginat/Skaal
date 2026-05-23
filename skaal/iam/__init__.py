"""Per-target IAM planning derived from inferred permissions.

ADR 043 §5. The package owns:

- `RuntimeIdentity` / `IdentityOverride` — the target-agnostic identity model
  one or more compute resources bind to.
- `IamAction` / `GcpRoleSpec` — the closed per-`(backend, verb)` tables the
  AWS and GCP planners consume.

The per-target planners (`iam_role_for`, `service_account_for`) and the
`plan_identities(bound)` walker land in follow-up commits — they sit
behind this foundation so the tables and the model can be tested in
isolation first.
"""

from __future__ import annotations

from skaal.iam.actions import (
    AWS_IAM_ACTIONS,
    GCP_ROLES,
    GcpRoleSpec,
    IamAction,
    actions_for,
    roles_for,
)
from skaal.iam.identity import IdentityOverride, RuntimeIdentity
from skaal.iam.planner import plan_identities

__all__ = [
    "AWS_IAM_ACTIONS",
    "GCP_ROLES",
    "GcpRoleSpec",
    "IamAction",
    "IdentityOverride",
    "RuntimeIdentity",
    "actions_for",
    "plan_identities",
    "roles_for",
]
