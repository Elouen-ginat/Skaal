"""Registration for the built-in AWS runtime target."""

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
from skaal.runtime.aws.backends import (
    build_dynamodb_store,
    build_postgres_relational,
    build_redis_channel,
    build_redis_store,
    build_s3_blob,
    build_sqs_channel,
)
from skaal.runtime.models import (
    AwsPostgresRelationalConnectionRef,
    DynamoStoreConnectionRef,
    RedisChannelConnectionRef,
    RedisStoreConnectionRef,
    S3BlobConnectionRef,
    SqsChannelConnectionRef,
)

AWS_RUNTIME_TARGET_NAME = "aws"
AWS_RUNTIME_TARGET = RuntimeTargetRegistration(name=AWS_RUNTIME_TARGET_NAME)


def register_builtin_runtime_target() -> RuntimeTargetRegistration:
    register_runtime_target(AWS_RUNTIME_TARGET)

    AWS_RUNTIME_TARGET.register_store_binding_wirer(wire_store_binding)
    AWS_RUNTIME_TARGET.register_blob_binding_wirer(wire_blob_binding)
    AWS_RUNTIME_TARGET.register_relational_binding_wirer(wire_relational_binding)
    AWS_RUNTIME_TARGET.register_channel_binding_wirer(wire_channel_binding)

    AWS_RUNTIME_TARGET.register_store_backend_factory(
        "dynamodb",
        build_dynamodb_store,
        connection_cls=DynamoStoreConnectionRef,
    )
    AWS_RUNTIME_TARGET.register_store_backend_factory(
        "redis",
        build_redis_store,
        connection_cls=RedisStoreConnectionRef,
    )
    AWS_RUNTIME_TARGET.register_blob_backend_factory(
        "s3",
        build_s3_blob,
        connection_cls=S3BlobConnectionRef,
    )
    AWS_RUNTIME_TARGET.register_relational_backend_factory(
        "postgres",
        build_postgres_relational,
        connection_cls=AwsPostgresRelationalConnectionRef,
    )
    AWS_RUNTIME_TARGET.register_channel_backend_factory(
        "redis-channel",
        build_redis_channel,
        connection_cls=RedisChannelConnectionRef,
    )
    AWS_RUNTIME_TARGET.register_channel_backend_factory(
        "sqs",
        build_sqs_channel,
        connection_cls=SqsChannelConnectionRef,
    )
    return AWS_RUNTIME_TARGET


__all__ = [
    "AWS_RUNTIME_TARGET",
    "AWS_RUNTIME_TARGET_NAME",
    "register_builtin_runtime_target",
]
