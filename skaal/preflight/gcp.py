"""GCP deploy preflight checks and API enablement helpers."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Sequence
from typing import TYPE_CHECKING

from rich.console import Console

from skaal.binding.model import Environment, Plan
from skaal.deploy.gcp._project import resolve_gcp_project
from skaal.errors import MissingExtraError, SkaalDeployError
from skaal.inference.model import ResourceKind

if TYPE_CHECKING:
    from google.cloud import service_usage_v1

__all__ = [
    "gcp_batch_enable_services",
    "gcp_disabled_services",
    "gcp_required_services",
    "preflight_gcp_target",
]

_BASE_GCP_REQUIRED_SERVICES: tuple[str, ...] = (
    "serviceusage.googleapis.com",
    "compute.googleapis.com",
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
)
_OPTIONAL_GCP_REQUIRED_SERVICES: frozenset[str] = frozenset(
    {
        "bigquery.googleapis.com",
        "cloudscheduler.googleapis.com",
        "cloudtasks.googleapis.com",
        "firestore.googleapis.com",
        "pubsub.googleapis.com",
        "secretmanager.googleapis.com",
        "sqladmin.googleapis.com",
        "storage.googleapis.com",
    }
)
_KNOWN_GCP_DEPLOY_SERVICES: frozenset[str] = frozenset(
    (*_BASE_GCP_REQUIRED_SERVICES, *_OPTIONAL_GCP_REQUIRED_SERVICES)
)


def preflight_gcp_target(bound: Plan, env: Environment) -> None:
    """Fail fast when the active GCP project or ADC are missing."""
    project = resolve_gcp_project(env)
    if not project:
        raise SkaalDeployError(
            "GCP deploy requires a project id. Set `[env.<name>.backends.gcp].project` "
            "in `skaal.toml` or export `GOOGLE_CLOUD_PROJECT` / `GCP_PROJECT`."
        )

    client = _gcp_service_usage_client()
    required = gcp_required_services(bound)
    missing_services = gcp_disabled_services(client, project, required)
    if missing_services:
        console = Console()
        console.print(
            f"[dim]Enabling missing GCP APIs on {project}: {', '.join(missing_services)}…[/dim]"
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
        console.print(f"[green]✓[/green] enabled {len(missing_services)} GCP API(s).")

    _ensure_docker_artifact_registry_auth(env)


def _ensure_docker_artifact_registry_auth(env: Environment) -> None:
    """Configure Docker as a credential helper for Artifact Registry."""
    hostname = f"{env.region}-docker.pkg.dev" if env.region else "us-docker.pkg.dev"
    gcloud = shutil.which("gcloud")
    if gcloud is None:
        raise SkaalDeployError(
            "GCP deploy needs to push container images to Artifact Registry "
            "at "
            f"{hostname}, but the `gcloud` CLI is not on PATH. Install the "
            "Google Cloud SDK (https://cloud.google.com/sdk/docs/install) "
            "and re-run."
        )
    try:
        subprocess.run(
            [gcloud, "auth", "configure-docker", hostname, "--quiet"],
            check=True,
            capture_output=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        stderr = getattr(exc, "stderr", b"")
        detail = stderr.decode("utf-8", errors="replace") if stderr else str(exc)
        raise SkaalDeployError(
            f"Could not configure Docker auth for {hostname}: {detail.strip()}"
        ) from exc


def _gcp_service_usage_client() -> service_usage_v1.ServiceUsageClient:
    """Return a configured Service Usage client."""
    try:
        from google.cloud import service_usage_v1
    except ImportError as exc:
        raise MissingExtraError(
            "`skaal deploy` for GCP requires the Google Cloud SDKs. Install them with "
            "`pip install 'skaal[deploy,gcp]'`."
        ) from exc

    try:
        return service_usage_v1.ServiceUsageClient()
    except Exception as exc:  # pragma: no cover - machine auth state
        raise SkaalDeployError(
            "GCP deploy requires Application Default Credentials. Run "
            "`gcloud auth application-default login` or set `GOOGLE_APPLICATION_CREDENTIALS`."
        ) from exc


def gcp_required_services(bound: Plan) -> tuple[str, ...]:
    """Return the set of GCP APIs required by the current bound plan."""
    services: dict[str, None] = dict.fromkeys(_BASE_GCP_REQUIRED_SERVICES)

    for resource in bound.resources:
        if resource.external:
            continue

        kind = resource.inferred.kind
        if kind is ResourceKind.STORE:
            services["firestore.googleapis.com"] = None
        elif kind is ResourceKind.BLOB:
            services["storage.googleapis.com"] = None
        elif kind is ResourceKind.CHANNEL:
            services["pubsub.googleapis.com"] = None
        elif kind is ResourceKind.SECRET:
            services["secretmanager.googleapis.com"] = None
        elif kind is ResourceKind.SCHEDULE:
            services["cloudscheduler.googleapis.com"] = None
        elif kind is ResourceKind.JOB:
            services["cloudtasks.googleapis.com"] = None
        elif kind is ResourceKind.RELATIONAL:
            if resource.backend == "bigquery":
                services["bigquery.googleapis.com"] = None
            elif resource.backend == "postgres":
                services["sqladmin.googleapis.com"] = None
                services["secretmanager.googleapis.com"] = None

    return tuple(services)


def _validated_gcp_service_name(service: str) -> str:
    """Return `service` when it is one of Skaal's known deploy-time APIs."""
    if service in _KNOWN_GCP_DEPLOY_SERVICES:
        return service

    msg = (
        f"Unsupported GCP API identifier {service!r} encountered during deploy preflight. "
        "This is an internal Skaal bug."
    )
    raise SkaalDeployError(msg)


def gcp_disabled_services(
    client: service_usage_v1.ServiceUsageClient,
    project: str,
    services: Sequence[str],
) -> tuple[str, ...]:
    """Return the subset of `services` that are not yet enabled on `project`."""
    from google.api_core import exceptions as gax_exceptions
    from google.cloud.service_usage_v1.types import State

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

    from google.api_core import exceptions as gax_exceptions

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
