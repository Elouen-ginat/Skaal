"""AWS IAM role planner derived from inferred permissions.

ADR 043 Phase 11. Converts one `RuntimeIdentity` into either:

- a freshly-created `aws.iam.Role` plus an inline `RolePolicy`, or
- an inline `RolePolicy` attached to an existing role ARN/name declared
  through `Environment.identities`.

The emitted policy document is built only from the identity's inferred
permissions. No managed `*FullAccess` policies are attached here.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pulumi
import pulumi_aws as aws

from skaal.deploy._naming import resource_slug
from skaal.deploy._protocol import SynthContext
from skaal.deploy.aws._config import AwsConfig
from skaal.iam.actions import actions_for
from skaal.iam.identity import RuntimeIdentity
from skaal.resources import BoundResource


@dataclass(frozen=True)
class PlannedRole:
    """Result of `iam_role_for`.

    `role` is `None` when Skaal attaches a policy to an existing role.
    `role_arn` is always the ARN the Lambda function should run as.
    `policy` is the inline policy attached to either the new or existing
    role. `basic_execution_attachment` keeps the CloudWatch-logs managed
    policy on newly-created roles only.
    """

    role: aws.iam.Role | None
    role_arn: pulumi.Input[str]
    role_name: pulumi.Input[str]
    policy: aws.iam.RolePolicy | None
    basic_execution_attachment: aws.iam.RolePolicyAttachment | None = None

    def as_extras(self) -> tuple[Any, ...]:
        extras: list[Any] = []
        if self.role is not None:
            extras.append(self.role)
        if self.basic_execution_attachment is not None:
            extras.append(self.basic_execution_attachment)
        if self.policy is not None:
            extras.append(self.policy)
        return tuple(extras)


def iam_role_for(
    identity: RuntimeIdentity,
    resources_by_id: Mapping[str, BoundResource],
    *,
    ctx: SynthContext[AwsConfig],
) -> PlannedRole:
    """Return the role/policy bundle for `identity`.

    Statement resources are scoped to the concrete planned resource name
    when the backend's `IamAction` supplies an ARN template. Missing
    `(backend, verb)` entries are skipped rather than widened.
    """

    target_role_arn = identity.existing_principal
    role_name: str | pulumi.Input[str]
    if target_role_arn is None:
        role = aws.iam.Role(
            f"skaal-{_identity_name(identity.id)}-role",
            assume_role_policy=ctx.config.iam.lambda_trust_policy,
            tags=ctx.tags,
        )
        basic_execution = aws.iam.RolePolicyAttachment(
            f"skaal-{_identity_name(identity.id)}-role-basic",
            role=role.name,
            policy_arn=ctx.config.iam.basic_execution_role_arn,
        )
        role_arn: pulumi.Input[str] = role.arn
        role_name = role.name
    else:
        role = None
        basic_execution = None
        role_arn = target_role_arn
        role_name = _role_name_from_arn(target_role_arn)

    policy_document = _policy_document(identity, resources_by_id, ctx=ctx)
    policy = None
    if policy_document is not None:
        policy = aws.iam.RolePolicy(
            f"skaal-{_identity_name(identity.id)}-role-policy",
            role=role_name,
            policy=policy_document,
        )

    return PlannedRole(
        role=role,
        role_arn=role_arn,
        role_name=role_name,
        policy=policy,
        basic_execution_attachment=basic_execution,
    )


def _policy_document(
    identity: RuntimeIdentity,
    resources_by_id: Mapping[str, BoundResource],
    *,
    ctx: SynthContext[AwsConfig],
) -> str | None:
    statements: OrderedDict[tuple[tuple[str, ...], str], dict[str, Any]] = OrderedDict()
    account_id = _account_id(ctx)
    region = ctx.env.region or "us-east-1"

    for permission in identity.permissions.permissions:
        planned = resources_by_id.get(permission.target)
        if planned is None:
            continue
        action = actions_for(planned.backend, permission.verb)
        if action is None:
            continue
        resource = (
            action.resource_arn_template.format(
                slug=_resource_name_for(planned),
                account_id=account_id,
                region=region,
            )
            if action.resource_arn_template is not None
            else "*"
        )
        key = (action.actions, resource)
        if key in statements:
            continue
        statements[key] = {
            "Sid": _statement_sid(planned.backend, permission.verb.value, len(statements) + 1),
            "Effect": "Allow",
            "Action": list(action.actions),
            "Resource": resource,
        }

    if not statements:
        return None

    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": list(statements.values()),
        },
        sort_keys=True,
    )


def _account_id(ctx: SynthContext[AwsConfig]) -> str:
    return ctx.env.account_id or "123456789012"


def _resource_name_for(resource: BoundResource) -> str:
    return f"skaal-{resource_slug(resource)}"


def _identity_name(identity_id: str) -> str:
    sanitized = "".join(
        char.lower() if char.isalnum() or char in {"_", "+", "=", ",", ".", "@", "-"} else "-"
        for char in identity_id
    )
    collapsed = "-".join(part for part in sanitized.split("-") if part) or "skaal"
    if len(collapsed) <= 53:
        return collapsed
    digest = hashlib.sha1(collapsed.encode("utf-8"), usedforsecurity=False).hexdigest()[:6]
    head = collapsed[:46]
    return f"{head}-{digest}"


def _role_name_from_arn(arn: str) -> str:
    return arn.rsplit("/", maxsplit=1)[-1]


def _statement_sid(backend: str, verb: str, index: int) -> str:
    prefix = f"{backend}-{verb}-{index}".replace("-", " ").title().replace(" ", "")
    return prefix[:128]


__all__ = ["PlannedRole", "iam_role_for"]
