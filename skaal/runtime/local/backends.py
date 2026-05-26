"""Backend factory helpers for the built-in local runtime target."""

from __future__ import annotations

from typing import Any

from skaal.errors import MissingExtraError, RuntimeWiringError
from skaal.runtime._factory import (
    BigQueryRuntimeConfig,
    FilesystemBlobRuntimeConfig,
    InProcessChannelRuntimeConfig,
    LocalBlobFactoryContext,
    LocalChannelFactoryContext,
    LocalRelationalFactoryContext,
    LocalStoreFactoryContext,
    RedisRuntimeConfig,
    SqliteRuntimeConfig,
)


def build_sqlite_store(context: LocalStoreFactoryContext[SqliteRuntimeConfig]) -> Any:
    from skaal.backends.implementations.data import SqliteBackend

    return SqliteBackend(path=context.config.path, namespace=context.target_namespace)


def build_redis_store(context: LocalStoreFactoryContext[RedisRuntimeConfig]) -> Any:
    try:
        from skaal.backends.implementations.data import RedisBackend
    except Exception as exc:  # pragma: no cover - import error path
        raise MissingExtraError(
            "redis adapter requires `redis>=5` — install the `redis` extra."
        ) from exc

    return RedisBackend(url=context.config.url, namespace=context.target_namespace)


def build_filesystem_blob(context: LocalBlobFactoryContext[FilesystemBlobRuntimeConfig]) -> Any:
    from skaal.backends.implementations.blob import FileBlobBackend

    return FileBlobBackend(root_path=context.config.root, namespace=context.target_namespace)


def build_sqlite_relational(context: LocalRelationalFactoryContext[SqliteRuntimeConfig]) -> Any:
    from skaal.backends.implementations.data import SqliteBackend

    return SqliteBackend(path=context.config.path, namespace=context.target_namespace)


def build_in_process_channel(
    context: LocalChannelFactoryContext[InProcessChannelRuntimeConfig],
) -> Any:
    from skaal.backends.implementations.messaging import InProcessChannelBackend

    return InProcessChannelBackend(maxsize=context.config.buffer)


def build_bigquery_relational(
    context: LocalRelationalFactoryContext[BigQueryRuntimeConfig],
) -> Any:
    """Construct a `BigQueryBackend` for a locally-running app pinned to BigQuery.

    Reads `project` / `dataset` / `location` from the planned resource's
    ``options``; the bind layer enriches these from the env's typed
    `gcp.bigquery` config (ADR 043 §4.2) so a single `app.env(...)` call
    is enough to point `skaal run` at real BigQuery.
    """
    from skaal.backends.implementations.data import BigQueryBackend

    project = context.config.project or ""
    dataset = context.config.dataset or ""
    location = context.config.location
    if not project or not dataset:
        raise RuntimeWiringError(
            "BigQuery local runtime requires `project` and `dataset` on the env's "
            "`gcp.bigquery` config — set them via "
            "`app.env(name, gcp=GcpEnvConfig(bigquery=BigQueryConfig(...)))`."
        )
    return BigQueryBackend(project=project, dataset=dataset, location=location)


__all__ = [
    "build_bigquery_relational",
    "build_filesystem_blob",
    "build_in_process_channel",
    "build_redis_store",
    "build_sqlite_relational",
    "build_sqlite_store",
]
