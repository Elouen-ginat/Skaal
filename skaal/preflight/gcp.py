"""GCP deploy preflight checks and API enablement helpers."""

from __future__ import annotations

import base64
import json
import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, TypeAlias, cast

from skaal._optional import SkaalExtra, optional_import
from skaal.binding.registry import all_entries
from skaal.deploy.gcp._project import resolve_gcp_project
from skaal.errors import SkaalDeployError
from skaal.preflight.api_requirements import compute_requirements
from skaal.resources import BoundPlan, Environment, Target

if TYPE_CHECKING:
    from google.auth.credentials import Credentials
    from google.cloud import service_usage_v1

OutputHook: TypeAlias = "Callable[[str], None] | None"

__all__ = [
    "gcp_batch_enable_services",
    "gcp_disabled_services",
    "gcp_required_services",
    "preflight_gcp_target",
]

_BASE_GCP_REQUIRED_SERVICES: tuple[str, ...] = ("serviceusage.googleapis.com",)


def preflight_gcp_target(
    bound: BoundPlan, env: Environment, *, on_output: OutputHook = None
) -> None:
    """Fail fast when the active GCP project or ADC are missing.

    Progress messages (API enablement in flight) are sent through
    `on_output` when supplied; the caller owns rendering.
    """
    project = resolve_gcp_project(env)
    if not project:
        raise SkaalDeployError(
            "GCP deploy requires a project id. Set `project=` on the active "
            "`app.env(...)` declaration or export `GOOGLE_CLOUD_PROJECT` / `GCP_PROJECT`."
        )

    client = _gcp_service_usage_client()
    required = gcp_required_services(bound)
    missing_services = gcp_disabled_services(client, project, required)
    if missing_services:
        _emit(
            on_output,
            f"[dim]Enabling missing GCP APIs on {project}: {', '.join(missing_services)}...[/dim]",
        )
        enabled = gcp_batch_enable_services(client, project, missing_services)
        if not enabled:
            services = " ".join(missing_services)
            raise SkaalDeployError(
                f"GCP project {project!r} is missing required APIs for this deploy and "
                "the active credentials lack `serviceusage.services.enable`. Grant "
                "`roles/serviceusage.serviceUsageAdmin` on the deploy identity and "
                "retry, or enable the APIs manually with:\n\n"
                f"  gcloud services enable {services} --project={project}\n"
            )
        _emit(on_output, f"[green]✓[/green] enabled {len(missing_services)} GCP API(s).")

    _ensure_docker_artifact_registry_auth(env)


def _emit(hook: OutputHook, line: str) -> None:
    """Forward `line` to `hook` when one was supplied."""
    if hook is not None:
        hook(line)


def _ensure_docker_artifact_registry_auth(env: Environment) -> None:
    """Wire Docker's auth for Artifact Registry from ADC.

    Picks between two equivalent approaches based on the runtime config:

    - When Docker has a global `credsStore` set (Docker Desktop's default on
      every platform) and `docker-credential-gcloud` is on `PATH`, register
      `credHelpers[hostname] = "gcloud"`. This is required because Docker
      Desktop's `credsStore: "desktop"` preempts the per-host `auths` entries
      below — the push still hits the desktop credential helper first and the
      OAuth token Skaal writes is ignored.
    - Otherwise, embed an ADC-backed OAuth token directly in `auths[hostname]`
      so deploys work on pure-ADC CI runners that do not have the gcloud CLI
      installed (the original ADR 043 §6.4 intent).
    """
    hostname = f"{env.region}-docker.pkg.dev" if env.region else "us-docker.pkg.dev"
    config_path = _docker_config_path()
    config = _load_docker_config(config_path)

    raw_cred_helpers = config.get("credHelpers")
    cred_helpers = (
        cast(dict[str, str], raw_cred_helpers) if isinstance(raw_cred_helpers, dict) else {}
    )
    raw_auths = config.get("auths")
    auths = cast(dict[str, object], raw_auths) if isinstance(raw_auths, dict) else {}

    if _should_use_gcloud_cred_helper(config):
        cred_helpers[hostname] = "gcloud"
        auths.pop(hostname, None)
    else:
        cred_helpers.pop(hostname, None)
        token = _artifact_registry_access_token()
        auths[hostname] = {"auth": _docker_basic_auth("oauth2accesstoken", token)}

    if cred_helpers:
        config["credHelpers"] = cred_helpers
    else:
        config.pop("credHelpers", None)
    if auths:
        config["auths"] = auths
    else:
        config.pop("auths", None)

    _write_docker_config(config_path, config)


