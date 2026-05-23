"""Identity planner — group compute resources into `RuntimeIdentity`s.

ADR 043 §2.6. Walks a bound `Plan`, picks the compute resources, and
either:

- emits one `RuntimeIdentity` per resource (default), or
- shares one identity across every compute resource whose
  `Overrides.identity` value matches (callable-as-identity collapses to
  the target's canonical resource id during decoration, so two
  `@app.expose(identity=login)` siblings end up in the same group).

When several resources share an identity, the resulting
`RuntimeIdentity.permissions` is the union of every member's
`Overrides.permissions`.

The per-target planners (`iam_role_for` / `service_account_for`) land in
follow-up commits and consume the `RuntimeIdentity` tuple this returns.
"""

from __future__ import annotations

from collections import OrderedDict

from skaal.binding.model import Plan
from skaal.iam.identity import RuntimeIdentity
from skaal.inference.model import ResourceKind
from skaal.permissions import Permission, PermissionSet

_COMPUTE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.FUNCTION,
        ResourceKind.ASGI_SERVICE,
        ResourceKind.SCHEDULE,
        ResourceKind.JOB,
    }
)


def plan_identities(plan: Plan) -> tuple[RuntimeIdentity, ...]:
    """Group `plan`'s compute resources into one `RuntimeIdentity` per identity slot.

    Default — no `identity=` decorator kwarg — produces one identity per
    resource, named after the resource id. When `Overrides.identity` is
    set (either a sibling-function id or a free-form name), every
    resource carrying the same value collapses into one identity whose
    `permissions` is the union of all members.

    Returns a deterministically-ordered tuple keyed by first encounter
    of each identity slug (so the AWS / GCP planners can iterate without
    sorting).
    """
    groups: OrderedDict[str, _IdentityGroup] = OrderedDict()
    for planned in plan.resources:
        resource = planned.inferred
        if resource.kind not in _COMPUTE_KINDS:
            continue
        identity_id = resource.overrides.identity or resource.id
        group = groups.get(identity_id)
        if group is None:
            group = _IdentityGroup(identity_id=identity_id)
            groups[identity_id] = group
        group.bound_to.append(resource.id)
        group.permissions.extend(resource.overrides.permissions.permissions)
    return tuple(group.into_identity() for group in groups.values())


class _IdentityGroup:
    """Mutable accumulator used while walking the plan; converted to a
    frozen `RuntimeIdentity` at the end."""

    __slots__ = ("bound_to", "identity_id", "permissions")

    def __init__(self, *, identity_id: str) -> None:
        self.identity_id = identity_id
        self.bound_to: list[str] = []
        self.permissions: list[Permission] = []

    def into_identity(self) -> RuntimeIdentity:
        return RuntimeIdentity(
            id=self.identity_id,
            permissions=PermissionSet(permissions=tuple(self.permissions)),
            bound_to=tuple(self.bound_to),
        )


__all__ = ["plan_identities"]
