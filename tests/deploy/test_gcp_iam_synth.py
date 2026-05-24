"""Focused GCP IAM synth coverage for ADR 043 Phase 11."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pulumi = pytest.importorskip("pulumi")
pytest.importorskip("pulumi_gcp")
pytest.importorskip("pulumi_docker")

import skaal.deploy.gcp  # noqa: E402, F401
from skaal import App, BlobStore  # noqa: E402
from skaal.binding.model import BackendConfig, Environment, LockFile, Target  # noqa: E402
from skaal.deploy import build_artefacts, synthesize_stack  # noqa: E402


class _Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str, dict[str, Any]]:
        outputs = dict(args.inputs)
        outputs.setdefault("name", args.name)
        outputs.setdefault("project", "test-project")
        outputs.setdefault("repository_id", args.name)
        outputs.setdefault("secret_id", args.name)
        outputs.setdefault("uri", f"https://{args.name}-xyz-a.run.app")
        outputs.setdefault("email", f"{args.name}@test-project.iam.gserviceaccount.com")
        outputs.setdefault("location", "us-central1")
        return args.name + "-id", outputs

    def call(self, args: pulumi.runtime.MockCallArgs) -> dict[str, Any]:
        return {}


@pytest.fixture(autouse=True)
def _mocks() -> None:
    try:
        asyncio.get_event_loop()
    except DeprecationWarning:
        asyncio.set_event_loop(asyncio.new_event_loop())
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    pulumi.runtime.set_mocks(_Mocks(), preview=False)


def _env() -> Environment:
    return Environment(
        project="test",
        name="prod",
        target=Target.GCP,
        region="us-central1",
        backends={
            "gcp": BackendConfig(
                project="test-project",
                options={"iam": {"provision_service_account": True}},
            )
        },
    )


def test_cloud_run_uses_planned_bucket_iam_member(tmp_path: Path) -> None:
    app = App("svc")

    @app.storage(kind="blob")
    class Photos(BlobStore):
        pass

    @app.expose(reads=(Photos,))
    async def fetch() -> None:
        return None

    env = _env()
    bound = app.plan(env, lock=LockFile())
    from skaal.deploy import AppSpec

    build_dir = build_artefacts(bound, env, AppSpec.for_app(app), out_dir=tmp_path)
    results = synthesize_stack(bound, env, build_dir)
    fn_id = next(resource_id for resource_id in results if "fetch" in resource_id)
    extra_class_names = [resource.__class__.__name__ for resource in results[fn_id].extras]

    assert "Account" in extra_class_names
    assert "IAMMember" in extra_class_names
    assert "BucketIAMMember" in extra_class_names


def test_cloud_run_shared_identity_reuses_service_account_bundle(tmp_path: Path) -> None:
    app = App("svc")

    @app.storage(kind="blob")
    class Photos(BlobStore):
        pass

    @app.expose(identity="user_api", reads=(Photos,))
    async def fetch() -> None:
        return None

    @app.expose(identity="user_api", reads=(Photos,))
    async def list_photos() -> None:
        return None

    env = _env()
    bound = app.plan(env, lock=LockFile())
    from skaal.deploy import AppSpec

    build_dir = build_artefacts(bound, env, AppSpec.for_app(app), out_dir=tmp_path)
    results = synthesize_stack(bound, env, build_dir)
    compute_ids = [
        resource_id
        for resource_id in results
        if "fetch" in resource_id or "list_photos" in resource_id
    ]

    account_ids = {
        id(extra)
        for resource_id in compute_ids
        for extra in results[resource_id].extras
        if extra.__class__.__name__ == "Account"
    }
    project_binding_ids = {
        id(extra)
        for resource_id in compute_ids
        for extra in results[resource_id].extras
        if extra.__class__.__name__ == "IAMMember"
    }
    bucket_binding_ids = {
        id(extra)
        for resource_id in compute_ids
        for extra in results[resource_id].extras
        if extra.__class__.__name__ == "BucketIAMMember"
    }

    assert len(compute_ids) == 2
    assert len(account_ids) == 1
    assert len(project_binding_ids) == 2
    assert len(bucket_binding_ids) == 1
