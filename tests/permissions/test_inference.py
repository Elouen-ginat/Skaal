from __future__ import annotations

import warnings
from typing import Any, cast

from sqlmodel import Field, select

from skaal import App, BlobStore, Secret, Store, Topic, blueprint
from skaal.inference import EdgeKind, ResourceKind
from skaal.permissions.infer import infer_permissions
from skaal.permissions.verbs import PermissionVerb
from skaal.table import Table


def _inferred_id(target: object) -> str:
    inferred = getattr(target, "__skaal_inferred__")
    return cast(str, inferred.id)


def test_infer_permissions_detects_direct_store_calls() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    @app.expose()
    async def login(user_id: str) -> dict[str, str] | None:
        session = await Sessions.get(user_id)
        await Sessions.set(user_id, {"id": user_id})
        return session

    permissions = infer_permissions(login)

    assert permissions.by_target() == {
        _inferred_id(Sessions): frozenset({PermissionVerb.READ, PermissionVerb.WRITE})
    }


def test_infer_permissions_detects_sync_store_calls() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    @app.expose()
    def lookup(user_id: str) -> dict[str, str] | None:
        return Sessions.sync_get(user_id)

    permissions = infer_permissions(lookup)

    assert permissions.by_target() == {_inferred_id(Sessions): frozenset({PermissionVerb.READ})}


def test_infer_permissions_detects_blob_calls() -> None:
    app = App("svc")

    @app.storage(kind="blob")
    class Assets(BlobStore):
        pass

    @app.expose()
    async def upload(key: str) -> bool:
        exists = await Assets.exists(key)
        await Assets.put_bytes(key, b"payload")
        return exists

    permissions = infer_permissions(upload)

    assert permissions.by_target() == {
        _inferred_id(Assets): frozenset({PermissionVerb.READ, PermissionVerb.WRITE})
    }


def test_infer_permissions_detects_relational_session_calls() -> None:
    app = App("svc")

    @app.storage(kind="relational")
    class CommentRows(Table, table=True):
        id: int | None = Field(default=None, primary_key=True)
        body: str

    @app.expose()
    async def list_comments() -> list[CommentRows]:
        async with CommentRows.session() as session:
            result = await session.exec(select(CommentRows))
            return list(result)

    permissions = infer_permissions(list_comments)

    assert permissions.by_target() == {_inferred_id(CommentRows): frozenset({PermissionVerb.READ})}


def test_infer_permissions_detects_relational_session_writes() -> None:
    app = App("svc")

    @app.storage(kind="relational")
    class CommentWrites(Table, table=True):
        id: int | None = Field(default=None, primary_key=True)
        body: str

    @app.expose()
    async def add_comment(body: str) -> None:
        async with CommentWrites.session() as session:
            session.add(CommentWrites(body=body))
            await session.commit()

    permissions = infer_permissions(add_comment)

    assert permissions.by_target() == {
        _inferred_id(CommentWrites): frozenset({PermissionVerb.WRITE})
    }


def test_infer_permissions_detects_nested_helper_calls() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    async def fetch_session(user_id: str) -> dict[str, str] | None:
        return await Sessions.get(user_id)

    @app.expose()
    async def login(user_id: str) -> dict[str, str] | None:
        return await fetch_session(user_id)

    permissions = infer_permissions(login)

    assert permissions.by_target() == {_inferred_id(Sessions): frozenset({PermissionVerb.READ})}


def test_infer_permissions_detects_compute_invocations() -> None:
    app = App("svc")

    @app.expose()
    async def child(name: str) -> str:
        return name

    @app.expose()
    async def parent(name: str) -> str:
        return await child(name)

    permissions = infer_permissions(parent)

    assert permissions.by_target() == {_inferred_id(child): frozenset({PermissionVerb.INVOKE})}


