"""GCP IAM planner derived from inferred permissions.

ADR 043 Phase 11. Converts one `RuntimeIdentity` into either:

- a freshly-created `gcp.serviceaccount.Account` plus a set of IAM member
    bindings, or
- a binding set attached to an existing service-account email declared
    through `Environment.identities`.

Resource-scoped roles use the already-synthesised peer resources in
`ctx.peers`, so the planner is the single place that maps inferred
permissions onto GCP IAM member resources.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, cast

import pulumi
import pulumi_gcp as gcp

from skaal.binding.model import PlannedResource
from skaal.deploy._protocol import SynthContext
from skaal.deploy.gcp._config import GcpConfig
from skaal.iam.actions import roles_for
from skaal.iam.identity import RuntimeIdentity


@dataclass(frozen=True)
class PlannedServiceAccount:
    """Result of `service_account_for`."""

    service_account: gcp.serviceaccount.Account | None
    email: pulumi.Input[str] | None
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
    """Return the service-account/binding bundle for `identity`."""

    existing_email = identity.existing_principal
    if existing_email is None and not ctx.config.iam.provision_service_account:
        return PlannedServiceAccount(service_account=None, email=None, bindings=())

    if existing_email is None:
        service_account = gcp.serviceaccount.Account(
            f"{ctx.pulumi_name}-sa",
            account_id=_service_account_id(ctx.pulumi_name),
            display_name=ctx.config.iam.service_account_display_name,
        )
        email: pulumi.Input[str] = service_account.email
    else:
        service_account = None
        email = existing_email

    member = pulumi.Output.concat("serviceAccount:", email)
    project = _project_id(ctx)
    binding_specs: OrderedDict[tuple[str, str, str], tuple[str, PlannedResource | None]] = (
        OrderedDict()
    )

    for role in ctx.config.iam.base_roles:
        binding_specs.setdefault(("project", project, role), (role, None))

    for permission in identity.permissions.permissions:
        planned = resources_by_id.get(permission.target)
        if planned is None:
            continue
        role_spec = roles_for(planned.backend, permission.verb)
        if role_spec is None:
            continue
        scope_key = project if role_spec.scope == "project" else permission.target
        binding_specs.setdefault(
            (role_spec.scope, scope_key, role_spec.role),
            (role_spec.role, planned),
        )

    bindings: list[Any] = []
    for index, ((scope, _, role), (_, planned)) in enumerate(binding_specs.items()):
        if scope == "project":
            bindings.append(
                gcp.projects.IAMMember(
                    f"{ctx.pulumi_name}-role-{index}",
                    project=project,
                    role=role,
                    member=member,
                )
            )
            continue
        if planned is None:
            continue
        resource_binding = _resource_binding(
            planned=planned,
            role=role,
            member=member,
            project=project,
            ctx=ctx,
            index=index,
        )
        if resource_binding is not None:
            bindings.append(resource_binding)

    return PlannedServiceAccount(
        service_account=service_account,
        email=email,
        bindings=tuple(bindings),
    )


def _project_id(ctx: SynthContext[GcpConfig]) -> str:
    backend = ctx.env.backends.get("gcp")
    return (backend.project if backend is not None else None) or ""


def _resource_binding(
    *,
    planned: PlannedResource,
    role: str,
    member: pulumi.Input[str],
    project: str,
    ctx: SynthContext[GcpConfig],
    index: int,
) -> Any | None:
    peer = ctx.peers.get(planned.inferred.id)
    if peer is None:
        return None
    primary = cast(Any, peer.primary)
    name = f"{ctx.pulumi_name}-role-{index}"

    if planned.backend == "gcs":
        return gcp.storage.BucketIAMMember(
            name,
            bucket=primary.name,
            role=role,
            member=member,
        )
    if planned.backend == "pubsub":
        return gcp.pubsub.TopicIAMMember(
            name,
            topic=primary.name,
            project=project,
            role=role,
            member=member,
        )
    if planned.backend == "gcp-secret-manager":
        return gcp.secretmanager.SecretIamMember(
            name,
            secret_id=primary.secret_id,
            project=project,
            role=role,
            member=member,
        )
    if planned.backend == "bigquery":
        return gcp.bigquery.DatasetIamMember(
            name,
            dataset_id=primary.dataset_id,
            project=project,
            role=role,
            member=member,
        )
    return None


def _service_account_id(name: str) -> str:
    """Return a GCP service-account id (6-30 chars, lowercase alphanumeric+hyphens)."""
    sanitized = "".join(char if char.isalnum() else "-" for char in name.lower())
    collapsed = "-".join(part for part in sanitized.split("-") if part) or "skaal"
    if len(collapsed) <= 30:
        return collapsed
    digest = hashlib.sha1(collapsed.encode("utf-8"), usedforsecurity=False).hexdigest()[:6]
    head = collapsed[:23]
    return f"{head}-{digest}"


__all__ = ["PlannedServiceAccount", "service_account_for"]
