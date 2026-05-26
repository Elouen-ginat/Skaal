"""Channel and queue backend implementations."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from skaal._optional import SkaalExtra, optional_import
from skaal.backends._native_types import (
    PubsubPublisherClientProtocol,
    PubsubSubscriberClientProtocol,
    RedisNativeClient,
    SqsClientProtocol,
)

if TYPE_CHECKING:

    def _pubsub_clients() -> tuple[
        PubsubPublisherClientProtocol, PubsubSubscriberClientProtocol
    ]: ...

    def _sqs_client(region: str | None) -> SqsClientProtocol: ...
else:

    def _pubsub_clients() -> tuple[PubsubPublisherClientProtocol, PubsubSubscriberClientProtocol]:
        pubsub = optional_import(
            "google.cloud.pubsub_v1",
            extra=SkaalExtra.PUBSUB,
            feature="GCP Pub/Sub channel",
        )
        return (
            cast(PubsubPublisherClientProtocol, pubsub.PublisherClient()),
            cast(PubsubSubscriberClientProtocol, pubsub.SubscriberClient()),
        )

    def _sqs_client(region: str | None) -> SqsClientProtocol:
        boto3 = optional_import("boto3", extra=SkaalExtra.AWS, feature="SQS channel")
        return cast(SqsClientProtocol, boto3.client("sqs", region_name=region))


class RedisStreamChannel:
    """
    Distributed pub/sub channel backed by Redis Streams.

    Each topic is a Redis Stream keyed as ``skaal:ch:{namespace}:{topic}``.
    Subscribers use ``XREADGROUP`` with consumer groups for at-least-once
    delivery. A ``subscribe()`` call auto-creates the consumer group on
    first use.
    """

    def __init__(
        self,
        url: str = "redis://localhost:6379",
        namespace: str = "default",
    ) -> None:
        self.url = url
        self.namespace = namespace
        self._client: Any = None

    def _stream_key(self, topic: str) -> str:
        return f"skaal:ch:{self.namespace}:{topic}"

    async def connect(self) -> None:
        aioredis = optional_import(
            "redis.asyncio",
            extra=SkaalExtra.REDIS,
            feature="Redis stream channel",
        )

        self._client = aioredis.from_url(  # type: ignore[no-untyped-call]
            self.url, decode_responses=True
        )

    async def _ensure_connected(self) -> None:
        if self._client is None:
            await self.connect()

    async def publish(self, topic: str, message: Any) -> str:
        await self._ensure_connected()
        key = self._stream_key(topic)
        payload = json.dumps(message) if not isinstance(message, str) else message
        msg_id: str = await self._client.xadd(key, {"data": payload})
        return msg_id

    async def subscribe(
        self,
        topic: str,
        *,
        group: str = "default",
        consumer: str = "worker-0",
        from_beginning: bool = False,
        poll_interval_ms: int = 100,
        batch_size: int = 10,
    ) -> AsyncIterator[dict[str, Any]]:
        await self._ensure_connected()
        key = self._stream_key(topic)

        start_id = "0" if from_beginning else "$"
        try:
            await self._client.xgroup_create(key, group, id=start_id, mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

        while True:
            entries = await self._client.xreadgroup(
                groupname=group,
                consumername=consumer,
                streams={key: ">"},
                count=batch_size,
                block=poll_interval_ms,
            )
            if not entries:
                continue
            for _stream_name, messages in entries:
                for msg_id, fields in messages:
                    raw = fields.get("data", "{}")
                    try:
                        payload = json.loads(raw)
                    except (json.JSONDecodeError, TypeError):
                        payload = {"data": raw}

                    if isinstance(payload, dict):
                        payload["_id"] = msg_id
                    else:
                        payload = {"data": payload, "_id": msg_id}

                    yield payload

    async def ack(self, topic: str, group: str, message_id: str) -> None:
        await self._ensure_connected()
        await self._client.xack(self._stream_key(topic), group, message_id)

    async def pending(self, topic: str, group: str) -> int:
        await self._ensure_connected()
        info: Any = await self._client.xpending(self._stream_key(topic), group)
        if isinstance(info, dict):
            mapping = cast(dict[str, Any], info)
            return int(mapping.get("pending", 0))
        if isinstance(info, (list, tuple)):
            seq = cast(list[Any], list(cast(Any, info)))
            if seq:
                return int(seq[0])
        return 0

    async def stream_length(self, topic: str) -> int:
        await self._ensure_connected()
        return await self._client.xlen(self._stream_key(topic))

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def native(self) -> RedisNativeClient:
        await self._ensure_connected()
        return cast(RedisNativeClient, self._client)

    def __repr__(self) -> str:
        return f"RedisStreamChannel(url={self.url!r}, namespace={self.namespace!r})"


class InProcessChannelBackend:
    """In-memory channel backend used by the local runtime."""

    def __init__(self, *, maxsize: int = 0) -> None:
        self.maxsize = maxsize
        self._queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=maxsize)

    async def send(self, item: Any) -> None:
        await self._queue.put(item)

    async def receive(self) -> AsyncIterator[Any]:
        while True:
            item = await self._queue.get()
            try:
                yield item
            finally:
                self._queue.task_done()

    async def native(self) -> asyncio.Queue[Any]:
        return self._queue

    def __repr__(self) -> str:
        return f"InProcessChannelBackend(maxsize={self.maxsize!r})"


@dataclass(frozen=True)
class PubsubChannelNative:
    publisher: PubsubPublisherClientProtocol
    subscriber: PubsubSubscriberClientProtocol
    topic_path: str
    subscription_path: str


class PubsubChannelBackend:
    """Thin async wrapper over one Pub/Sub topic used as a Skaal channel."""

    def __init__(
        self,
        *,
        project: str,
        topic: str,
        subscription: str | None = None,
        wait_time_seconds: float = 10.0,
    ) -> None:
        self.project = project
        self.topic = topic
        self.subscription = subscription or f"{self._topic_id()}-skaal-runtime"
        self.wait_time_seconds = wait_time_seconds
        self._native: PubsubChannelNative | None = None
        self._subscription_ready = False

    def _topic_id(self) -> str:
        return self.topic.rsplit("/", 1)[-1]

    def _topic_path(self, publisher: PubsubPublisherClientProtocol) -> str:
        if self.topic.startswith("projects/"):
            return self.topic
        return publisher.topic_path(self.project, self.topic)

    def _subscription_path(self, subscriber: PubsubSubscriberClientProtocol) -> str:
        if self.subscription.startswith("projects/"):
            return self.subscription
        return subscriber.subscription_path(self.project, self.subscription)

    def _ensure_native(self) -> PubsubChannelNative:
        native = self._native
        if native is None:
            publisher, subscriber = _pubsub_clients()
            native = PubsubChannelNative(
                publisher=publisher,
                subscriber=subscriber,
                topic_path=self._topic_path(publisher),
                subscription_path=self._subscription_path(subscriber),
            )
            self._native = native
        return native

    async def _run(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(fn, *args, **kwargs)

    async def _ensure_subscription(self) -> PubsubChannelNative:
        native = self._ensure_native()
        if self._subscription_ready:
            return native

        try:
            await self._run(
                native.subscriber.create_subscription,
                request={"name": native.subscription_path, "topic": native.topic_path},
            )
        except Exception as exc:
            type_name = type(exc).__name__.lower()
            detail = str(exc).lower()
            if "alreadyexists" not in type_name and "already exists" not in detail:
                raise

        self._subscription_ready = True
        return native

    async def send(self, item: Any) -> None:
        native = self._ensure_native()
        if isinstance(item, bytes):
            data = item
        elif isinstance(item, str):
            data = item.encode("utf-8")
        else:
            data = json.dumps(item).encode("utf-8")
        future = native.publisher.publish(native.topic_path, data)
        await self._run(future.result)

    async def receive(self) -> AsyncIterator[Any]:
        native = await self._ensure_subscription()
        while True:
            response = await self._run(
                native.subscriber.pull,
                request={"subscription": native.subscription_path, "max_messages": 1},
                timeout=self.wait_time_seconds,
            )
            messages = list(getattr(response, "received_messages", ()))
            if not messages:
                continue

            for received in messages:
                raw = received.message.data
                try:
                    payload: Any = json.loads(raw.decode("utf-8"))
                except (AttributeError, UnicodeDecodeError, json.JSONDecodeError):
                    payload = raw
                await self._run(
                    native.subscriber.acknowledge,
                    request={
                        "subscription": native.subscription_path,
                        "ack_ids": [received.ack_id],
                    },
                )
                yield payload

    async def close(self) -> None:
        native = self._native
        if native is None:
            return
        for client in (native.publisher, native.subscriber):
            close = getattr(client, "close", None)
            if callable(close):
                await self._run(close)
        self._native = None
        self._subscription_ready = False

    async def native(self) -> PubsubChannelNative:
        return self._ensure_native()

    def __repr__(self) -> str:
        return (
            f"PubsubChannelBackend(project={self.project!r}, topic={self.topic!r}, "
            f"subscription={self.subscription!r})"
        )


class SqsChannelBackend:
    """Thin async wrapper over one SQS queue used as a Skaal channel."""

    def __init__(
        self,
        queue_url: str,
        *,
        region: str | None = None,
        wait_time_seconds: int = 10,
    ) -> None:
        self.queue_url = queue_url
        self.region = region
        self.wait_time_seconds = wait_time_seconds
        self._client: SqsClientProtocol | None = None

    def _get_client(self) -> SqsClientProtocol:
        if self._client is None:
            self._client = _sqs_client(self.region)
        return self._client

    async def _run(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(fn, *args, **kwargs)

    async def send(self, item: Any) -> None:
        client = self._get_client()
        body = item if isinstance(item, str) else json.dumps(item)
        await self._run(client.send_message, QueueUrl=self.queue_url, MessageBody=body)

    async def receive(self) -> AsyncIterator[Any]:
        client = self._get_client()
        while True:
            response = await self._run(
                client.receive_message,
                QueueUrl=self.queue_url,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=self.wait_time_seconds,
            )
            messages = response.get("Messages", [])
            if not messages:
                continue

            for message in messages:
                body = message.get("Body", "")
                try:
                    payload: Any = json.loads(body)
                except json.JSONDecodeError:
                    payload = body
                yield payload
                receipt_handle = message.get("ReceiptHandle")
                if receipt_handle:
                    await self._run(
                        client.delete_message,
                        QueueUrl=self.queue_url,
                        ReceiptHandle=receipt_handle,
                    )

    async def native(self) -> SqsClientProtocol:
        return self._get_client()

    def __repr__(self) -> str:
        return f"SqsChannelBackend(queue_url={self.queue_url!r}, region={self.region!r})"


__all__ = [
    "InProcessChannelBackend",
    "PubsubChannelBackend",
    "PubsubChannelNative",
    "RedisStreamChannel",
    "SqsChannelBackend",
]