def _should_use_gcloud_cred_helper(config: dict[str, object]) -> bool:
    """Return True when Docker Desktop's `credsStore` requires the gcloud helper.

    Docker Desktop sets `credsStore` (typically `"desktop"`) globally and the
    desktop credential daemon intercepts pushes before Docker consults the
    per-host `auths` entries — Skaal's OAuth token would never be used. The
    workaround is to register `gcloud` as the per-host credential helper, which
    `gcloud auth configure-docker` does and which Docker Desktop honors. Only
    fall back to it when `docker-credential-gcloud` is actually on `PATH`.
    """
    if not isinstance(config.get("credsStore"), str):
        return False
    return shutil.which("docker-credential-gcloud") is not None


def _artifact_registry_access_token() -> str:
    """Return an OAuth access token for Artifact Registry from ADC."""
    google_auth = optional_import(
        "google.auth",
        extra=SkaalExtra.GCP_DEPLOY,
        feature="GCP deploy",
    )
    requests_transport = optional_import(
        "google.auth.transport.requests",
        extra=SkaalExtra.GCP_DEPLOY,
        feature="GCP deploy",
    )
    Request = requests_transport.Request

    try:
        credentials = cast(
            "Credentials",
            google_auth.default(  # pyright: ignore[reportUnknownMemberType]
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )[0],
        )
        credentials.refresh(Request())  # pyright: ignore[reportUnknownMemberType]
    except Exception as exc:  # pragma: no cover - machine auth state
        raise SkaalDeployError(
            "GCP deploy requires Application Default Credentials. Run "
            "`gcloud auth application-default login` or set `GOOGLE_APPLICATION_CREDENTIALS`."
        ) from exc

    token = credentials.token
    if token is None or not token:
        raise SkaalDeployError(
            "GCP deploy could not acquire an Artifact Registry access token from "
            "Application Default Credentials."
        )
    return token


def _docker_config_path() -> Path:
    """Return Docker's config path, honoring `DOCKER_CONFIG`."""
    docker_dir = Path(os.environ.get("DOCKER_CONFIG", Path.home() / ".docker"))
    return docker_dir / "config.json"


def _load_docker_config(path: Path) -> dict[str, object]:
    """Load Docker's config file, defaulting to an empty object."""
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SkaalDeployError(f"Could not parse Docker config at {path}: {exc.msg}.") from exc
    if not isinstance(raw, dict):
        raise SkaalDeployError(f"Docker config at {path} must be a JSON object.")
    return cast(dict[str, object], raw)


def _write_docker_config(path: Path, config: dict[str, object]) -> None:
    """Persist Docker config, creating the parent directory when needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _docker_basic_auth(username: str, password: str) -> str:
    """Return a Docker `auth` field value for one username/password pair."""
    return base64.b64encode(f"{username}:{password}".encode()).decode("ascii")


def _gcp_service_usage_client() -> service_usage_v1.ServiceUsageClient:
    """Return a configured Service Usage client."""
    service_usage_v1 = optional_import(
        "google.cloud.service_usage_v1",
        extra=SkaalExtra.GCP_DEPLOY,
        feature="GCP deploy preflight",
    )

    try:
        return service_usage_v1.ServiceUsageClient()
    except Exception as exc:  # pragma: no cover - machine auth state
        raise SkaalDeployError(
            "GCP deploy requires Application Default Credentials. Run "
            "`gcloud auth application-default login` or set `GOOGLE_APPLICATION_CREDENTIALS`."
        ) from exc


def gcp_required_services(bound: BoundPlan) -> tuple[str, ...]:
    """Return the set of GCP APIs required by the current bound plan."""
    services: dict[str, None] = dict.fromkeys(_BASE_GCP_REQUIRED_SERVICES)

    for service in compute_requirements(bound).services_for(Target.GCP):
        services[service] = None

    return tuple(services)


def _validated_gcp_service_name(service: str) -> str:
    """Return `service` when it is one of Skaal's known deploy-time APIs."""
    if service in _known_gcp_deploy_services():
        return service

    msg = (
        f"Unsupported GCP API identifier {service!r} encountered during deploy preflight. "
        "This is an internal Skaal bug."
    )
    raise SkaalDeployError(msg)


