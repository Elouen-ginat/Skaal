"""Typed configuration for the AWS deploy target (ADR 043 §4.2).

Every numeric / string default the AWS synth modules apply lives in one
of the pydantic models below. The aggregating `AwsEnvConfig` exposes the
full tree to the user via `Environment.aws`:

```python
from skaal.deploy.aws import AwsEnvConfig, LambdaConfig, PostgresConfig

app.env(
    "prod",
    target="aws",
    project="acme",
    region="us-east-1",
    aws=AwsEnvConfig(
        lambda_=LambdaConfig(memory_mb=1024, timeout_s=60, log_retention_days=30),
        postgres=PostgresConfig(instance_class="db.t3.medium"),
    ),
)
```

Synth modules read these fields off `ctx.config.<section>`; there are no
magic constants left in the synth code itself.
"""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict

from skaal.deploy._protocol import TargetConfig

_LAMBDA_TRUST_POLICY = (
    '{"Version":"2012-10-17","Statement":[{"Action":"sts:AssumeRole",'
    '"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"}}]}'
)


class IamConfig(TargetConfig):
    """IAM scaffold knobs for Lambda-shaped resources.

    Per-resource grants are derived from inferred permissions by
    `skaal.iam.iam_role_for`; this config only holds the trust policy
    and the CloudWatch-logs managed-policy ARN used when Skaal creates
    a fresh execution role.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    lambda_trust_policy: str = _LAMBDA_TRUST_POLICY
    basic_execution_role_arn: str = (
        "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
    )


class EcrConfig(TargetConfig):
    """ECR repository knobs for the Lambda container image."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    force_delete: bool = True
    image_tag_mutability: Literal["MUTABLE", "IMMUTABLE"] = "MUTABLE"
    platform: str = "linux/amd64"


class LambdaConfig(TargetConfig):
    """Defaults for every Lambda-shaped resource (function / asgi / job / schedule)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: int = 30
    memory_mb: int = 512
    manage_log_group: bool = False
    log_retention_days: int = 14
    # Compute-kind-specific overrides; the synth picks the one matching its kind.
    asgi_timeout_s: int = 29
    asgi_memory_mb: int = 1024
    job_timeout_s: int = 60
    job_visibility_timeout_s: int = 120
    job_batch_size: int = 10


class DynamoDBConfig(TargetConfig):
    """Defaults for `aws.dynamodb.Table` resources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    billing_mode: Literal["PAY_PER_REQUEST", "PROVISIONED"] = "PAY_PER_REQUEST"
    partition_key_name: str = "pk"
    partition_key_type: Literal["S", "N", "B"] = "S"
    env_var_prefix: str = "SKAAL_TABLE_"


class S3Config(TargetConfig):
    """Defaults for `aws.s3.BucketV2` resources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sse_algorithm: Literal["AES256", "aws:kms"] = "AES256"
    # Allow `pulumi destroy` to delete buckets that still hold objects.
    # Defaults to `True` so a deploy that succeeded is always destroyable
    # in dev / non-regression flows; flip to `False` for prod envs where
    # accidental data loss is the bigger risk.
    force_destroy: bool = True
    env_var_prefix: str = "SKAAL_BUCKET_"


class SecretsConfig(TargetConfig):
    """Defaults for `aws.secretsmanager.Secret` resources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Seconds Secrets Manager keeps a deleted secret in PENDING_DELETION.
    # 0 skips the window entirely so re-deploys with the same name work
    # immediately; any value 7-30 enables AWS recovery. Default is 0
    # because the secret name is deterministic per resource and a stuck
    # PENDING_DELETION blocks the next deploy.
    recovery_window_in_days: int = 0
    env_var_prefix: str = "SKAAL_SECRET_"
    env_var_suffix: str = "_ARN"


class PostgresConfig(TargetConfig):
    """Defaults for AWS Postgres resources (`aws.rds.Instance` or Aurora)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    flavor: Literal["rds_instance", "aurora_serverless_v2"] = "rds_instance"
    engine_version: str = "16"
    instance_class: str = "db.t3.micro"
    allocated_storage_gb: int = 20
    db_name: str = "skaal"
    username: str = "skaal"
    publicly_accessible: bool = False
    skip_final_snapshot: bool = True
    manage_master_user_password: bool = False
    serverless_v2_min_capacity: float = 0.0
    serverless_v2_max_capacity: float = 1.0
    serverless_v2_seconds_until_auto_pause: int = 3600
    env_var_prefix: str = "SKAAL_DB_"


class RedisConfig(TargetConfig):
    """Defaults for `aws.elasticache.ReplicationGroup` resources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    engine_version: str = "7.1"
    node_type: str = "cache.t3.micro"
    num_cache_clusters: int = 1
    port: int = 6379
    transit_encryption: bool = True
    at_rest_encryption: bool = True
    automatic_failover: bool = False
    env_var_prefix: str = "SKAAL_REDIS_"
    env_var_suffix: str = "_URL"


class SqsConfig(TargetConfig):
    """Defaults for `aws.sqs.Queue` resources (channel form)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    visibility_timeout_s: int | None = None
    env_var_prefix: str = "SKAAL_CHANNEL_"
    env_var_suffix: str = "_URL"


class ApiGatewayConfig(TargetConfig):
    """Defaults for `aws.apigatewayv2.*` resources fronting ASGI Lambdas."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    protocol_type: Literal["HTTP", "WEBSOCKET"] = "HTTP"
    stage_name: str = "$default"
    auto_deploy: bool = True
    catch_all_route: str = "ANY /{proxy+}"
    payload_format_version: Literal["1.0", "2.0"] = "2.0"
    integration_method: str = "POST"


class EventBridgeConfig(TargetConfig):
    """Defaults for `aws.cloudwatch.EventRule` scheduled-Lambda resources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fallback_schedule_expression: str = "rate(1 day)"


class AwsEnvConfig(TargetConfig):
    """Aggregated AWS env config — every sub-config is a typed pydantic model.

    Constructed once per `Environment` via `Environment.aws`; synth
    functions read fields off `ctx.config.<section>`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    iam: IamConfig = IamConfig()
    ecr: EcrConfig = EcrConfig()
    lambda_defaults: LambdaConfig = LambdaConfig()
    dynamodb: DynamoDBConfig = DynamoDBConfig()
    s3: S3Config = S3Config()
    secrets: SecretsConfig = SecretsConfig()
    postgres: PostgresConfig = PostgresConfig()
    redis: RedisConfig = RedisConfig()
    sqs: SqsConfig = SqsConfig()
    apigw: ApiGatewayConfig = ApiGatewayConfig()
    eventbridge: EventBridgeConfig = EventBridgeConfig()


AwsConfig = AwsEnvConfig


__all__ = [
    "ApiGatewayConfig",
    "AwsConfig",
    "AwsEnvConfig",
    "DynamoDBConfig",
    "EcrConfig",
    "EventBridgeConfig",
    "IamConfig",
    "LambdaConfig",
    "PostgresConfig",
    "RedisConfig",
    "S3Config",
    "SecretsConfig",
    "SqsConfig",
]
