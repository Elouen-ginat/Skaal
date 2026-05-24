"""Tests for `skaal.deploy.plan_artefacts`."""

from __future__ import annotations

from pathlib import Path

from skaal import App, Store
from skaal.binding.model import Environment, LockFile, Target
from skaal.deploy import AppSpec, plan_artefacts


def _bound_for(app: App, *, env: Environment | None = None):
    env = env or Environment(project="test", name="prod", target=Target.AWS, region="us-east-1")
    return app.plan(env, lock=LockFile()), env


def test_plan_artefacts_groups_function_builds_by_backend(tmp_path: Path) -> None:
    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    @app.expose()
    async def farewell(name: str) -> dict[str, str]:
        return {"bye": name}

    bound, env = _bound_for(app)
    plan = plan_artefacts(bound, env, AppSpec.for_app(app), out_dir=tmp_path)

    assert len(plan.artefacts) == 1
    [artefact] = plan.artefacts
    assert artefact.id == "functions-lambda"
    assert artefact.base_image == "ghcr.io/elouen-ginat/skaal/runtime-aws-py311:0.4.0"
    assert artefact.build_context == (tmp_path / "functions-lambda").resolve()
    assert len(artefact.bound_resources) == 2
    assert {plan.bindings[resource_id] for resource_id in artefact.bound_resources} == {artefact.id}


def test_plan_artefacts_skips_non_compute_resources(tmp_path: Path) -> None:
    app = App("svc")

    @app.storage()
    class Cache(Store[dict]):
        pass

    @app.expose()
    async def hit(key: str) -> dict:
        return await Cache.get(key) or {}

    bound, env = _bound_for(app)
    plan = plan_artefacts(bound, env, AppSpec.for_app(app), out_dir=tmp_path)

    assert len(plan.artefacts) == 1
    [artefact] = plan.artefacts
    assert artefact.id == "functions-lambda"
    assert all("Cache" not in resource_id for resource_id in plan.bindings)


def test_plan_artefacts_falls_back_from_published_image_for_custom_requirements(
    tmp_path: Path,
) -> None:
    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    bound, env = _bound_for(app)
    plan = plan_artefacts(
        bound,
        env,
        AppSpec.for_app(app),
        out_dir=tmp_path,
        requirements=["skaal[runtime,aws]", "httpx>=0.27"],
    )

    [artefact] = plan.artefacts
    assert artefact.base_image is None