def test_infer_permissions_warns_and_falls_back_for_native_calls() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, Any]]):
        pass

    @app.expose()
    async def login() -> None:
        await Sessions.native()  # type: ignore[misc]

    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        permissions = infer_permissions(login)

    assert permissions.by_target() == {
        _inferred_id(Sessions): frozenset({PermissionVerb.READ, PermissionVerb.WRITE})
    }
    assert any("native client calls" in str(warning.message) for warning in captured)


def test_blueprint_carries_declared_env_secret_permissions() -> None:
    app = App("svc")

    @app.expose(secrets=[Secret("API_TOKEN")])
    async def query() -> dict[str, str]:
        return {"status": "ok"}

    resource = next(
        resource for resource in blueprint(app).resources if resource.id == _inferred_id(query)
    )

    assert resource.overrides.permissions.by_target() == {
        "API_TOKEN": frozenset({PermissionVerb.READ})
    }


def test_blueprint_carries_declared_cloud_secret_permissions() -> None:
    app = App("svc")

    @app.expose(
        secrets=[
            Secret(
                "DB_DSN",
                provider="aws-secrets-manager",
                source="arn:aws:secretsmanager:eu-west-3:123:secret:db",
            )
        ]
    )
    async def query() -> dict[str, str]:
        return {"status": "ok"}

    resource = next(
        resource for resource in blueprint(app).resources if resource.id == _inferred_id(query)
    )

    assert resource.overrides.permissions.by_target() == {
        "arn:aws:secretsmanager:eu-west-3:123:secret:db": frozenset({PermissionVerb.READ})
    }


def test_blueprint_emits_edges_from_channel_permissions() -> None:
    app = App("svc")

    @app.channel()
    class Events(Topic[dict[str, str]]):
        pass

    events = app.get_channel(Events)

    @app.expose()
    async def fanout() -> None:
        await events.send({"kind": "ping"})
        async for _event in events.receive():
            break

    plan = blueprint(app)
    edges = {(edge.source_id, edge.target_id, edge.kind) for edge in plan.edges}

    assert (
        _inferred_id(fanout),
        _inferred_id(Events),
        EdgeKind.WRITES,
    ) in edges
    assert (
        _inferred_id(fanout),
        _inferred_id(Events),
        EdgeKind.SUBSCRIBES,
    ) in edges


def test_blueprint_emits_edges_from_relational_permissions() -> None:
    app = App("svc")

    @app.storage(kind="relational")
    class CommentEdges(Table, table=True):
        id: int | None = Field(default=None, primary_key=True)
        body: str

    @app.expose()
    async def list_comments() -> list[CommentEdges]:
        async with CommentEdges.session() as session:
            result = await session.exec(select(CommentEdges))
            return list(result)

    plan = blueprint(app)
    edges = {(edge.source_id, edge.target_id, edge.kind) for edge in plan.edges}

    assert (
        _inferred_id(list_comments),
        _inferred_id(CommentEdges),
        EdgeKind.READS,
    ) in edges


def test_blueprint_emits_edges_from_inferred_permissions() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    @app.expose()
    async def child(name: str) -> str:
        return name

    @app.expose()
    async def parent(user_id: str) -> dict[str, str] | None:
        await child(user_id)
        return await Sessions.get(user_id)

    plan = blueprint(app)
    edges = {(edge.source_id, edge.target_id, edge.kind) for edge in plan.edges}

    assert (
        _inferred_id(parent),
        _inferred_id(Sessions),
        EdgeKind.READS,
    ) in edges
    assert (
        _inferred_id(parent),
        _inferred_id(child),
        EdgeKind.INVOKES,
    ) in edges
    parent_resource = next(
        resource for resource in plan.resources if resource.id == _inferred_id(parent)
    )
    assert parent_resource.kind is ResourceKind.FUNCTION
    assert parent_resource.overrides.permissions.by_target() == {
        _inferred_id(Sessions): frozenset({PermissionVerb.READ}),
        _inferred_id(child): frozenset({PermissionVerb.INVOKE}),
    }
