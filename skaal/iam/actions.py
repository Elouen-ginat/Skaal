"""Closed per-(backend, verb) IAM action tables — ADR 043 §3.3 / §5.

The previous AWS deploy attached `*FullAccess` managed policies; the GCP
deploy attached project-wide admin roles. Both were sized for "every
function might do anything to anything". After permission inference
(`skaal.permissions`) every compute resource carries the exact set of
`(verb, target)` edges it actually uses, so the planners can scope
the emitted policy / role bindings to those edges and nothing more.

The two tables below are the single source of truth that maps a
`(backend_name, PermissionVerb)` to the wire-level grants. Adding a new
backend means adding an entry here (and a contract test in
`tests/iam/test_actions.py`); no other site in the codebase encodes a
verb-to-actions mapping.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict

from skaal.permissions import PermissionVerb


class IamAction(BaseModel):
    """One verb → AWS IAM actions mapping for a single backend.

    `resource_arn_template` is a Python `str.format`-style template the
    AWS planner formats per bound resource (`{slug}`, `{account_id}`,
    `{region}`). When `None`, the planner falls back to `"*"` for the
    statement's `Resource` field — used for actions that are unscopable
    or for transitional coarseness during the rollout.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    actions: tuple[str, ...]
    resource_arn_template: str | None = None


