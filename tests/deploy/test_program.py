"""Tests for `skaal.deploy.program.pulumi_program_for`.

The closure builder itself works without pulumi installed; only invoking
the closure requires the optional extras. These tests cover both halves.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from skaal import App, Store
from skaal._optional import SkaalExtra
from skaal.deploy import _registry as registry_module
from skaal.deploy import program as program_module
from skaal.deploy import pulumi_program_for
from skaal.deploy._protocol import SynthContext, SynthResult, TargetConfig
from skaal.errors import MissingExtraError
from skaal.resources import Edge, EdgeKind, Environment, LockFile, Target


def _bound_aws(app: App) -> tuple:
    env = Environment(project="test", name="prod", target=Target.AWS, region="us-east-1")
    return app.plan(env, lock=LockFile()), env


def test_deploy_extra_helpers_return_typed_extras() -> None:
    assert program_module._deploy_extra_for_target(Target.AWS) is SkaalExtra.AWS_DEPLOY
    assert program_module._deploy_extra_for_target(Target.GCP) is SkaalExtra.GCP_DEPLOY
    assert program_module._deploy_extra_for_target(Target.LOCAL) is SkaalExtra.DEPLOY
    assert program_module._deploy_extra_for_modules(["pulumi_gcp"]) is SkaalExtra.GCP_DEPLOY
    assert program_module._deploy_extra_for_modules(["pulumi_random"]) is SkaalExtra.AWS_DEPLOY
    assert program_module._deploy_extra_for_modules(["pulumi"]) is SkaalExtra.DEPLOY
    assert registry_module._deploy_extra_for_target(Target.AWS) is SkaalExtra.AWS_DEPLOY
    assert registry_module._deploy_extra_for_target(Target.GCP) is SkaalExtra.GCP_DEPLOY
    assert registry_module._deploy_extra_for_target(Target.LOCAL) is SkaalExtra.DEPLOY


def test_pulumi_program_for_returns_callable_without_pulumi(tmp_path: Path) -> None:
    """The closure builder must not require pulumi to be importable."""
    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    bound, env = _bound_aws(app)
    program = pulumi_program_for(bound, env, tmp_path)
    assert callable(program)


def test_program_invocation_unregistered_target_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When no target package can be imported, the closure raises clean."""
    import builtins

    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    bound, env = _bound_aws(app)
    program = pulumi_program_for(bound, env, tmp_path)

    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "skaal.deploy.aws" or name.startswith("pulumi"):
            raise ImportError(f"blocked: {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(MissingExtraError, match="skaal\\[aws-deploy\\]"):
        program()


def test_program_invocation_extras_missing_raises_missing_extra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the target imports but pulumi SDKs are missing, the closure raises."""
    import builtins

    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    bound, env = _bound_aws(app)
    # Force-import the target so it self-registers before we block pulumi.
    pytest.importorskip("pulumi_aws")
    import skaal.deploy.aws  # noqa: F401 — side effect

    program = pulumi_program_for(bound, env, tmp_path)
    real_import = builtins.__import__
    blocked = {"pulumi", "pulumi_aws", "pulumi_docker"}

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name in blocked:
            raise ImportError(f"blocked: {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(MissingExtraError, match="skaal\\[aws-deploy\\]"):
        program()


def test_pulumi_program_for_gcp_target_resolves(
    tmp_path: Path,
) -> None:
    """GCP now has a registered deploy package (ADR 042); the program builds."""
    app = App("svc")

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    env = Environment(project="test", name="gcp-prod", target=Target.GCP, region="us-central1")
    bound = app.plan(env, lock=LockFile())
    # `pulumi_program_for` returns a callable; we don't invoke it (that requires
    # a running event loop / Pulumi stack), but the build path must succeed.
    program = pulumi_program_for(bound, env, tmp_path)
    assert callable(program)


class _FakeTargetConfig(TargetConfig):
    pass


class _RecordingTarget:
    target = Target.AWS

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.peers_seen: dict[str, tuple[str, ...]] = {}

    def config_for(self, env: Environment) -> _FakeTargetConfig:
        return _FakeTargetConfig()

    def lookup_synth(self, backend_name: str):
        return self._synthesize

    def supported_backends(self) -> frozenset[str]:
        return frozenset({"*"})

    def _synthesize(self, ctx: SynthContext[Any]) -> SynthResult:
        self.calls.append(ctx.resource_id)
        self.peers_seen[ctx.resource_id] = tuple(ctx.peers)
        return SynthResult(resource_id=ctx.resource_id, primary=ctx.resource_id)


def test_synthesize_stack_uses_plan_edges_for_dependency_levels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skaal import deploy as deploy_api
    from skaal.deploy import program as program_module
    from skaal.resources import ResourceKind

    app = App("svc")

    @app.storage()
    class Cache(Store[dict]):
        pass

    @app.expose()
    async def orphan(name: str) -> dict[str, str]:
        return {"hello": name}

    @app.storage()
    class Audit(Store[dict]):
        pass

    @app.expose()
    async def hit(key: str) -> dict:
        return await Cache.get(key) or {}

    bound, env = _bound_aws(app)
    cache = next(resource for resource in bound.resources if resource.resource.id.endswith("Cache"))
    audit = next(resource for resource in bound.resources if resource.resource.id.endswith("Audit"))
    orphan_fn = next(
        resource
        for resource in bound.resources
        if resource.resource.kind is ResourceKind.FUNCTION
        and resource.resource.id.endswith("orphan")
    )
    hit_fn = next(
        resource
        for resource in bound.resources
        if resource.resource.kind is ResourceKind.FUNCTION and resource.resource.id.endswith("hit")
    )
    ordered_bound = bound.model_copy(
        update={
            "resources": (cache, orphan_fn, audit, hit_fn),
            "edges": (
                Edge(
                    source_id=hit_fn.resource.id,
                    target_id=cache.resource.id,
                    kind=EdgeKind.READS,
                ),
            ),
        }
    )

    target = _RecordingTarget()
    monkeypatch.setattr(program_module, "get_target", lambda _target: target)

    results = deploy_api.synthesize_stack(ordered_bound, env, tmp_path)

    assert tuple(results) == tuple(target.calls)
    assert target.calls == [
        cache.resource.id,
        orphan_fn.resource.id,
        audit.resource.id,
        hit_fn.resource.id,
    ]
    assert target.peers_seen[hit_fn.resource.id] == (
        cache.resource.id,
        orphan_fn.resource.id,
        audit.resource.id,
    )


def test_synthesize_stack_rejects_dependency_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skaal import deploy as deploy_api
    from skaal.deploy import program as program_module
    from skaal.resources import ResourceKind

    app = App("svc")

    @app.expose()
    async def left(name: str) -> dict[str, str]:
        return {"left": name}

    @app.expose()
    async def right(name: str) -> dict[str, str]:
        return {"right": name}

    bound, env = _bound_aws(app)
    functions = tuple(
        resource for resource in bound.resources if resource.resource.kind is ResourceKind.FUNCTION
    )
    left_fn, right_fn = functions
    cycled_bound = bound.model_copy(
        update={
            "edges": (
                Edge(
                    source_id=left_fn.resource.id,
                    target_id=right_fn.resource.id,
                    kind=EdgeKind.INVOKES,
                ),
                Edge(
                    source_id=right_fn.resource.id,
                    target_id=left_fn.resource.id,
                    kind=EdgeKind.INVOKES,
                ),
            )
        }
    )

    monkeypatch.setattr(program_module, "get_target", lambda _target: _RecordingTarget())

    with pytest.raises(Exception, match="dependency cycle"):
        deploy_api.synthesize_stack(cycled_bound, env, tmp_path)
