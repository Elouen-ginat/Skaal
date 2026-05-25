"""Typed configuration for the GCP deploy target (ADR 042, ADR 043 §4.2).

Mirrors `skaal.deploy.aws._config.AwsEnvConfig`: every numeric / string
default the GCP synth modules apply lives in one of the pydantic models
below. Users compose `GcpEnvConfig` inline on `app.env(...)`:

```python
from skaal.deploy.gcp import BigQueryConfig, CloudRunConfig, GcpEnvConfig

app.env(
    "prod",
    target="gcp",
    project="acme-prod",
    region="us-central1",
    gcp=GcpEnvConfig(
        cloud_run=CloudRunConfig(memory="1Gi", timeout_s=600, max_instances=50),
        bigquery=BigQueryConfig(location="EU"),
    ),
)
```
"""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict

from skaal.deploy._protocol import TargetConfig


class IamConfig(TargetConfig):
    """IAM scaffold knobs for Cloud Run service accounts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provision_service_account: bool = False
    service_account_display_name: str = "Skaal Cloud Run service account"
    # Baseline operational roles attached to every Skaal runtime service
    # account; resource access comes from `skaal.iam.gcp.service_account_for`.
    base_roles: tuple[str, ...] = (
        "roles/logging.logWriter",
        "roles/monitoring.metricWriter",
    )


class ArtifactRegistryConfig(TargetConfig):
    """Artifact Registry knobs for Cloud Run container images."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    location: str = "us"
    format: Literal["DOCKER", "MAVEN", "NPM", "PYTHON"] = "DOCKER"
    immutable_tags: bool = False


class CloudRunConfig(TargetConfig):
    """Defaults for plain `function`-kind Cloud Run services."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: int = 300
    memory: str = "512Mi"
    cpu: str = "1"
    max_instances: int = 10
    min_instances: int = 0
    port: int = 8080
    ingress: Literal["INGRESS_TRAFFIC_ALL", "INGRESS_TRAFFIC_INTERNAL_ONLY"] = "INGRESS_TRAFFIC_ALL"


class CloudRunAsgiConfig(TargetConfig):
    """Defaults for `asgi_service`-kind Cloud Run services (web apps)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: int = 300
    memory: str = "1Gi"
    cpu: str = "1"
    max_instances: int = 20


class CloudRunJobConfig(TargetConfig):
    """Defaults for `job`-kind Cloud Run worker services (Cloud Tasks targets)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timeout_s: int = 600
    memory: str = "512Mi"
    cpu: str = "1"
    max_instances: int = 10


class FirestoreConfig(TargetConfig):
    """Defaults for `gcp.firestore.Database` resources (STORE kind)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    location_id: str = "nam5"
    type_: Literal["FIRESTORE_NATIVE", "DATASTORE_MODE"] = "FIRESTORE_NATIVE"
    # `pulumi destroy` only calls the GCP DeleteDatabase API when
    # `deletion_policy="DELETE"`. With the pulumi-gcp default
    # `"ABANDON"`, destroy silently leaks the database — and Firestore
    # database ids are project-global and not adoptable, so the next
    # deploy 409s. Default `"DELETE"` mirrors S3 `force_destroy` and
    # GCS `force_destroy`: a successful deploy is fully destroyable.
    deletion_policy: Literal["DELETE", "ABANDON"] = "DELETE"
    # Pin the server-side delete guard off so destroy is not blocked
    # even when a user toggles protection through another channel.
    delete_protection_state: Literal["DELETE_PROTECTION_DISABLED", "DELETE_PROTECTION_ENABLED"] = (
        "DELETE_PROTECTION_DISABLED"
    )
    env_var_prefix: str = "SKAAL_TABLE_"


class GcsConfig(TargetConfig):
    """Defaults for `gcp.storage.Bucket` resources (BLOB kind)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    location: str = "US"
    storage_class: Literal["STANDARD", "NEARLINE", "COLDLINE", "ARCHIVE"] = "STANDARD"
    uniform_bucket_level_access: bool = True
    # Mirrors `S3Config.force_destroy`. Defaults to `True` so destroy
    # works even when the bucket still holds objects; bucket names are
    # project-global so a stuck non-empty bucket blocks re-deploy.
    force_destroy: bool = True
    env_var_prefix: str = "SKAAL_BUCKET_"


class PubsubConfig(TargetConfig):
    """Defaults for `gcp.pubsub.Topic` resources (CHANNEL kind)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    message_retention_duration: str = "86400s"
    env_var_prefix: str = "SKAAL_CHANNEL_"
    env_var_suffix: str = "_TOPIC"


