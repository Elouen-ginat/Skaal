"""Tests for `skaal.preflight.gcp`.

These cover the GCP-target preflight (API enablement + ADC-backed Docker
auth for Artifact Registry). Moved out of `tests/cli/test_deploy_cmd.py`
when ADR 043 Phase 12 extracted preflight from the CLI.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from google.api_core import exceptions as gax_exceptions
from google.cloud.service_usage_v1.types import State

import skaal.preflight.gcp as gcp_preflight
from skaal import App, Store
from skaal.errors import SkaalDeployError
from skaal.preflight.gcp import (
    gcp_batch_enable_services,
    gcp_disabled_services,
    gcp_required_services,
    preflight_gcp_target,
)
from skaal.resources import Environment, LockFile, Target

# ── Fixtures ───────────────────────────────────────────────────────────────


def _gcp_preflight_app() -> tuple[Any, Any]:
    """Shared fixture: an App with one Store + one function, bound on GCP."""
    app = App("deploy-fixture")

    @app.storage
    class Sessions(Store[int]):
        pass

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    env = Environment(
        project="acme-prod",
        name="prod",
        target=Target.GCP,
        region="us-central1",
    )
    bound = app.plan(env, lock=LockFile())
    return bound, env


# ── `preflight_gcp_target` ─────────────────────────────────────────────────


def test_environment_requires_project_for_gcp_target() -> None:
    """`Environment.project` is required for cloud targets (ADR 043 §3)."""
    import pydantic

    with pytest.raises(pydantic.ValidationError, match="project"):
        Environment(name="prod", target=Target.GCP, region="us-central1", project="")


def test_preflight_gcp_auto_enables_missing_services(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the active credentials carry `services.enable`, the preflight
    quietly enables what's missing and proceeds — no error raised."""
    bound, env = _gcp_preflight_app()

    monkeypatch.setattr("skaal.preflight.gcp._gcp_service_usage_client", lambda: object())
    monkeypatch.setattr(
        "skaal.preflight.gcp.gcp_disabled_services",
        lambda client, project, services: ("firestore.googleapis.com",),
    )
    monkeypatch.setattr(
        "skaal.preflight.gcp._ensure_docker_artifact_registry_auth", lambda env: None
    )

    enable_calls: list[tuple[str, tuple[str, ...]]] = []

    def fake_enable(client: Any, project: str, services: Any, **_kwargs: Any) -> bool:
        enable_calls.append((project, tuple(services)))
        return True

    monkeypatch.setattr("skaal.preflight.gcp.gcp_batch_enable_services", fake_enable)

    preflight_gcp_target(bound, env)

    assert enable_calls == [("acme-prod", ("firestore.googleapis.com",))]


def test_preflight_gcp_routes_status_through_on_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mid-enablement status updates flow through the caller-supplied hook."""
    bound, env = _gcp_preflight_app()

    monkeypatch.setattr("skaal.preflight.gcp._gcp_service_usage_client", lambda: object())
    monkeypatch.setattr(
        "skaal.preflight.gcp.gcp_disabled_services",
        lambda client, project, services: ("firestore.googleapis.com",),
    )
    monkeypatch.setattr(
        "skaal.preflight.gcp._ensure_docker_artifact_registry_auth", lambda env: None
    )
    monkeypatch.setattr("skaal.preflight.gcp.gcp_batch_enable_services", lambda *a, **k: True)

    emitted: list[str] = []
    preflight_gcp_target(bound, env, on_output=emitted.append)

    assert any("Enabling missing GCP APIs" in line for line in emitted)
    assert any("enabled 1 GCP API" in line for line in emitted)


def test_preflight_gcp_silent_when_no_on_output_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a hook nothing is printed — `capsys` stays empty."""
    bound, env = _gcp_preflight_app()

    monkeypatch.setattr("skaal.preflight.gcp._gcp_service_usage_client", lambda: object())
    monkeypatch.setattr(
        "skaal.preflight.gcp.gcp_disabled_services",
        lambda client, project, services: ("firestore.googleapis.com",),
    )
    monkeypatch.setattr(
        "skaal.preflight.gcp._ensure_docker_artifact_registry_auth", lambda env: None
    )
    monkeypatch.setattr("skaal.preflight.gcp.gcp_batch_enable_services", lambda *a, **k: True)

    preflight_gcp_target(bound, env)