def _known_gcp_deploy_services() -> frozenset[str]:
    services = set(_BASE_GCP_REQUIRED_SERVICES)
    for entry in all_entries():
        for requirement in entry.api_requirements:
            if requirement.target is Target.GCP:
                services.add(requirement.service)
    return frozenset(services)


def gcp_disabled_services(
    client: service_usage_v1.ServiceUsageClient,
    project: str,
    services: Sequence[str],
) -> tuple[str, ...]:
    """Return the subset of `services` that are not yet enabled on `project`."""
    gax_exceptions = optional_import(
        "google.api_core.exceptions",
        extra=SkaalExtra.GCP_DEPLOY,
        feature="GCP deploy preflight",
    )
    types_module = optional_import(
        "google.cloud.service_usage_v1.types",
        extra=SkaalExtra.GCP_DEPLOY,
        feature="GCP deploy preflight",
    )
    State = types_module.State

    disabled: list[str] = []
    for service in services:
        safe = _validated_gcp_service_name(service)
        name = f"projects/{project}/services/{safe}"
        try:
            svc = client.get_service(request={"name": name})  # pyright: ignore[reportUnknownMemberType]
        except gax_exceptions.PermissionDenied as exc:
            raise SkaalDeployError(
                f"Cannot read the state of GCP API {safe!r} on project {project!r}: "
                "the deploy identity lacks `serviceusage.services.get`. Grant "
                "`roles/serviceusage.serviceUsageViewer` (or admin) and retry."
            ) from exc
        except gax_exceptions.NotFound as exc:
            if safe == "serviceusage.googleapis.com":
                raise SkaalDeployError(
                    f"GCP project {project!r} must have `serviceusage.googleapis.com` enabled "
                    "before Skaal can verify the required deploy APIs."
                ) from exc
            disabled.append(safe)
            continue
        except gax_exceptions.GoogleAPICallError as exc:
            raise SkaalDeployError(
                f"Could not verify whether GCP API {safe!r} is enabled for project {project!r}: "
                f"{exc}"
            ) from exc

        if svc.state != State.ENABLED:
            disabled.append(safe)
    return tuple(disabled)


def gcp_batch_enable_services(
    client: service_usage_v1.ServiceUsageClient,
    project: str,
    services: Sequence[str],
    *,
    timeout_s: float = 180.0,
) -> bool:
    """Enable `services` on `project` via Service Usage `batchEnable`."""
    if not services:
        return True
    safe_services = [_validated_gcp_service_name(s) for s in services]

    gax_exceptions = optional_import(
        "google.api_core.exceptions",
        extra=SkaalExtra.GCP_DEPLOY,
        feature="GCP deploy preflight",
    )

    try:
        operation = client.batch_enable_services(  # pyright: ignore[reportUnknownMemberType]
            request={
                "parent": f"projects/{project}",
                "service_ids": safe_services,
            }
        )
        operation.result(timeout=timeout_s)  # pyright: ignore[reportUnknownMemberType]
    except gax_exceptions.PermissionDenied:
        return False
    except gax_exceptions.DeadlineExceeded as exc:
        raise SkaalDeployError(
            f"Timed out after {timeout_s:.0f}s waiting for GCP APIs to enable on project "
            f"{project!r}. Re-run the deploy, or enable them manually with "
            f"`gcloud services enable {' '.join(safe_services)} --project={project}`."
        ) from exc
    except gax_exceptions.GoogleAPICallError as exc:
        raise SkaalDeployError(f"Could not enable GCP APIs on project {project!r}: {exc}") from exc
    return True