class SecretsConfig(TargetConfig):
    """Defaults for `gcp.secretmanager.Secret` resources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    replication: Literal["automatic", "user_managed"] = "automatic"
    user_managed_locations: tuple[str, ...] = ()
    env_var_prefix: str = "SKAAL_SECRET_"
    env_var_suffix: str = "_NAME"


class PostgresConfig(TargetConfig):
    """Defaults for `gcp.sql.DatabaseInstance` (Cloud SQL Postgres)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    database_version: str = "POSTGRES_16"
    edition: Literal["ENTERPRISE", "ENTERPRISE_PLUS"] = "ENTERPRISE"
    tier: str = "db-f1-micro"
    db_name: str = "skaal"
    username: str = "skaal"
    deletion_protection: bool = False
    env_var_prefix: str = "SKAAL_DB_"
    env_var_conn_suffix: str = "_CONN"
    env_var_secret_suffix: str = "_SECRET"


class BigQueryConfig(TargetConfig):
    """Defaults for `gcp.bigquery.Dataset` / `Table` resources.

    `dataset` and `project` are env-level overrides — they pin the dataset
    name and project used by the local BigQuery runtime adapter when an
    app pins a `Table[BigQuery]` and runs against real BigQuery from a
    `local` target. On `gcp` deploys, dataset names are derived from
    `ctx.resource_slug` and project flows from `Environment.project`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    location: str = "US"
    delete_contents_on_destroy: bool = True
    dataset: str = ""
    project: str = ""
    env_var_prefix: str = "SKAAL_BQ_"
    env_var_dataset_suffix: str = "_DATASET"
    env_var_project_suffix: str = "_PROJECT"


class CloudSchedulerConfig(TargetConfig):
    """Defaults for `gcp.cloudscheduler.Job` (SCHEDULE kind)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fallback_schedule: str = "0 * * * *"
    time_zone: str = "Etc/UTC"
    http_method: Literal["GET", "POST"] = "POST"


class CloudTasksConfig(TargetConfig):
    """Defaults for `gcp.cloudtasks.Queue` (JOB kind)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    location: str = "us-central1"
    max_dispatches_per_second: float = 10.0
    max_concurrent_dispatches: int = 100
    max_attempts: int = 3
    env_var_prefix: str = "SKAAL_JOB_"
    env_var_queue_suffix: str = "_QUEUE"


class GcpEnvConfig(TargetConfig):
    """Aggregated GCP env config — every sub-config is a typed pydantic model.

    Constructed once per `Environment` via `Environment.gcp`; synth
    functions read fields off `ctx.config.<section>`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    iam: IamConfig = IamConfig()
    artifact_registry: ArtifactRegistryConfig = ArtifactRegistryConfig()
    cloud_run_defaults: CloudRunConfig = CloudRunConfig()
    cloud_run_asgi_defaults: CloudRunAsgiConfig = CloudRunAsgiConfig()
    cloud_run_job_defaults: CloudRunJobConfig = CloudRunJobConfig()
    firestore: FirestoreConfig = FirestoreConfig()
    gcs: GcsConfig = GcsConfig()
    pubsub: PubsubConfig = PubsubConfig()
    secrets: SecretsConfig = SecretsConfig()
    postgres: PostgresConfig = PostgresConfig()
    bigquery: BigQueryConfig = BigQueryConfig()
    cloud_scheduler: CloudSchedulerConfig = CloudSchedulerConfig()
    cloud_tasks: CloudTasksConfig = CloudTasksConfig()


GcpConfig = GcpEnvConfig


__all__ = [
    "ArtifactRegistryConfig",
    "BigQueryConfig",
    "CloudRunAsgiConfig",
    "CloudRunConfig",
    "CloudRunJobConfig",
    "CloudSchedulerConfig",
    "CloudTasksConfig",
    "FirestoreConfig",
    "GcpConfig",
    "GcpEnvConfig",
    "GcsConfig",
    "IamConfig",
    "PostgresConfig",
    "PubsubConfig",
    "SecretsConfig",
]
