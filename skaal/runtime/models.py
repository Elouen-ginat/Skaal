"""Internal pydantic models for the build-to-runtime wiring contract."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from skaal.deploy._naming import resource_slug_key
from skaal.deploy.aws._config import AwsEnvConfig
from skaal.deploy.gcp._config import GcpEnvConfig
from skaal.resources import BoundPlan, BoundResource, Environment, ResourceKind, Target


class _ConnectionRefBase(BaseModel):
    """Shared shape for one runtime-bound backend reference."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    connection_type: str
    backend_name: str


class StoreConnectionRef(_ConnectionRefBase):
    """Cold-start contract for one `Store[T, B]` resource."""

    kind: Literal[ResourceKind.STORE] = ResourceKind.STORE


class DynamoStoreConnectionRef(StoreConnectionRef):
    connection_type: Literal["aws-dynamodb-store"] = "aws-dynamodb-store"
    backend_name: Literal["dynamodb"] = "dynamodb"
    table_env_var: str


class RedisStoreConnectionRef(StoreConnectionRef):
    connection_type: Literal["redis-store"] = "redis-store"
    backend_name: Literal["redis"] = "redis"
    url_env_var: str


class FirestoreStoreConnectionRef(StoreConnectionRef):
    connection_type: Literal["gcp-firestore-store"] = "gcp-firestore-store"
    backend_name: Literal["firestore"] = "firestore"
    database_env_var: str


class BlobConnectionRef(_ConnectionRefBase):
    """Cold-start contract for one `BlobStore[B]` resource."""

    kind: Literal[ResourceKind.BLOB] = ResourceKind.BLOB


class S3BlobConnectionRef(BlobConnectionRef):
    connection_type: Literal["aws-s3-blob"] = "aws-s3-blob"
    backend_name: Literal["s3"] = "s3"
    bucket_env_var: str


class GcsBlobConnectionRef(BlobConnectionRef):
    connection_type: Literal["gcp-gcs-blob"] = "gcp-gcs-blob"
    backend_name: Literal["gcs"] = "gcs"
    bucket_env_var: str


class RelationalConnectionRef(_ConnectionRefBase):
    """Cold-start contract for one relational resource."""

    kind: Literal[ResourceKind.RELATIONAL] = ResourceKind.RELATIONAL


class AwsPostgresRelationalConnectionRef(RelationalConnectionRef):
    connection_type: Literal["aws-postgres-relational"] = "aws-postgres-relational"
    backend_name: Literal["postgres"] = "postgres"
    host_env_var: str
    secret_arn_env_var: str


class GcpPostgresRelationalConnectionRef(RelationalConnectionRef):
    connection_type: Literal["gcp-postgres-relational"] = "gcp-postgres-relational"
    backend_name: Literal["postgres"] = "postgres"
    connection_name_env_var: str
    secret_id_env_var: str


class BigQueryRelationalConnectionRef(RelationalConnectionRef):
    connection_type: Literal["gcp-bigquery-relational"] = "gcp-bigquery-relational"
    backend_name: Literal["bigquery"] = "bigquery"
    dataset_env_var: str
    project_env_var: str


class ChannelConnectionRef(_ConnectionRefBase):
    """Cold-start contract for one `Topic[T, B]` resource."""

    kind: Literal[ResourceKind.CHANNEL] = ResourceKind.CHANNEL


class RedisChannelConnectionRef(ChannelConnectionRef):
    connection_type: Literal["redis-channel"] = "redis-channel"
    backend_name: Literal["redis-channel"] = "redis-channel"
    url_env_var: str


class SqsChannelConnectionRef(ChannelConnectionRef):
    connection_type: Literal["aws-sqs-channel"] = "aws-sqs-channel"
    backend_name: Literal["sqs"] = "sqs"
    queue_url_env_var: str


class PubsubChannelConnectionRef(ChannelConnectionRef):
    connection_type: Literal["gcp-pubsub-channel"] = "gcp-pubsub-channel"
    backend_name: Literal["pubsub"] = "pubsub"
    topic_env_var: str


class SecretConnectionRef(_ConnectionRefBase):
    """Cold-start contract for one declared secret resource."""

    kind: Literal[ResourceKind.SECRET] = ResourceKind.SECRET


