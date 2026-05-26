"""Backend factory helpers for the built-in AWS runtime target."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Protocol, cast
from urllib.parse import quote_plus

from skaal._optional import SkaalExtra, optional_import
from skaal.errors import MissingExtraError, RuntimeWiringError
from skaal.runtime._factory import (
    BindingBlobFactoryContext,
    BindingChannelFactoryContext,
    BindingRelationalFactoryContext,
    BindingStoreFactoryContext,
)
from skaal.runtime._registry import RuntimeEnvironmentSettings
from skaal.runtime.models import (
    AwsPostgresRelationalConnectionRef,
    DynamoStoreConnectionRef,
    RedisChannelConnectionRef,
    RedisStoreConnectionRef,
    S3BlobConnectionRef,
    SqsChannelConnectionRef,
)


class AwsSecretsManagerClient(Protocol):
    def get_secret_value(self, *, SecretId: str) -> dict[str, Any]: ...


if TYPE_CHECKING:

    def _secretsmanager_client(region: str | None) -> AwsSecretsManagerClient: ...
else:

    def _secretsmanager_client(region: str | None) -> AwsSecretsManagerClient:
        boto3 = optional_import(
            "boto3",
            extra=SkaalExtra.AWS,
            feature="Postgres runtime wiring",
        )
        return cast(AwsSecretsManagerClient, boto3.client("secretsmanager", region_name=region))


def build_dynamodb_store(context: BindingStoreFactoryContext[DynamoStoreConnectionRef]) -> Any:
    from skaal.backends.implementations.data import DynamoBackend

    table_name = require_env_var(
        context.environment,
        context.connection.table_env_var,
        context.resource_id,
    )
    region = context.environment.resolved_aws_region() or "us-east-1"
    return DynamoBackend(table_name=table_name, region=region)


def build_redis_store(context: BindingStoreFactoryContext[RedisStoreConnectionRef]) -> Any:
    from skaal.backends.implementations.data import RedisBackend

    url = require_env_var(context.environment, context.connection.url_env_var, context.resource_id)
    return RedisBackend(url=url, namespace=context.target_namespace)


def build_s3_blob(context: BindingBlobFactoryContext[S3BlobConnectionRef]) -> Any:
    from skaal.backends.implementations.blob import S3BlobBackend

    bucket = require_env_var(
        context.environment,
        context.connection.bucket_env_var,
        context.resource_id,
    )
    return S3BlobBackend(bucket=bucket, namespace=context.target_namespace)


def build_postgres_relational(
    context: BindingRelationalFactoryContext[AwsPostgresRelationalConnectionRef],
) -> Any:
    from skaal.backends.implementations.data import PostgresBackend

    host = require_env_var(
        context.environment, context.connection.host_env_var, context.resource_id
    )
    secret_arn = require_env_var(
        context.environment,
        context.connection.secret_arn_env_var,
        context.resource_id,
    )
    region = aws_region(context.environment)
    secret = load_secret_payload(secret_arn, region=region)
    username = require_secret_field(secret, "username", context.resource_id)
    password = require_secret_field(secret, "password", context.resource_id)
    port = int(secret.get("port", 5432))
    db_name = str(secret.get("dbname") or secret.get("db_name") or "skaal")
    dsn = f"postgresql://{quote_plus(username)}:{quote_plus(password)}@{host}:{port}/{db_name}"
    return PostgresBackend(dsn=dsn, namespace=context.target_namespace)


def build_redis_channel(context: BindingChannelFactoryContext[RedisChannelConnectionRef]) -> Any:
    from skaal.backends.implementations.messaging import RedisStreamChannel

    url = require_env_var(context.environment, context.connection.url_env_var, context.resource_id)
    return RedisStreamChannel(url=url, namespace=context.target_namespace)


def build_sqs_channel(context: BindingChannelFactoryContext[SqsChannelConnectionRef]) -> Any:
    from skaal.backends.implementations.messaging import SqsChannelBackend

    queue_url = require_env_var(
        context.environment,
        context.connection.queue_url_env_var,
        context.resource_id,
    )
    return SqsChannelBackend(queue_url=queue_url, region=aws_region(context.environment))


def aws_region(env: RuntimeEnvironmentSettings) -> str | None:
    return env.resolved_aws_region()


def load_secret_payload(secret_arn: str, *, region: str | None) -> dict[str, Any]:
    try:
        client = _secretsmanager_client(region)
    except MissingExtraError as exc:
        raise RuntimeWiringError(str(exc)) from exc
    try:
        response = cast(dict[str, Any], client.get_secret_value(SecretId=secret_arn))
    except Exception as exc:
        raise RuntimeWiringError(
            f"Failed to read Secrets Manager secret {secret_arn!r}: {exc}"
        ) from exc

    raw = cast(str | None, response.get("SecretString"))
    if not isinstance(raw, str):
        raise RuntimeWiringError(
            f"Secrets Manager secret {secret_arn!r} did not return a SecretString payload."
        )
    try:
        payload_obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeWiringError(
            f"Secrets Manager secret {secret_arn!r} did not contain valid JSON: {exc}"
        ) from exc
    if not isinstance(payload_obj, dict):
        raise RuntimeWiringError(
            f"Secrets Manager secret {secret_arn!r} must decode to a JSON object."
        )
    return cast(dict[str, Any], payload_obj)


def require_secret_field(payload: dict[str, Any], key: str, resource_id: str) -> str:
    value = payload.get(key)
    if isinstance(value, str) and value:
        return value
    raise RuntimeWiringError(
        f"Secrets Manager payload for resource {resource_id!r} is missing field {key!r}."
    )


def require_env_var(env: RuntimeEnvironmentSettings, key: str, resource_id: str) -> str:
    return env.require(key, resource_id=resource_id)


__all__ = [
    "aws_region",
    "build_dynamodb_store",
    "build_postgres_relational",
    "build_redis_channel",
    "build_redis_store",
    "build_s3_blob",
    "build_sqs_channel",
]
