"""Registration for the built-in GCP runtime target (ADR 042)."""

from __future__ import annotations

from skaal.runtime._registry import (
    RuntimeTargetRegistration,
    register_runtime_target,
)
from skaal.runtime._wiring import (
    wire_blob_binding,
    wire_channel_binding,
    wire_relational_binding,
    wire_store_binding,
)
from skaal.runtime.gcp.backends import (
    build_bigquery_relational,
    build_firestore_store,
    build_gcs_blob,
    build_postgres_relational,
    build_pubsub_channel,
)
from skaal.runtime.models import (
    BigQueryRelationalConnectionRef,
    FirestoreStoreConnectionRef,
    GcpPostgresRelationalConnectionRef,
    GcsBlobConnectionRef,
    PubsubChannelConnectionRef,
    RedisChannelConnectionRef,
    RedisStoreConnectionRef,
)

GCP_RUNTIME_TARGET_NAME = "gcp"
GCP_RUNTIME_TARGET = RuntimeTargetRegistration(name=GCP_RUNTIME_TARGET_NAME)


def register_builtin_runtime_target() -> RuntimeTargetRegistration:
    register_runtime_target(GCP_RUNTIME_TARGET)

    GCP_RUNTIME_TARGET.register_store_binding_wirer(wire_store_binding)
    GCP_RUNTIME_TARGET.register_blob_binding_wirer(wire_blob_binding)
    GCP_RUNTIME_TARGET.register_relational_binding_wirer(wire_relational_binding)
    GCP_RUNTIME_TARGET.register_channel_binding_wirer(wire_channel_binding)

    GCP_RUNTIME_TARGET.register_store_backend_factory(
        "firestore",
        build_firestore_store,
        connection_cls=FirestoreStoreConnectionRef,
    )
    # Reuse the Redis store factory from the AWS package so plain Redis pins
    # work on GCP without duplicating the wiring code.
    from skaal.runtime.aws.backends import build_redis_store

    GCP_RUNTIME_TARGET.register_store_backend_factory(
        "redis",
        build_redis_store,
        connection_cls=RedisStoreConnectionRef,
    )
    GCP_RUNTIME_TARGET.register_blob_backend_factory(
        "gcs",
        build_gcs_blob,
        connection_cls=GcsBlobConnectionRef,
    )
    GCP_RUNTIME_TARGET.register_relational_backend_factory(
        "postgres",
        build_postgres_relational,
        connection_cls=GcpPostgresRelationalConnectionRef,
    )
    GCP_RUNTIME_TARGET.register_relational_backend_factory(
        "bigquery",
        build_bigquery_relational,
        connection_cls=BigQueryRelationalConnectionRef,
    )
    GCP_RUNTIME_TARGET.register_channel_backend_factory(
        "pubsub",
        build_pubsub_channel,
        connection_cls=PubsubChannelConnectionRef,
    )
    # The Redis-channel factory is reused from AWS for cross-cloud parity.
    from skaal.runtime.aws.backends import build_redis_channel

    GCP_RUNTIME_TARGET.register_channel_backend_factory(
        "redis-channel",
        build_redis_channel,
        connection_cls=RedisChannelConnectionRef,
    )
    return GCP_RUNTIME_TARGET


__all__ = [
    "GCP_RUNTIME_TARGET",
    "GCP_RUNTIME_TARGET_NAME",
    "register_builtin_runtime_target",
]