class AwsSecretManagerConnectionRef(SecretConnectionRef):
    connection_type: Literal["aws-secret-manager"] = "aws-secret-manager"
    backend_name: Literal["aws-secrets-manager"] = "aws-secrets-manager"
    secret_arn_env_var: str


class GcpSecretManagerConnectionRef(SecretConnectionRef):
    connection_type: Literal["gcp-secret-manager"] = "gcp-secret-manager"
    backend_name: Literal["gcp-secret-manager"] = "gcp-secret-manager"
    secret_id_env_var: str


BackendConnectionRef = Annotated[
    DynamoStoreConnectionRef
    | RedisStoreConnectionRef
    | FirestoreStoreConnectionRef
    | S3BlobConnectionRef
    | GcsBlobConnectionRef
    | AwsPostgresRelationalConnectionRef
    | GcpPostgresRelationalConnectionRef
    | BigQueryRelationalConnectionRef
    | RedisChannelConnectionRef
    | SqsChannelConnectionRef
    | PubsubChannelConnectionRef
    | AwsSecretManagerConnectionRef
    | GcpSecretManagerConnectionRef,
    Field(discriminator="connection_type"),
]


class RuntimeResourceBinding(BaseModel):
    """One row of `runtime_bindings.json`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    resource_id: str
    qualified_class: str
    connection: BackendConnectionRef


class RuntimeBindingManifest(BaseModel):
    """Full runtime binding manifest emitted into Lambda artifacts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = 1
    app: str
    environment: str
    target: Target
    bindings: tuple[RuntimeResourceBinding, ...] = ()

    @classmethod
    def from_bound_plan(cls, bound: BoundPlan, env: Environment) -> RuntimeBindingManifest:
        """Emit the runtime wiring contract for deploy-managed primitives."""
        connection_fn: Any
        if env.target is Target.AWS:
            config: AwsEnvConfig | GcpEnvConfig = env.aws
            connection_fn = _connection_for_aws_resource
        elif env.target is Target.GCP:
            config = env.gcp
            connection_fn = _connection_for_gcp_resource
        else:
            msg = (
                "Runtime binding manifests support only `aws` and `gcp` targets; "
                f"got {env.target.value!r}."
            )
            raise ValueError(msg)

        bindings = tuple(
            binding
            for binding in (
                _binding_for_resource(resource, config, connection_fn)
                for resource in sorted(bound.resources, key=lambda item: item.resource.id)
            )
            if binding is not None
        )
        return cls(
            app=bound.app,
            environment=env.name,
            target=env.target,
            bindings=bindings,
        )

    def to_json(self) -> str:
        """Render the canonical, indented JSON form for on-disk storage."""
        return self.model_dump_json(indent=2) + "\n"


def _binding_for_resource(
    resource: BoundResource,
    config: AwsEnvConfig | GcpEnvConfig,
    connection_fn: Any,
) -> RuntimeResourceBinding | None:
    if resource.external:
        return None

    connection = connection_fn(resource, config)
    if connection is None:
        return None

    return RuntimeResourceBinding(
        resource_id=resource.resource.id,
        qualified_class=resource.resource.id,
        connection=connection,
    )


def _connection_for_aws_resource(
    resource: BoundResource,
    config: AwsEnvConfig,
) -> BackendConnectionRef | None:
    slug_key = resource_slug_key(resource)
    backend = resource.backend
    kind = resource.resource.kind

    if kind is ResourceKind.STORE:
        if backend == "dynamodb":
            return DynamoStoreConnectionRef(
                table_env_var=f"{config.dynamodb.env_var_prefix}{slug_key}",
            )
        if backend == "redis":
            return RedisStoreConnectionRef(
                url_env_var=f"{config.redis.env_var_prefix}{slug_key}{config.redis.env_var_suffix}",
            )
        return None

    if kind is ResourceKind.BLOB:
        if backend == "s3":
            return S3BlobConnectionRef(
                bucket_env_var=f"{config.s3.env_var_prefix}{slug_key}",
            )
        return None

    if kind is ResourceKind.RELATIONAL:
        if backend == "postgres":
            return AwsPostgresRelationalConnectionRef(
                host_env_var=f"{config.postgres.env_var_prefix}{slug_key}_HOST",
                secret_arn_env_var=f"{config.postgres.env_var_prefix}{slug_key}_SECRET_ARN",
            )
        return None

    if kind is ResourceKind.CHANNEL:
        if backend == "sqs":
            return SqsChannelConnectionRef(
                queue_url_env_var=f"{config.sqs.env_var_prefix}{slug_key}{config.sqs.env_var_suffix}",
            )
        if backend == "redis-channel":
            return RedisChannelConnectionRef(
                url_env_var=f"{config.redis.env_var_prefix}{slug_key}{config.redis.env_var_suffix}",
            )
        return None

    if kind is ResourceKind.SECRET:
        if backend == "aws-secrets-manager":
            return AwsSecretManagerConnectionRef(
                secret_arn_env_var=f"{config.secrets.env_var_prefix}{slug_key}{config.secrets.env_var_suffix}",
            )
        return None

    return None