def test_preflight_gcp_falls_back_to_helpful_error_when_no_permission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When `serviceusage.services.enable` is denied, surface the
    `gcloud services enable …` recipe so the operator can self-serve."""
    bound, env = _gcp_preflight_app()

    monkeypatch.setattr("skaal.preflight.gcp._gcp_service_usage_client", lambda: object())
    monkeypatch.setattr(
        "skaal.preflight.gcp.gcp_disabled_services",
        lambda client, project, services: ("firestore.googleapis.com",),
    )
    monkeypatch.setattr(
        "skaal.preflight.gcp.gcp_batch_enable_services",
        lambda *args, **kwargs: False,
    )

    with pytest.raises(SkaalDeployError, match=r"serviceUsageAdmin") as excinfo:
        preflight_gcp_target(bound, env)
    assert "firestore.googleapis.com" in str(excinfo.value)


# ── `gcp_required_services` ────────────────────────────────────────────────


def test_gcp_required_services_include_cloud_run_and_firestore() -> None:
    app = App("deploy-fixture")

    @app.storage
    class Sessions(Store[int]):
        pass

    @app.expose()
    async def greet(name: str) -> dict[str, str]:
        return {"hello": name}

    env = Environment(
        project="acme-prod",
        name="prod",
        target=Target.GCP,
        region="us-central1",
    )
    bound = app.plan(env, lock=LockFile())

    services = set(gcp_required_services(bound))
    expected_services = {
        "serviceusage.googleapis.com",
        "compute.googleapis.com",
        "run.googleapis.com",
        "artifactregistry.googleapis.com",
        "iam.googleapis.com",
        "firestore.googleapis.com",
    }
    assert services == expected_services


# ── `gcp_disabled_services` + `gcp_batch_enable_services` ──────────────────
#
# These exercise the helpers directly against a stub ServiceUsageClient. The
# stub mirrors the real client's keyword-only call signature
# (`get_service(name=…)`, `batch_enable_services(parent=…, service_ids=…)`)
# so the assertions also verify Skaal is calling the SDK correctly.


class _StubService:
    """Stand-in for `google.cloud.service_usage_v1.types.Service`."""

    def __init__(self, state: State) -> None:
        self.state = state


class _StubOperation:
    """Stand-in for the long-running operation returned by `batch_enable_services`."""

    def __init__(self, *, raises: BaseException | None = None) -> None:
        self._raises = raises
        self.result_calls: list[float | None] = []

    def result(self, timeout: float | None = None) -> None:
        self.result_calls.append(timeout)
        if self._raises is not None:
            raise self._raises


class _StubServiceUsageClient:
    """Minimal `ServiceUsageClient` replacement for unit-test use."""

    def __init__(
        self,
        *,
        states: dict[str, State] | None = None,
        get_raises: dict[str, BaseException] | None = None,
        batch_operation: _StubOperation | None = None,
        batch_raises: BaseException | None = None,
    ) -> None:
        self._states = states or {}
        self._get_raises = get_raises or {}
        self._batch_operation = batch_operation
        self._batch_raises = batch_raises
        self.get_service_calls: list[str] = []
        self.batch_enable_calls: list[tuple[str, tuple[str, ...]]] = []

    def get_service(self, *, request: dict[str, Any]) -> _StubService:
        name = request["name"]
        self.get_service_calls.append(name)
        service = name.rsplit("/", 1)[-1]
        if service in self._get_raises:
            raise self._get_raises[service]
        return _StubService(state=self._states.get(service, State.ENABLED))

    def batch_enable_services(self, *, request: dict[str, Any]) -> _StubOperation:
        parent: str = request["parent"]
        service_ids: list[str] = request["service_ids"]
        self.batch_enable_calls.append((parent, tuple(service_ids)))
        if self._batch_raises is not None:
            raise self._batch_raises
        return self._batch_operation or _StubOperation()


def test_gcp_disabled_services_returns_only_the_disabled_ones() -> None:
    client = _StubServiceUsageClient(
        states={
            "run.googleapis.com": State.ENABLED,
            "firestore.googleapis.com": State.DISABLED,
        }
    )

    disabled = gcp_disabled_services(
        client,
        "acme-prod",
        ("run.googleapis.com", "firestore.googleapis.com"),
    )

    assert disabled == ("firestore.googleapis.com",)
    assert client.get_service_calls == [
        "projects/acme-prod/services/run.googleapis.com",
        "projects/acme-prod/services/firestore.googleapis.com",
    ]


def test_gcp_disabled_services_treats_not_found_as_disabled() -> None:
    """`get_service` can 404 for APIs that were never enabled in the project."""
    client = _StubServiceUsageClient(
        get_raises={"firestore.googleapis.com": gax_exceptions.NotFound("missing")},
    )

    disabled = gcp_disabled_services(client, "acme-prod", ("firestore.googleapis.com",))

    assert disabled == ("firestore.googleapis.com",)


def test_gcp_disabled_services_surfaces_serviceusage_bootstrap_failure() -> None:
    """If `serviceusage` itself is missing, surface the bootstrap message."""
    client = _StubServiceUsageClient(
        get_raises={
            "serviceusage.googleapis.com": gax_exceptions.NotFound("missing"),
        },
    )

    with pytest.raises(SkaalDeployError, match=r"serviceusage\.googleapis\.com"):
        gcp_disabled_services(client, "acme-prod", ("serviceusage.googleapis.com",))


def test_gcp_disabled_services_surfaces_permission_denied() -> None:
    client = _StubServiceUsageClient(
        get_raises={"run.googleapis.com": gax_exceptions.PermissionDenied("denied")},
    )

    with pytest.raises(SkaalDeployError, match=r"serviceusage\.services\.get"):
        gcp_disabled_services(client, "acme-prod", ("run.googleapis.com",))


def test_gcp_disabled_services_rejects_unknown_service_before_network() -> None:
    """Validation runs before any RPC, so an unknown identifier can't leak out."""
    client = _StubServiceUsageClient()

    with pytest.raises(SkaalDeployError, match="Unsupported GCP API identifier"):
        gcp_disabled_services(client, "acme-prod", ("run.googleapis.com/../../evil",))

    assert client.get_service_calls == []