class GcpRoleSpec(BaseModel):
    """One verb → GCP role mapping for a single backend.

    `scope = "resource"` emits a per-resource `*IAMMember` binding
    (e.g. `gcp.storage.BucketIAMMember`). `scope = "project"` emits a
    project-level `gcp.projects.IAMMember` — used only for backends
    whose grants can't be scoped below the project (BigQuery dataset
    bindings ship at the dataset level, but the planner-level scope
    captures the policy granularity).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: str
    scope: str = "resource"


# AWS IAM actions per (backend_name, verb). Backends absent from this
# table inherit no scoped statements — the planner emits no policy for
# them. The READ / WRITE split mirrors `skaal.permissions.method_table`.
AWS_IAM_ACTIONS: Mapping[str, Mapping[PermissionVerb, IamAction]] = MappingProxyType(
    {
        "dynamodb": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=(
                        "dynamodb:GetItem",
                        "dynamodb:BatchGetItem",
                        "dynamodb:Query",
                        "dynamodb:Scan",
                        "dynamodb:DescribeTable",
                    ),
                    resource_arn_template="arn:aws:dynamodb:{region}:{account_id}:table/{slug}",
                ),
                PermissionVerb.WRITE: IamAction(
                    actions=(
                        "dynamodb:PutItem",
                        "dynamodb:UpdateItem",
                        "dynamodb:DeleteItem",
                        "dynamodb:BatchWriteItem",
                    ),
                    resource_arn_template="arn:aws:dynamodb:{region}:{account_id}:table/{slug}",
                ),
            }
        ),
        "s3": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=("s3:GetObject", "s3:ListBucket", "s3:HeadObject"),
                    resource_arn_template="arn:aws:s3:::{slug}",
                ),
                PermissionVerb.WRITE: IamAction(
                    actions=("s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"),
                    resource_arn_template="arn:aws:s3:::{slug}/*",
                ),
            }
        ),
        "postgres": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=("rds-db:connect",),
                    resource_arn_template=(
                        "arn:aws:rds-db:{region}:{account_id}:dbuser:{slug}/skaal"
                    ),
                ),
                PermissionVerb.WRITE: IamAction(
                    actions=("rds-db:connect",),
                    resource_arn_template=(
                        "arn:aws:rds-db:{region}:{account_id}:dbuser:{slug}/skaal"
                    ),
                ),
            }
        ),
        "redis": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=("elasticache:DescribeReplicationGroups", "elasticache:Connect"),
                    resource_arn_template=None,
                ),
                PermissionVerb.WRITE: IamAction(
                    actions=("elasticache:DescribeReplicationGroups", "elasticache:Connect"),
                    resource_arn_template=None,
                ),
            }
        ),
        "redis-channel": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=("elasticache:DescribeReplicationGroups", "elasticache:Connect"),
                    resource_arn_template=None,
                ),
                PermissionVerb.WRITE: IamAction(
                    actions=("elasticache:DescribeReplicationGroups", "elasticache:Connect"),
                    resource_arn_template=None,
                ),
                PermissionVerb.SUBSCRIBE: IamAction(
                    actions=("elasticache:Connect",),
                    resource_arn_template=None,
                ),
            }
        ),
        "sqs": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=("sqs:GetQueueAttributes", "sqs:GetQueueUrl"),
                    resource_arn_template="arn:aws:sqs:{region}:{account_id}:{slug}",
                ),
                PermissionVerb.WRITE: IamAction(
                    actions=("sqs:SendMessage", "sqs:SendMessageBatch"),
                    resource_arn_template="arn:aws:sqs:{region}:{account_id}:{slug}",
                ),
                PermissionVerb.SUBSCRIBE: IamAction(
                    actions=(
                        "sqs:ReceiveMessage",
                        "sqs:DeleteMessage",
                        "sqs:ChangeMessageVisibility",
                    ),
                    resource_arn_template="arn:aws:sqs:{region}:{account_id}:{slug}",
                ),
            }
        ),
        "aws-secrets-manager": MappingProxyType(
            {
                PermissionVerb.READ: IamAction(
                    actions=("secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"),
                    resource_arn_template=(
                        "arn:aws:secretsmanager:{region}:{account_id}:secret:{slug}-*"
                    ),
                ),
            }
        ),
    }
)


# GCP roles per (backend_name, verb).
GCP_ROLES: Mapping[str, Mapping[PermissionVerb, GcpRoleSpec]] = MappingProxyType(
    {
        "firestore": MappingProxyType(
            {
                PermissionVerb.READ: GcpRoleSpec(role="roles/datastore.viewer", scope="project"),
                PermissionVerb.WRITE: GcpRoleSpec(role="roles/datastore.user", scope="project"),
            }
        ),
        "gcs": MappingProxyType(
            {
                PermissionVerb.READ: GcpRoleSpec(role="roles/storage.objectViewer"),
                PermissionVerb.WRITE: GcpRoleSpec(role="roles/storage.objectAdmin"),
            }
        ),
        "pubsub": MappingProxyType(
            {
                PermissionVerb.READ: GcpRoleSpec(role="roles/pubsub.viewer"),
                PermissionVerb.WRITE: GcpRoleSpec(role="roles/pubsub.publisher"),
                PermissionVerb.SUBSCRIBE: GcpRoleSpec(role="roles/pubsub.subscriber"),
            }
        ),
        "postgres": MappingProxyType(
            {
                PermissionVerb.READ: GcpRoleSpec(role="roles/cloudsql.client", scope="project"),
                PermissionVerb.WRITE: GcpRoleSpec(role="roles/cloudsql.client", scope="project"),
            }
        ),
        "bigquery": MappingProxyType(
            {
                PermissionVerb.READ: GcpRoleSpec(role="roles/bigquery.dataViewer"),
                PermissionVerb.WRITE: GcpRoleSpec(role="roles/bigquery.dataEditor"),
            }
        ),
        "gcp-secret-manager": MappingProxyType(
            {
                PermissionVerb.READ: GcpRoleSpec(
                    role="roles/secretmanager.secretAccessor", scope="resource"
                ),
            }
        ),
    }
)


def actions_for(backend: str, verb: PermissionVerb) -> IamAction | None:
    """Return the AWS IAM action bundle for `(backend, verb)`, or `None`.

    `None` means "this verb has no scoped statement for this backend" —
    the planner skips emission rather than falling back to a coarse grant.
    """
    return AWS_IAM_ACTIONS.get(backend, {}).get(verb)


def roles_for(backend: str, verb: PermissionVerb) -> GcpRoleSpec | None:
    """Return the GCP role spec for `(backend, verb)`, or `None`."""
    return GCP_ROLES.get(backend, {}).get(verb)


__all__ = [
    "AWS_IAM_ACTIONS",
    "GCP_ROLES",
    "GcpRoleSpec",
    "IamAction",
    "actions_for",
    "roles_for",
]