def _connection_for_gcp_resource(
    resource: BoundResource,
    config: GcpEnvConfig,
) -> BackendConnectionRef | None:
    slug_key = resource_slug_key(resource)
    backend = resource.backend
    kind = resource.resource.kind

    if kind is ResourceKind.STORE:
        if backend == "firestore":
            return FirestoreStoreConnectionRef(
                database_env_var=f"{config.firestore.env_var_prefix}{slug_key}",
            )
        if backend == "redis":
            # Reuse the AWS Redis env-var convention so the same factory works.
            return RedisStoreConnectionRef(
                url_env_var=f"SKAAL_REDIS_{slug_key}_URL",
            )
        return None

    if kind is ResourceKind.BLOB:
        if backend == "gcs":
            return GcsBlobConnectionRef(
                bucket_env_var=f"{config.gcs.env_var_prefix}{slug_key}",
            )
        return None

    if kind is ResourceKind.RELATIONAL:
        if backend == "postgres":
            return GcpPostgresRelationalConnectionRef(
                connection_name_env_var=(
                    f"{config.postgres.env_var_prefix}{slug_key}{config.postgres.env_var_conn_suffix}"
                ),
                secret_id_env_var=(
                    f"{config.postgres.env_var_prefix}{slug_key}{config.postgres.env_var_secret_suffix}"
                ),
            )
        if backend == "bigquery":
            return BigQueryRelationalConnectionRef(
                dataset_env_var=(
                    f"{config.bigquery.env_var_prefix}{slug_key}{config.bigquery.env_var_dataset_suffix}"
                ),
                project_env_var=(
                    f"{config.bigquery.env_var_prefix}{slug_key}{config.bigquery.env_var_project_suffix}"
                ),
            )
        return None

    if kind is ResourceKind.CHANNEL:
        if backend == "pubsub":
            return PubsubChannelConnectionRef(
                topic_env_var=f"{config.pubsub.env_var_prefix}{slug_key}{config.pubsub.env_var_suffix}",
            )
        if backend == "redis-channel":
            return RedisChannelConnectionRef(
                url_env_var=f"SKAAL_REDIS_{slug_key}_URL",
            )
        return None

    if kind is ResourceKind.SECRET:
        if backend == "gcp-secret-manager":
            return GcpSecretManagerConnectionRef(
                secret_id_env_var=f"{config.secrets.env_var_prefix}{slug_key}{config.secrets.env_var_suffix}",
            )
        return None

    return None


__all__ = [
    "AwsPostgresRelationalConnectionRef",
    "AwsSecretManagerConnectionRef",
    "BackendConnectionRef",
    "BigQueryRelationalConnectionRef",
    "BlobConnectionRef",
    "ChannelConnectionRef",
    "DynamoStoreConnectionRef",
    "FirestoreStoreConnectionRef",
    "GcpPostgresRelationalConnectionRef",
    "GcpSecretManagerConnectionRef",
    "GcsBlobConnectionRef",
    "PubsubChannelConnectionRef",
    "RedisChannelConnectionRef",
    "RedisStoreConnectionRef",
    "RelationalConnectionRef",
    "RuntimeBindingManifest",
    "RuntimeResourceBinding",
    "S3BlobConnectionRef",
    "SecretConnectionRef",
    "SqsChannelConnectionRef",
    "StoreConnectionRef",
]