def test_gcp_batch_enable_services_succeeds() -> None:
    operation = _StubOperation()
    client = _StubServiceUsageClient(batch_operation=operation)

    assert (
        gcp_batch_enable_services(client, "acme-prod", ("run.googleapis.com",), timeout_s=10.0)
        is True
    )
    assert client.batch_enable_calls == [("projects/acme-prod", ("run.googleapis.com",))]
    assert operation.result_calls == [10.0]


def test_gcp_batch_enable_services_returns_false_on_permission_denied() -> None:
    client = _StubServiceUsageClient(batch_raises=gax_exceptions.PermissionDenied("denied"))

    assert gcp_batch_enable_services(client, "acme-prod", ("run.googleapis.com",)) is False


def test_gcp_batch_enable_services_raises_on_deadline_exceeded() -> None:
    """Timeouts surface a `SkaalDeployError` with the manual-enable recipe."""
    client = _StubServiceUsageClient(
        batch_operation=_StubOperation(raises=gax_exceptions.DeadlineExceeded("slow"))
    )

    with pytest.raises(SkaalDeployError, match="gcloud services enable"):
        gcp_batch_enable_services(client, "acme-prod", ("run.googleapis.com",), timeout_s=1.0)


def test_gcp_batch_enable_services_raises_on_other_api_errors() -> None:
    client = _StubServiceUsageClient(
        batch_operation=_StubOperation(raises=gax_exceptions.InternalServerError("boom"))
    )

    with pytest.raises(SkaalDeployError, match="Could not enable GCP APIs"):
        gcp_batch_enable_services(client, "acme-prod", ("run.googleapis.com",))


def test_gcp_batch_enable_services_validates_service_names() -> None:
    """Validation runs before any RPC, so an unknown identifier can't leak out."""
    client = _StubServiceUsageClient()

    with pytest.raises(SkaalDeployError, match="Unsupported GCP API identifier"):
        gcp_batch_enable_services(client, "acme-prod", ("../../evil",))

    assert client.batch_enable_calls == []


def test_gcp_batch_enable_services_is_noop_on_empty_input() -> None:
    """Skipping the RPC when there's nothing to enable keeps deploys idempotent."""
    client = _StubServiceUsageClient()

    assert gcp_batch_enable_services(client, "acme-prod", ()) is True
    assert client.batch_enable_calls == []


# ── `_ensure_docker_artifact_registry_auth` ────────────────────────────────


def test_ensure_docker_artifact_registry_auth_writes_adc_token_and_drops_gcloud_helper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docker_dir = tmp_path / "docker"
    docker_dir.mkdir()
    config_path = docker_dir / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "auths": {"keep.pkg.dev": {"auth": "keep"}},
                "credHelpers": {
                    "keep.pkg.dev": "gcloud",
                    "us-central1-docker.pkg.dev": "gcloud",
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("DOCKER_CONFIG", str(docker_dir))
    monkeypatch.setattr(
        "skaal.preflight.gcp._artifact_registry_access_token",
        lambda: "token-123",
    )

    env = Environment(
        project="acme-prod",
        name="prod",
        target=Target.GCP,
        region="us-central1",
    )

    gcp_preflight._ensure_docker_artifact_registry_auth(env)

    updated = json.loads(config_path.read_text(encoding="utf-8"))
    assert updated["auths"]["keep.pkg.dev"] == {"auth": "keep"}
    assert updated["auths"]["us-central1-docker.pkg.dev"] == {
        "auth": base64.b64encode(b"oauth2accesstoken:token-123").decode("ascii")
    }
    assert updated["credHelpers"] == {"keep.pkg.dev": "gcloud"}


def test_ensure_docker_artifact_registry_auth_rejects_invalid_docker_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docker_dir = tmp_path / "docker"
    docker_dir.mkdir()
    config_path = docker_dir / "config.json"
    config_path.write_text("{not-json", encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(docker_dir))
    monkeypatch.setattr(
        "skaal.preflight.gcp._artifact_registry_access_token",
        lambda: "token-123",
    )

    env = Environment(
        project="acme-prod",
        name="prod",
        target=Target.GCP,
        region="us-central1",
    )

    with pytest.raises(SkaalDeployError, match="Could not parse Docker config"):
        gcp_preflight._ensure_docker_artifact_registry_auth(env)
