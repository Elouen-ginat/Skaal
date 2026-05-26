"""Typing helpers for backend-native client surfaces.

These aliases and protocols let backend tokens describe the concrete object
returned by `await <Primitive>.native()` without importing optional cloud SDKs
at type-check time. Base dependencies use their real runtime classes; optional
SDK-backed surfaces use local protocols that expose the operations Skaal sends
callers toward today.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, TypeAlias

import aiosqlite

if TYPE_CHECKING:
    from redis.asyncio.client import Redis as RedisClient

SqliteNativeClient: TypeAlias = aiosqlite.Connection
if TYPE_CHECKING:
    RedisNativeClient: TypeAlias = RedisClient[Any]
else:
    RedisNativeClient = object


class BlobHandleProtocol(Protocol):
    def __enter__(self) -> BlobHandleProtocol: ...

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None: ...

    def read(self) -> bytes | str: ...

    def write(self, data: bytes) -> int: ...


class BlobFilesystem(Protocol):
    def makedirs(self, path: str, exist_ok: bool = False) -> None: ...

    def exists(self, path: str, **kwargs: Any) -> bool: ...

    def open(self, path: str, mode: str = "rb", **kwargs: Any) -> BlobHandleProtocol: ...

    def info(self, path: str, **kwargs: Any) -> dict[str, Any]: ...

    def rm(self, path: str, recursive: bool = False, maxdepth: Any | None = None) -> None: ...

    def find(
        self,
        path: str,
        maxdepth: Any | None = None,
        withdirs: bool = False,
        detail: bool = False,
        **kwargs: Any,
    ) -> list[str]: ...

    def cat_file(
        self,
        path: str,
        start: Any | None = None,
        end: Any | None = None,
        **kwargs: Any,
    ) -> bytes | str: ...

    def close(self) -> None: ...


class AsyncpgConnectionProtocol(Protocol):
    async def execute(self, query: str, *args: Any) -> Any: ...

    async def fetch(self, query: str, *args: Any) -> Any: ...

    async def fetchrow(self, query: str, *args: Any) -> Any: ...


class AsyncpgAcquireProtocol(Protocol):
    async def __aenter__(self) -> AsyncpgConnectionProtocol: ...

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None: ...


class AsyncpgPoolProtocol(Protocol):
    def acquire(self) -> AsyncpgAcquireProtocol: ...

    async def close(self) -> None: ...


class DynamoDbClientProtocol(Protocol):
    def get_item(self, **kwargs: Any) -> dict[str, Any]: ...

    def put_item(self, **kwargs: Any) -> dict[str, Any]: ...

    def delete_item(self, **kwargs: Any) -> dict[str, Any]: ...

    def update_item(self, **kwargs: Any) -> dict[str, Any]: ...

    def query(self, **kwargs: Any) -> dict[str, Any]: ...

    def scan(self, **kwargs: Any) -> dict[str, Any]: ...

    def describe_table(self, **kwargs: Any) -> dict[str, Any]: ...

    def update_table(self, **kwargs: Any) -> dict[str, Any]: ...


class FirestoreClientProtocol(Protocol):
    def collection(self, path: str) -> Any: ...

    def batch(self) -> Any: ...

    def transaction(self) -> Any: ...

    def close(self) -> None: ...


class BigQueryJobProtocol(Protocol):
    def result(self) -> Any: ...


class BigQueryClientProtocol(Protocol):
    def create_dataset(self, dataset: Any, *, exists_ok: bool = False) -> Any: ...

    def create_table(self, table: Any, *, exists_ok: bool = False) -> Any: ...

    def insert_rows_json(self, table: str, rows: list[dict[str, Any]]) -> Any: ...

    def query(self, query: str, *args: Any, **kwargs: Any) -> BigQueryJobProtocol: ...


class SqsClientProtocol(Protocol):
    def send_message(self, **kwargs: Any) -> dict[str, Any]: ...

    def receive_message(self, **kwargs: Any) -> dict[str, Any]: ...

    def delete_message(self, **kwargs: Any) -> dict[str, Any]: ...


class PubsubPublishFutureProtocol(Protocol):
    def result(self, timeout: float | None = None) -> str: ...


class PubsubPublisherClientProtocol(Protocol):
    def topic_path(self, project: str, topic: str) -> str: ...

    def publish(self, topic: str, data: bytes, **attrs: str) -> PubsubPublishFutureProtocol: ...

    def close(self) -> None: ...


class PubsubMessageProtocol(Protocol):
    data: bytes


class PubsubReceivedMessageProtocol(Protocol):
    ack_id: str
    message: PubsubMessageProtocol


class PubsubPullResponseProtocol(Protocol):
    received_messages: list[PubsubReceivedMessageProtocol]


class PubsubSubscriberClientProtocol(Protocol):
    def subscription_path(self, project: str, subscription: str) -> str: ...

    def create_subscription(self, request: dict[str, Any]) -> Any: ...

    def pull(
        self, request: dict[str, Any], timeout: float | None = None
    ) -> PubsubPullResponseProtocol: ...

    def acknowledge(self, request: dict[str, Any]) -> Any: ...

    def close(self) -> None: ...


__all__ = [
    "AsyncpgConnectionProtocol",
    "AsyncpgPoolProtocol",
    "BigQueryClientProtocol",
    "BlobFilesystem",
    "DynamoDbClientProtocol",
    "FirestoreClientProtocol",
    "PubsubPublisherClientProtocol",
    "PubsubReceivedMessageProtocol",
    "PubsubSubscriberClientProtocol",
    "RedisNativeClient",
    "SqliteNativeClient",
    "SqsClientProtocol",
]
