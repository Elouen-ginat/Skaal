"""`EnvVarKey`, `ConnectionDescriptor`, `IamAction`, `GcpRoleSpec`, `BackendWiring`.

Canonical fix for ADR 043 Problem 3 (cold-start contract triplication).
Each backend declares one `BackendWiring`; the synth, the runtime
factory, the IAM planner, and the API preflight all consume this same
object. Today the equivalent knowledge is reimplemented in three places
(synth, runtime/models, runtime/factories) — see ADR 043 §3.3.
"""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict

from skaal.permissions.verbs import PermissionVerb
from skaal.resources.apis import ApiRequirement
from skaal.resources.kinds import ResourceKind

RuntimeOptionValue: TypeAlias = str | int | float | bool


class EnvVarKey(BaseModel):
    """One env-var name templated against a resource slug."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    role: Literal["primary", "secondary", "tertiary"] = "primary"


class ConnectionDescriptor(BaseModel):
    """Base contract for one bound resource's runtime connection details."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    connection_type: str
    kind: ResourceKind
    backend_name: str


class DynamoStoreConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["aws-dynamodb-store"] = "aws-dynamodb-store"
    kind: Literal[ResourceKind.STORE] = ResourceKind.STORE
    backend_name: Literal["dynamodb"] = "dynamodb"
    table_env_var: EnvVarKey


class RedisStoreConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["redis-store"] = "redis-store"
    kind: Literal[ResourceKind.STORE] = ResourceKind.STORE
    backend_name: Literal["redis"] = "redis"
    url_env_var: EnvVarKey


class FirestoreStoreConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["gcp-firestore-store"] = "gcp-firestore-store"
    kind: Literal[ResourceKind.STORE] = ResourceKind.STORE
    backend_name: Literal["firestore"] = "firestore"
    database_env_var: EnvVarKey


class S3BlobConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["aws-s3-blob"] = "aws-s3-blob"
    kind: Literal[ResourceKind.BLOB] = ResourceKind.BLOB
    backend_name: Literal["s3"] = "s3"
    bucket_env_var: EnvVarKey


class GcsBlobConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["gcp-gcs-blob"] = "gcp-gcs-blob"
    kind: Literal[ResourceKind.BLOB] = ResourceKind.BLOB
    backend_name: Literal["gcs"] = "gcs"
    bucket_env_var: EnvVarKey


class AwsPostgresRelationalConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["aws-postgres-relational"] = "aws-postgres-relational"
    kind: Literal[ResourceKind.RELATIONAL] = ResourceKind.RELATIONAL
    backend_name: Literal["postgres"] = "postgres"
    host_env_var: EnvVarKey
    secret_arn_env_var: EnvVarKey


class GcpPostgresRelationalConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["gcp-postgres-relational"] = "gcp-postgres-relational"
    kind: Literal[ResourceKind.RELATIONAL] = ResourceKind.RELATIONAL
    backend_name: Literal["postgres"] = "postgres"
    connection_name_env_var: EnvVarKey
    secret_id_env_var: EnvVarKey


class BigQueryRelationalConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["gcp-bigquery-relational"] = "gcp-bigquery-relational"
    kind: Literal[ResourceKind.RELATIONAL] = ResourceKind.RELATIONAL
    backend_name: Literal["bigquery"] = "bigquery"
    dataset_env_var: EnvVarKey
    project_env_var: EnvVarKey


class RedisChannelConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["redis-channel"] = "redis-channel"
    kind: Literal[ResourceKind.CHANNEL] = ResourceKind.CHANNEL
    backend_name: Literal["redis-channel"] = "redis-channel"
    url_env_var: EnvVarKey


class SqsChannelConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["aws-sqs-channel"] = "aws-sqs-channel"
    kind: Literal[ResourceKind.CHANNEL] = ResourceKind.CHANNEL
    backend_name: Literal["sqs"] = "sqs"
    queue_url_env_var: EnvVarKey


class PubsubChannelConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["gcp-pubsub-channel"] = "gcp-pubsub-channel"
    kind: Literal[ResourceKind.CHANNEL] = ResourceKind.CHANNEL
    backend_name: Literal["pubsub"] = "pubsub"
    topic_env_var: EnvVarKey


class AwsSecretManagerConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["aws-secret-manager"] = "aws-secret-manager"
    kind: Literal[ResourceKind.SECRET] = ResourceKind.SECRET
    backend_name: Literal["aws-secrets-manager"] = "aws-secrets-manager"
    secret_arn_env_var: EnvVarKey


class GcpSecretManagerConnectionDescriptor(ConnectionDescriptor):
    connection_type: Literal["gcp-secret-manager"] = "gcp-secret-manager"
    kind: Literal[ResourceKind.SECRET] = ResourceKind.SECRET
    backend_name: Literal["gcp-secret-manager"] = "gcp-secret-manager"
    secret_id_env_var: EnvVarKey


class IamAction(BaseModel):
    """One verb → AWS IAM action mapping for a backend.

    `resource_arn_template` may use the ``{slug}`` placeholder; when
    `None` the planner emits ``"*"`` for the resource scope.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    actions: tuple[str, ...]
    resource_arn_template: str | None = None


class GcpRoleSpec(BaseModel):
    """One verb → GCP role mapping for a backend."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    role: str
    scope: Literal["project", "resource"] = "resource"


class BackendWiring(BaseModel):
    """Single declarative spec per backend (ADR 043 §3.3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend_name: str
    kind: ResourceKind
    env_var_template: tuple[str, ...]
    iam_actions: tuple[IamAction, ...] = ()
    gcp_roles: tuple[GcpRoleSpec, ...] = ()
    api_requirements: tuple[ApiRequirement, ...] = ()


__all__ = [
    "AwsPostgresRelationalConnectionDescriptor",
    "AwsSecretManagerConnectionDescriptor",
    "BackendWiring",
    "BigQueryRelationalConnectionDescriptor",
    "ConnectionDescriptor",
    "DynamoStoreConnectionDescriptor",
    "EnvVarKey",
    "FirestoreStoreConnectionDescriptor",
    "GcpPostgresRelationalConnectionDescriptor",
    "GcpRoleSpec",
    "GcpSecretManagerConnectionDescriptor",
    "GcsBlobConnectionDescriptor",
    "IamAction",
    "PubsubChannelConnectionDescriptor",
    "RedisChannelConnectionDescriptor",
    "RedisStoreConnectionDescriptor",
    "RuntimeOptionValue",
    "S3BlobConnectionDescriptor",
    "SqsChannelConnectionDescriptor",
]
