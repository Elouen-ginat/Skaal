"""RDS Postgres synth class — `aws.rds.Instance` for `RELATIONAL` resources.

Configuration tunables live in `AwsEnvConfig.postgres`; override them in
the typed `aws=` config passed to `app.env(...)`.
By default Skaal writes the generated master credentials into its own
Secrets Manager secret; setting ``manage_master_user_password`` delegates
that secret management back to RDS.
"""

from __future__ import annotations

from typing import Any, ClassVar, cast

import pulumi
import pulumi_aws as aws
import pulumi_random as random

from skaal.backends.tokens import Postgres
from skaal.deploy._protocol import (
    SynthContext,
    SynthModule,
    SynthResult,
    SynthSpec,
    WherePreference,
    WhereSpec,
)
from skaal.deploy.aws._config import AwsConfig, PostgresConfig
from skaal.deploy.aws._where import (
    AWS_RDS_CLUSTER,
    AWS_RDS_CLUSTER_INSTANCE,
    AWS_RDS_INSTANCE,
    WHERE_FALLBACK,
    WHERE_PRIMARY,
    rds_cluster_console_url,
    rds_console_url,
)
from skaal.resources import ResourceKind


class PostgresSynth(SynthModule[AwsConfig]):
    """RDS Postgres instance with Secrets Manager-backed credentials."""

    SPEC: ClassVar[SynthSpec] = SynthSpec(
        tokens=(Postgres,),
        description="RDS Postgres instance with Secrets Manager-backed credentials.",
        where=WhereSpec(
            preferences=(
                WherePreference(
                    kind=ResourceKind.RELATIONAL,
                    provider_type=AWS_RDS_INSTANCE,
                    priority=WHERE_PRIMARY,
                ),
                WherePreference(
                    kind=ResourceKind.RELATIONAL,
                    provider_type=AWS_RDS_CLUSTER,
                    priority=WHERE_FALLBACK,
                ),
                WherePreference(
                    kind=ResourceKind.RELATIONAL,
                    provider_type=AWS_RDS_CLUSTER_INSTANCE,
                    priority=WHERE_FALLBACK,
                ),
            ),
            console_url_resolvers={
                AWS_RDS_INSTANCE: rds_console_url,
                AWS_RDS_CLUSTER: rds_cluster_console_url,
                AWS_RDS_CLUSTER_INSTANCE: rds_console_url,
            },
        ),
    )

    def synthesize(self, ctx: SynthContext[AwsConfig]) -> SynthResult:
        cfg = ctx.config.postgres
        secret_arn, password, extras = self._secret_bundle(ctx, cfg)

        if cfg.flavor == "aurora_serverless_v2":
            cluster, instance, host = self._aurora_serverless_v2(ctx, cfg, password)
            if cfg.manage_master_user_password:
                secret_arn = cast(
                    pulumi.Input[str], cast(Any, cluster.master_user_secrets)[0].secret_arn
                )
            primary: aws.rds.Instance | aws.rds.ClusterInstance = instance
            aurora_extras: list[object] = [cluster]
            extras = [*aurora_extras, *extras]
        else:
            instance_kwargs: dict[str, Any] = {
                "allocated_storage": cfg.allocated_storage_gb,
                "engine": "postgres",
                "engine_version": cfg.engine_version,
                "instance_class": cfg.instance_class,
                "db_name": cfg.db_name,
                "username": cfg.username,
                "skip_final_snapshot": cfg.skip_final_snapshot,
                "publicly_accessible": cfg.publicly_accessible,
                "tags": ctx.tags,
            }
            if cfg.manage_master_user_password:
                instance_kwargs["manage_master_user_password"] = True
            else:
                instance_kwargs["password"] = password

            primary = aws.rds.Instance(
                ctx.pulumi_name,
                **instance_kwargs,
            )
            if cfg.manage_master_user_password:
                secret_arn = primary.master_user_secrets[0].secret_arn
            host = primary.address

        return SynthResult(
            resource_id=ctx.resource_id,
            primary=primary,
            extras=tuple(extras),
            env_vars={
                f"{cfg.env_var_prefix}{ctx.slug_key}_HOST": host,
                f"{cfg.env_var_prefix}{ctx.slug_key}_SECRET_ARN": secret_arn,
            },
        )

    def _secret_bundle(
        self,
        ctx: SynthContext[AwsConfig],
        cfg: PostgresConfig,
    ) -> tuple[pulumi.Input[str], pulumi.Input[str] | None, list[object]]:
        if cfg.manage_master_user_password:
            return pulumi.Output.concat(ctx.pulumi_name, "-managed-secret"), None, []

        password_resource = random.RandomPassword(
            f"{ctx.pulumi_name}-password",
            length=32,
            special=False,
        )
        secret = aws.secretsmanager.Secret(
            f"{ctx.pulumi_name}-secret",
            recovery_window_in_days=ctx.config.secrets.recovery_window_in_days,
            tags=ctx.tags,
        )
        secret_version = aws.secretsmanager.SecretVersion(
            f"{ctx.pulumi_name}-secret-version",
            secret_id=secret.id,
            secret_string=pulumi.Output.json_dumps(
                {
                    "username": cfg.username,
                    "password": password_resource.result,
                    "port": 5432,
                    "dbname": cfg.db_name,
                }
            ),
        )
        return secret.arn, password_resource.result, [password_resource, secret, secret_version]

    def _aurora_serverless_v2(
        self,
        ctx: SynthContext[AwsConfig],
        cfg: PostgresConfig,
        password: pulumi.Input[str] | None,
    ) -> tuple[aws.rds.Cluster, aws.rds.ClusterInstance, pulumi.Output[str]]:
        aurora_engine = aws.rds.EngineType("aurora-postgresql")
        cluster_kwargs: dict[str, Any] = {
            "cluster_identifier": ctx.pulumi_name,
            "engine": aurora_engine,
            "engine_mode": "provisioned",
            "engine_version": cfg.engine_version,
            "database_name": cfg.db_name,
            "master_username": cfg.username,
            "skip_final_snapshot": cfg.skip_final_snapshot,
            "storage_encrypted": True,
            "serverlessv2_scaling_configuration": aws.rds.ClusterServerlessv2ScalingConfigurationArgs(
                min_capacity=cfg.serverless_v2_min_capacity,
                max_capacity=cfg.serverless_v2_max_capacity,
                seconds_until_auto_pause=cfg.serverless_v2_seconds_until_auto_pause,
            ),
            "tags": ctx.tags,
        }
        if cfg.manage_master_user_password:
            cluster_kwargs["manage_master_user_password"] = True
        else:
            cluster_kwargs["master_password"] = password

        cluster = aws.rds.Cluster(
            ctx.pulumi_name,
            **cluster_kwargs,
        )
        instance = aws.rds.ClusterInstance(
            f"{ctx.pulumi_name}-instance",
            cluster_identifier=cluster.id,
            instance_class="db.serverless",
            engine=aurora_engine,
            engine_version=cfg.engine_version,
            publicly_accessible=cfg.publicly_accessible,
            tags=ctx.tags,
        )
        return cluster, instance, cluster.endpoint


__all__ = ["PostgresSynth"]
