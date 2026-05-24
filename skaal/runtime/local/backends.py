"""Backend factory helpers for the built-in local runtime target."""

from __future__ import annotations

from typing import Any

from skaal.errors import MissingExtraError, RuntimeWiringError
from skaal.runtime._registry import RuntimeBackendFactoryContext


def build_sqlite_store(context: RuntimeBackendFactoryContext) -> Any:
    from skaal.backends.implementations.data import SqliteBackend

    bound = require_planned_resource(context)
    path: str = bound.options.get("path", "skaal_local.db")
    return SqliteBackend(path=path, namespace=context.target.__name__)


def build_redis_store(context: RuntimeBackendFactoryContext) -> Any:
    try:
        from skaal.backends.implementations.data import RedisBackend
    except Exception as exc:  # pragma: no cover - import error path
        raise MissingExtraError(
            "redis adapter requires `redis>=5` — install the `redis` extra."
        ) from exc

    bound = require_planned_resource(context)
    url: str = bound.options.get("url", "redis://localhost:6379/0")
    return RedisBackend(url=url, namespace=context.target.__name__)


def build_filesystem_blob(context: RuntimeBackendFactoryContext) -> Any:
    from skaal.backends.implementations.blob import FileBlobBackend

    bound = require_planned_resource(context)
    root: str = bound.options.get("root", "./skaal_blob")
    return FileBlobBackend(root_path=root, namespace=context.target.__name__)


def build_sqlite_relational(context: RuntimeBackendFactoryContext) -> Any:
    from skaal.backends.implementations.data import SqliteBackend

    bound = require_planned_resource(context)
    path: str = bound.options.get("path", "skaal_local.db")
    return SqliteBackend(path=path, namespace=context.target.__name__)


def build_in_process_channel(context: RuntimeBackendFactoryContext) -> Any:
    return None


def build_bigquery_relational(context: RuntimeBackendFactoryContext) -> Any:
    """Construct a `BigQueryBackend` for a locally-running app pinned to BigQuery.

    Reads `project` / `dataset` / `location` from the planned resource's
    ``options``; the bind layer enriches these from the env's typed
    `gcp.bigquery` config (ADR 043 §4.2) so a single `app.env(...)` call
    is enough to point `skaal run` at real BigQuery.
    """
    from skaal.backends.implementations.data import BigQueryBackend

    bound = require_planned_resource(context)
    project = bound.options.get("project", "")
    dataset = bound.options.get("dataset", "")
    location = bound.options.get("location", "US")
    if not project or not dataset:
        raise RuntimeWiringError(
            "BigQuery local runtime requires `project` and `dataset` on the env's "
            "`gcp.bigquery` config — set them via "
            "`app.env(name, gcp=GcpEnvConfig(bigquery=BigQueryConfig(...)))`."
        )
    return BigQueryBackend(project=project, dataset=dataset, location=location)


def require_planned_resource(context: RuntimeBackendFactoryContext) -> Any:
    bound = context.planned_resource
    if bound is None:
        raise RuntimeWiringError(
            f"Runtime target {context.target_name!r} requires a planned resource for "
            f"{context.resource_kind.value}/{context.backend_name}."
        )
    return bound


__all__ = [
    "build_bigquery_relational",
    "build_filesystem_blob",
    "build_in_process_channel",
    "build_redis_store",
    "build_sqlite_relational",
    "build_sqlite_store",
]
