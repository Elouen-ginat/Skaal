"""Tests for backend-owned deploy API requirements."""

from __future__ import annotations

from skaal import App, BlobStore, Store
from skaal.binding.model import BackendConfig, Environment, LockFile, Target
from skaal.preflight.api_requirements import compute_requirements


def _gcp_env() -> Environment:
    return Environment(
        project="test",
        name="prod",
        target=Target.GCP,
        region="us-central1",
        backends={"gcp": BackendConfig(project="acme-prod")},
    )


def test_compute_requirements_is_deterministic_and_target_scoped() -> None:
    app = App("deploy-fixture")

    @app.storage
    class Sessions(Store[int]):
        pass

    @app.storage(kind="blob")
    class Photos(BlobStore):
        pass

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    env = _gcp_env()
    bound = app.plan(env, lock=LockFile())

    requirements = compute_requirements(bound)

    assert requirements.services_for(Target.GCP) == (
        "artifactregistry.googleapis.com",
        "compute.googleapis.com",
        "firestore.googleapis.com",
        "iam.googleapis.com",
        "run.googleapis.com",
        "storage.googleapis.com",
    )


def test_compute_requirements_skips_external_resources() -> None:
    from skaal import connect
    from skaal.backends.tokens import Gcs

    app = App("deploy-fixture")

    @connect(name="archive")
    class Archive(BlobStore[Gcs]):
        pass

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    env = _gcp_env()
    bound = app.plan(env, lock=LockFile())

    requirements = compute_requirements(bound)

    assert requirements.services_for(Target.GCP) == (
        "artifactregistry.googleapis.com",
        "compute.googleapis.com",
        "iam.googleapis.com",
        "run.googleapis.com",
    )
