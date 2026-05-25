from __future__ import annotations

from typing import cast

from skaal import App, Store, blueprint
from skaal.inference import EdgeKind
from skaal.permissions.verbs import PermissionVerb


def _inferred_id(target: object) -> str:
    inferred = getattr(target, "__skaal_inferred__")
    return cast(str, inferred.id)


def test_explicit_permissions_add_to_inferred_permissions() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    @app.expose(reads=(Sessions,))
    async def login(user_id: str) -> None:
        await Sessions.set(user_id, {"id": user_id})

    resource = next(
        resource for resource in blueprint(app).resources if resource.id == _inferred_id(login)
    )

    assert resource.overrides.permissions.by_target() == {
        _inferred_id(Sessions): frozenset({PermissionVerb.READ, PermissionVerb.WRITE})
    }


def test_suppress_removes_inferred_permissions_but_keeps_explicit() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    @app.expose(writes=(Sessions,), suppress=(Sessions,))
    async def login(user_id: str) -> dict[str, str] | None:
        return await Sessions.get(user_id)

    resource = next(
        resource for resource in blueprint(app).resources if resource.id == _inferred_id(login)
    )

    assert resource.overrides.permissions.by_target() == {
        _inferred_id(Sessions): frozenset({PermissionVerb.WRITE})
    }


def test_explicit_invoke_adds_blueprint_edge() -> None:
    app = App("svc")

    @app.expose()
    async def child(name: str) -> str:
        return name

    @app.expose(invokes=(child,))
    async def parent(name: str) -> str:
        return name.upper()

    edges = {(edge.source_id, edge.target_id, edge.kind) for edge in blueprint(app).edges}

    assert (_inferred_id(parent), _inferred_id(child), EdgeKind.INVOKES) in edges


def test_explicit_admin_permissions_do_not_emit_dependency_edges() -> None:
    app = App("svc")

    @app.storage()
    class Sessions(Store[dict[str, str]]):
        pass

    @app.expose(admins=(Sessions,))
    async def migrate() -> None:
        return None

    plan = blueprint(app)
    resource = next(resource for resource in plan.resources if resource.id == _inferred_id(migrate))

    assert resource.overrides.permissions.by_target() == {
        _inferred_id(Sessions): frozenset({PermissionVerb.ADMIN})
    }
    assert not any(
        edge.source_id == _inferred_id(migrate) and edge.target_id == _inferred_id(Sessions)
        for edge in plan.edges
    )
