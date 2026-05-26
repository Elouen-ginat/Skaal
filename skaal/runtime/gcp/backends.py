"""Backend factory helpers for the built-in GCP runtime target (ADR 042)."""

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
    BigQueryRelationalConnectionRef,
    FirestoreStoreConnectionRef,
    GcpPostgresRelationalConnectionRef,
    GcsBlobConnectionRef,
    PubsubChannelConnectionRef,
)


class GcpSecretPayload(Protocol):
    data: bytes


class GcpSecretVersionResponse(Protocol):
    payload: GcpSecretPayload


class GcpSecretManagerClient(Protocol):
    def access_secret_version(self, *, request: dict[str, str]) -> GcpSecretVersionResponse: ...


if TYPE_CHECKING:

    def _secretmanager_client() -> GcpSecretManagerClient: ...
else:

    def _secretmanager_client() -> GcpSecretManagerClient:
        secretmanager = optional_import(
            "google.cloud.secretmanager",
            extra=SkaalExtra.SECRETS_GCP,
            feature="Cloud SQL runtime wiring",
        )
        return cast(GcpSecretManagerClient, secretmanager.SecretManagerServiceClient())


def build_firestore_store(
    context: BindingStoreFactoryContext[FirestoreStoreConnectionRef],
) -> Any:
    """Build a `FirestoreBackend` from the GCP synth's emitted env vars.

    Skaal provisions one Firestore *database* per `Store` (named via the
    resource's deployment slug). Inside that database the store's records
    live in one fixed *collection* derived from the resource's bare name
    (e.g. ``examples.counter_api:Counts`` → ``Counts``). That keeps the
    client wiring symmetric with DynamoDB's "one resource → one table".
    """
    from skaal.backends.implementations.data import FirestoreBackend

    database = require_env_var(
        context.environment,
        context.connection.database_env_var,
        context.resource_id,
    )
    collection = context.resource_id.rsplit(":", 1)[-1] or context.resource_id
    project = context.environment.resolved_gcp_project()
    return FirestoreBackend(collection=collection, project=project, database=database)


def build_gcs_blob(context: BindingBlobFactoryContext[GcsBlobConnectionRef]) -> Any:
    from skaal.backends.implementations.blob import GCSBlobBackend

    bucket = require_env_var(
        context.environment,
        context.connection.bucket_env_var,
        context.resource_id,
    )
    return GCSBlobBackend(bucket=bucket, namespace=context.target_namespace)


def build_pubsub_channel(
    context: BindingChannelFactoryContext[PubsubChannelConnectionRef],
) -> Any:
    from skaal.backends.implementations.messaging import PubsubChannelBackend

    topic = require_env_var(
        context.environment,
        context.connection.topic_env_var,
        context.resource_id,
    )
    project = require_project(context.environment, context.resource_id)
    return PubsubChannelBackend(project=project, topic=topic)


def build_postgres_relational(
    context: BindingRelationalFactoryContext[GcpPostgresRelationalConnectionRef],
) -> Any:
    """Build a Postgres backend wired against Cloud SQL.

    The Cloud SQL synth emits two env vars per resource:
    ``SKAAL_DB_<slug>_CONN`` (the instance connection name) and
    ``SKAAL_DB_<slug>_SECRET`` (Secret Manager secret id holding the
    username/password/dbname JSON).
    """
    from skaal.backends.implementations.data import PostgresBackend

    conn_name = require_env_var(
        context.environment,
        context.connection.connection_name_env_var,
        context.resource_id,
    )
    secret_id = require_env_var(
        context.environment,
        context.connection.secret_id_env_var,
        context.resource_id,
    )
    project = context.environment.resolved_gcp_project()
    payload = load_secret_payload(secret_id, project=project)
    username = require_secret_field(payload, "username", context.resource_id)
    password = require_secret_field(payload, "password", context.resource_id)
    db_name = str(payload.get("dbname") or payload.get("db_name") or "skaal")
    # Cloud Run uses Unix socket connections by default for Cloud SQL.
    socket_path = f"/cloudsql/{conn_name}"
    dsn = (
        f"postgresql://{quote_plus(username)}:{quote_plus(password)}@/{db_name}?host={socket_path}"
    )
    return PostgresBackend(dsn=dsn, namespace=context.target_namespace)


def build_bigquery_relational(
    context: BindingRelationalFactoryContext[BigQueryRelationalConnectionRef],
) -> Any:
    """Build a `BigQueryBackend` from the GCP synth's emitted env vars."""
    from skaal.backends.implementations.data import BigQueryBackend

    dataset = require_env_var(
        context.environment,
        context.connection.dataset_env_var,
        context.resource_id,
    )
    project = require_env_var(
        context.environment,
        context.connection.project_env_var,
        context.resource_id,
    )
    return BigQueryBackend(project=project, dataset=dataset)


def load_secret_payload(secret_id: str, *, project: str | None) -> dict[str, Any]:
    """Read a Secret Manager secret's latest version as JSON."""
    try:
        client = _secretmanager_client()
    except MissingExtraError as exc:  # pragma: no cover - exercised when extras absent
        raise RuntimeWiringError(str(exc)) from exc
    name = f"projects/{project or '-'}/secrets/{secret_id}/versions/latest"
    try:
        response = client.access_secret_version(request={"name": name})
    except Exception as exc:
        raise RuntimeWiringError(
            f"Failed to read Secret Manager secret {secret_id!r}: {exc}"
        ) from exc

    raw = response.payload.data.decode("utf-8")
    try:
        payload_obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeWiringError(
            f"Secret Manager payload for {secret_id!r} is not valid JSON: {exc}"
        ) from exc
    if not isinstance(payload_obj, dict):
        raise RuntimeWiringError(f"Secret Manager payload for {secret_id!r} must be a JSON object.")
    return cast(dict[str, Any], payload_obj)


def require_secret_field(payload: dict[str, Any], key: str, resource_id: str) -> str:
    value = payload.get(key)
    if isinstance(value, str) and value:
        return value
    raise RuntimeWiringError(
        f"Secret Manager payload for resource {resource_id!r} is missing field {key!r}."
    )


def require_env_var(env: RuntimeEnvironmentSettings, key: str, resource_id: str) -> str:
    return env.require(key, resource_id=resource_id)


def require_project(env: RuntimeEnvironmentSettings, resource_id: str) -> str:
    project = env.resolved_gcp_project()
    if project:
        return project
    raise RuntimeWiringError(
        f"Missing required runtime env var 'GOOGLE_CLOUD_PROJECT' for resource {resource_id!r}."
    )


__all__ = [
    "build_bigquery_relational",
    "build_firestore_store",
    "build_gcs_blob",
    "build_postgres_relational",
    "build_pubsub_channel",
]
