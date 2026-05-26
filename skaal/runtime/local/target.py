"""Registration for the built-in local runtime target."""

from __future__ import annotations

from skaal.resources import ResourceKind
from skaal.runtime._registry import (
    BigQueryRuntimeConfig,
    FilesystemBlobRuntimeConfig,
    InProcessChannelRuntimeConfig,
    RedisRuntimeConfig,
    RuntimeTargetRegistration,
    SqliteRuntimeConfig,
    register_runtime_target,
)
from skaal.runtime.local.adapters import (
    asgi as asgi_adapter,
)
from skaal.runtime.local.adapters import (
    blob as blob_adapter,
)
from skaal.runtime.local.adapters import (
    channel as channel_adapter,
)
from skaal.runtime.local.adapters import (
    function as function_adapter,
)
from skaal.runtime.local.adapters import (
    job as job_adapter,
)
from skaal.runtime.local.adapters import (
    relational as relational_adapter,
)
from skaal.runtime.local.adapters import (
    schedule as schedule_adapter,
)
from skaal.runtime.local.adapters import (
    secret as secret_adapter,
)
from skaal.runtime.local.adapters import (
    store as store_adapter,
)
from skaal.runtime.local.backends import (
    build_bigquery_relational,
    build_filesystem_blob,
    build_in_process_channel,
    build_redis_store,
    build_sqlite_relational,
    build_sqlite_store,
)

LOCAL_RUNTIME_TARGET_NAME = "local"
LOCAL_RUNTIME_TARGET = RuntimeTargetRegistration(name=LOCAL_RUNTIME_TARGET_NAME)


def register_builtin_runtime_target() -> RuntimeTargetRegistration:
    register_runtime_target(LOCAL_RUNTIME_TARGET)

    LOCAL_RUNTIME_TARGET.register_store_adapter(store_adapter.register)
    LOCAL_RUNTIME_TARGET.register_relational_adapter(relational_adapter.register)
    LOCAL_RUNTIME_TARGET.register_blob_adapter(blob_adapter.register)
    LOCAL_RUNTIME_TARGET.register_channel_adapter(channel_adapter.register)
    LOCAL_RUNTIME_TARGET.register_adapter(ResourceKind.FUNCTION, function_adapter.register)
    LOCAL_RUNTIME_TARGET.register_adapter(ResourceKind.SCHEDULE, schedule_adapter.register)
    LOCAL_RUNTIME_TARGET.register_adapter(ResourceKind.JOB, job_adapter.register)
    LOCAL_RUNTIME_TARGET.register_adapter(ResourceKind.ASGI_SERVICE, asgi_adapter.register)
    LOCAL_RUNTIME_TARGET.register_adapter(ResourceKind.SECRET, secret_adapter.register)

    LOCAL_RUNTIME_TARGET.register_store_backend_factory(
        "sqlite",
        build_sqlite_store,
        config_cls=SqliteRuntimeConfig,
    )
    LOCAL_RUNTIME_TARGET.register_store_backend_factory(
        "redis",
        build_redis_store,
        config_cls=RedisRuntimeConfig,
    )
    LOCAL_RUNTIME_TARGET.register_blob_backend_factory(
        "filesystem-blob",
        build_filesystem_blob,
        config_cls=FilesystemBlobRuntimeConfig,
    )
    LOCAL_RUNTIME_TARGET.register_relational_backend_factory(
        "sqlite",
        build_sqlite_relational,
        config_cls=SqliteRuntimeConfig,
    )
    LOCAL_RUNTIME_TARGET.register_relational_backend_factory(
        "bigquery",
        build_bigquery_relational,
        config_cls=BigQueryRuntimeConfig,
    )
    LOCAL_RUNTIME_TARGET.register_channel_backend_factory(
        "in-process",
        build_in_process_channel,
        config_cls=InProcessChannelRuntimeConfig,
    )
    return LOCAL_RUNTIME_TARGET


__all__ = [
    "LOCAL_RUNTIME_TARGET",
    "LOCAL_RUNTIME_TARGET_NAME",
    "register_builtin_runtime_target",
]
