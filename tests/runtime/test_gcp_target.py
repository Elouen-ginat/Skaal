"""Tests for the built-in GCP runtime target (ADR 042)."""

from __future__ import annotations

import sys
from types import ModuleType

import pytest

from skaal import App, Topic
from skaal.errors import RuntimeWiringError
from skaal.resources import Environment, LockFile, ResourceKind, Target
from skaal.runtime._registry import get_runtime_target
from skaal.runtime.gcp import wire_app_from_environment
from skaal.runtime.gcp.target import GCP_RUNTIME_TARGET_NAME
from skaal.runtime.models import RuntimeBindingManifest


def _bound_and_manifest(app: App) -> tuple[object, RuntimeBindingManifest]:
    env = Environment(project="test", name="prod", target=Target.GCP, region="us-central1")
    bound = app.plan(env, lock=LockFile())
    return bound, RuntimeBindingManifest.from_bound_plan(bound, env)


def _install_fake_pubsub_module(
    monkeypatch: pytest.MonkeyPatch,
    *,
    published: list[tuple[str, bytes]],
    created: list[dict[str, str]],
    pulled_messages: list[bytes],
    acked: list[dict[str, object]],
) -> None:
    google_mod = ModuleType("google")
    cloud_mod = ModuleType("google.cloud")
    pubsub_mod = ModuleType("google.cloud.pubsub_v1")

    class _Future:
        def result(self, timeout: float | None = None) -> str:
            _ = timeout
            return "message-1"

    class PublisherClient:
        def topic_path(self, project: str, topic: str) -> str:
            return f"projects/{project}/topics/{topic}"

        def publish(self, topic: str, data: bytes, **attrs: str) -> _Future:
            _ = attrs
            published.append((topic, data))
            return _Future()

        def close(self) -> None:
            return None

    class _Message:
        def __init__(self, data: bytes) -> None:
            self.data = data

    class _ReceivedMessage:
        def __init__(self, data: bytes) -> None:
            self.ack_id = "ack-1"
            self.message = _Message(data)

    class _PullResponse:
        def __init__(self, messages: list[bytes]) -> None:
            self.received_messages = [_ReceivedMessage(message) for message in messages]

    class SubscriberClient:
        def subscription_path(self, project: str, subscription: str) -> str:
            return f"projects/{project}/subscriptions/{subscription}"

        def create_subscription(self, request: dict[str, str]) -> object:
            created.append(request)
            return object()

        def pull(
            self,
            request: dict[str, object],
            timeout: float | None = None,
        ) -> _PullResponse:
            _ = request, timeout
            if not pulled_messages:
                return _PullResponse([])
            first = pulled_messages.pop(0)
            return _PullResponse([first])

        def acknowledge(self, request: dict[str, object]) -> object:
            acked.append(request)
            return object()

        def close(self) -> None:
            return None

    pubsub_mod.PublisherClient = PublisherClient
    pubsub_mod.SubscriberClient = SubscriberClient
    cloud_mod.pubsub_v1 = pubsub_mod
    google_mod.cloud = cloud_mod
    monkeypatch.setitem(sys.modules, "google", google_mod)
    monkeypatch.setitem(sys.modules, "google.cloud", cloud_mod)
    monkeypatch.setitem(sys.modules, "google.cloud.pubsub_v1", pubsub_mod)


def test_gcp_runtime_target_is_registered() -> None:
    target = get_runtime_target(GCP_RUNTIME_TARGET_NAME)
    assert target.name == GCP_RUNTIME_TARGET_NAME


def test_gcp_runtime_has_store_factories() -> None:
    target = get_runtime_target(GCP_RUNTIME_TARGET_NAME)
    assert target.has_backend_factory(ResourceKind.STORE, "firestore")
    assert target.has_backend_factory(ResourceKind.STORE, "redis")


def test_gcp_runtime_has_relational_factories() -> None:
    target = get_runtime_target(GCP_RUNTIME_TARGET_NAME)
    assert target.has_backend_factory(ResourceKind.RELATIONAL, "postgres")
    assert target.has_backend_factory(ResourceKind.RELATIONAL, "bigquery")


def test_gcp_runtime_has_blob_factory() -> None:
    target = get_runtime_target(GCP_RUNTIME_TARGET_NAME)
    assert target.has_backend_factory(ResourceKind.BLOB, "gcs")


def test_gcp_runtime_has_channel_factories() -> None:
    target = get_runtime_target(GCP_RUNTIME_TARGET_NAME)
    assert target.has_backend_factory(ResourceKind.CHANNEL, "pubsub")
    assert target.has_backend_factory(ResourceKind.CHANNEL, "redis-channel")


def test_local_runtime_accepts_bigquery_for_relational() -> None:
    """§12.6: `Table[BigQuery]` must run locally per `env.local.backends.bigquery`."""
    target = get_runtime_target("local")
    assert target.has_backend_factory(ResourceKind.RELATIONAL, "bigquery")


@pytest.mark.asyncio
async def test_wire_app_from_environment_wires_pubsub_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = App("events")

    @app.channel()
    class Events(Topic[dict]):
        pass

    _, manifest = _bound_and_manifest(app)
    [binding] = manifest.bindings
    [env_key] = binding.connection.env_var_keys

    published: list[tuple[str, bytes]] = []
    created: list[dict[str, str]] = []
    acked: list[dict[str, object]] = []
    pulled_messages = [b'{"kind": "pong"}']
    _install_fake_pubsub_module(
        monkeypatch,
        published=published,
        created=created,
        pulled_messages=pulled_messages,
        acked=acked,
    )

    wire_app_from_environment(
        app,
        manifest=manifest,
        env={env_key: "events-topic", "GOOGLE_CLOUD_PROJECT": "acme-prod"},
    )

    channel = app.get_channel(Events)
    assert channel._wired is True
    assert channel._backend_name == "pubsub"

    await channel.send({"kind": "ping"})
    assert published == [("projects/acme-prod/topics/events-topic", b'{"kind": "ping"}')]

    receiver = channel.receive()
    assert await anext(receiver) == {"kind": "pong"}
    await receiver.aclose()

    assert created == [
        {
            "name": "projects/acme-prod/subscriptions/events-topic-skaal-runtime",
            "topic": "projects/acme-prod/topics/events-topic",
        }
    ]
    assert acked == [
        {
            "subscription": "projects/acme-prod/subscriptions/events-topic-skaal-runtime",
            "ack_ids": ["ack-1"],
        }
    ]


def test_wire_app_from_environment_requires_project_for_pubsub() -> None:
    app = App("events")

    @app.channel()
    class Events(Topic[dict]):
        pass

    _, manifest = _bound_and_manifest(app)
    [binding] = manifest.bindings
    [env_key] = binding.connection.env_var_keys

    with pytest.raises(RuntimeWiringError, match="GOOGLE_CLOUD_PROJECT"):
        wire_app_from_environment(app, manifest=manifest, env={env_key: "events-topic"})
