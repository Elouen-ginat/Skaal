"""Cloud Run-shaped synth class hierarchy (ADR 042).

The four GCP backends that ship a Cloud Run service — ``cloud-run``
(FUNCTION), ``cloud-run`` (ASGI_SERVICE), ``cloud-scheduler-run`` (SCHEDULE),
``cloud-tasks-run`` (JOB) — share the same Artifact Registry + image +
service-account + Cloud Run scaffold. That common scaffold lives on the
``CloudRunSynth`` base class; each concrete subclass overrides
``_event_source(...)`` (and timeout / memory defaults if it needs to) to
attach the trigger.

Mirrors `skaal.deploy.aws._lambda.LambdaSynth` exactly — the
``_pre_scaffold(ctx)`` hook covers cases like Cloud Tasks where a queue
URL must be in the service's env vars before the service is constructed.
"""

from __future__ import annotations

import hashlib
import os
from abc import ABC
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pulumi
import pulumi_docker as docker
import pulumi_gcp as gcp

from skaal.binding.model import Plan
from skaal.deploy._protocol import SynthContext, SynthModule, SynthResult
from skaal.deploy.build import _artifact_slug_for
from skaal.deploy.gcp._config import GcpConfig
from skaal.iam import plan_identities, service_account_for
from skaal.iam.gcp import PlannedServiceAccount
from skaal.inference.model import ResourceKind

_STORAGE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.STORE,
        ResourceKind.RELATIONAL,
        ResourceKind.BLOB,
        ResourceKind.CHANNEL,
        ResourceKind.SECRET,
    }
)


@dataclass(frozen=True)
class CloudRunScaffold:
    """The Pulumi resources every Cloud Run-shaped synth produces."""

    service: gcp.cloudrunv2.Service
    service_account: gcp.serviceaccount.Account | None
    service_account_email: pulumi.Input[str] | None
    image: docker.Image
    repository: gcp.artifactregistry.Repository
    iam_bindings: tuple[Any, ...] = ()
    shared_artifact: bool = False

    def as_extras(self) -> tuple[Any, ...]:
        """Return the non-primary scaffolding resources as a tuple."""
        extras: list[Any] = []
        if self.service_account is not None:
            extras.append(self.service_account)
        if not self.shared_artifact:
            extras.extend((self.image, self.repository))
        extras.extend(self.iam_bindings)
        return tuple(extras)


@dataclass(frozen=True)
class SharedCloudRunArtifact:
    """A reusable Artifact Registry repository + image pair for grouped functions."""

    image: docker.Image
    repository: gcp.artifactregistry.Repository


@dataclass(frozen=True)
class PreScaffold:
    """Resources and env vars produced *before* the Cloud Run scaffold.

    Mirrors `skaal.deploy.aws._lambda.PreScaffold` — used by synths that
    need a resource (Cloud Tasks queue, Pub/Sub subscription, …)
    available at service-construction time.
    """

    resources: tuple[Any, ...] = ()
    env_vars: Mapping[str, Any] = field(default_factory=lambda: cast(Mapping[str, Any], {}))
    payload: Any = None


class CloudRunSynth(SynthModule[GcpConfig], ABC):
    """Abstract base for every Cloud Run-shaped GCP synth.

    Subclasses override ``_event_source(ctx, scaffold, pre)`` to attach a
    trigger (Cloud Scheduler, Cloud Tasks). ``_timeout_s(ctx)``,
    ``_memory(ctx)``, and ``_max_instances(ctx)`` are overrideable so the
    ASGI / JOB variants can pick their own defaults from ``GcpConfig``.
    """

    # No `SPEC` here — `CloudRunSynth` is abstract.

    def synthesize(self, ctx: SynthContext[GcpConfig]) -> SynthResult:
        pre = self._pre_scaffold(ctx)
        scaffold = self._build_scaffold(ctx, extra_env=pre.env_vars)
        event_resources = self._event_source(ctx, scaffold, pre)
        outputs = (
            {"public_url": scaffold.service.uri}
            if ctx.resource.inferred.kind is ResourceKind.ASGI_SERVICE
            else {}
        )
        return SynthResult(
            resource_id=ctx.resource_id,
            primary=scaffold.service,
            extras=(*pre.resources, *scaffold.as_extras(), *event_resources),
            env_vars=self._env_vars(ctx, scaffold, pre),
            outputs=outputs,
        )

    def _build_scaffold(
        self,
        ctx: SynthContext[GcpConfig],
        *,
        extra_env: Mapping[str, Any] | None = None,
    ) -> CloudRunScaffold:
        cfg = ctx.config
        artifact_slug = _artifact_slug_for(ctx.resource)
        shared_artifact = self._shared_artifact(ctx, artifact_slug)
        if shared_artifact is None:
            repository = self._build_repository(ctx, cfg, artifact_slug=artifact_slug)
            image = self._build_image(ctx, cfg, repository, artifact_slug=artifact_slug)
            shared = False
        else:
            repository = shared_artifact.repository
            image = shared_artifact.image
            shared = True
        planned_service_account = self._build_service_account(ctx, cfg)
        service = self._build_service(
            ctx,
            cfg,
            image=image,
            service_account_email=planned_service_account.email,
            extra_env=extra_env,
        )
        invoker_bindings = self._build_invoker_bindings(ctx, cfg, service)
        return CloudRunScaffold(
            service=service,
            service_account=planned_service_account.service_account,
            service_account_email=planned_service_account.email,
            image=image,
            repository=repository,
            iam_bindings=(*planned_service_account.bindings, *invoker_bindings),
            shared_artifact=shared,
        )

    def _build_invoker_bindings(
        self,
        ctx: SynthContext[GcpConfig],
        cfg: GcpConfig,
        service: gcp.cloudrunv2.Service,
    ) -> tuple[Any, ...]:
        """Grant the Cloud Run service's public-invocation policy.

        When Skaal is not managing a dedicated runtime service account, it
        also avoids per-service invoker identities and falls back to public
        endpoints so deploys can succeed under lower-privilege project roles.
        """
        if ctx.resource.inferred.kind is not ResourceKind.ASGI_SERVICE:
            identities = {identity.id: identity for identity in plan_identities(ctx.bound)}
            identity_id = ctx.resource.inferred.overrides.identity or ctx.resource_id
            override = ctx.env.identities.get(identity_id)
            if identity_id in identities and (
                ctx.config.iam.provision_service_account
                or (override is not None and override.existing_sa is not None)
            ):
                return ()
        if (
            cfg.iam.provision_service_account
            and ctx.resource.inferred.kind is not ResourceKind.ASGI_SERVICE
        ):
            return ()
        binding = gcp.cloudrunv2.ServiceIamMember(
            f"{ctx.pulumi_name}-public",
            location=service.location,
            name=service.name,
            role="roles/run.invoker",
            member="allUsers",
        )
        return (binding,)

    # -- Overridable knobs ----------------------------------------------------

    def _timeout_s(self, ctx: SynthContext[GcpConfig]) -> int:
        overrides = ctx.resource.inferred.overrides
        if overrides.timeout_s:
            return int(overrides.timeout_s)
        return ctx.config.cloud_run_defaults.timeout_s

    def _memory(self, ctx: SynthContext[GcpConfig]) -> str:
        # `memory_mb` overrides are honoured by converting to Mi.
        overrides = ctx.resource.inferred.overrides
        if overrides.memory_mb:
            return f"{overrides.memory_mb}Mi"
        return ctx.config.cloud_run_defaults.memory

    def _cpu(self, ctx: SynthContext[GcpConfig]) -> str:
        return ctx.config.cloud_run_defaults.cpu

    def _max_instances(self, ctx: SynthContext[GcpConfig]) -> int:
        return ctx.config.cloud_run_defaults.max_instances

    def _min_instances(self, ctx: SynthContext[GcpConfig]) -> int:
        return ctx.config.cloud_run_defaults.min_instances

    def _ingress(self, ctx: SynthContext[GcpConfig]) -> str:
        return ctx.config.cloud_run_defaults.ingress

    def _port(self, ctx: SynthContext[GcpConfig]) -> int:
        return ctx.config.cloud_run_defaults.port

    def _pre_scaffold(self, ctx: SynthContext[GcpConfig]) -> PreScaffold:
        """Default: no pre-scaffold resources or env vars."""
        return PreScaffold()

    def _event_source(
        self,
        ctx: SynthContext[GcpConfig],
        scaffold: CloudRunScaffold,
        pre: PreScaffold,
    ) -> tuple[Any, ...]:
        """Default: no event source attached."""
        return ()

    def _env_vars(
        self,
        ctx: SynthContext[GcpConfig],
        scaffold: CloudRunScaffold,
        pre: PreScaffold,
    ) -> Mapping[str, Any]:
        """Default: re-export the pre-scaffold env vars to downstream peers."""
        return dict(pre.env_vars)

    # -- Internal Pulumi resource builders ------------------------------------

    def _build_repository(
        self,
        ctx: SynthContext[GcpConfig],
        cfg: GcpConfig,
        *,
        artifact_slug: str,
    ) -> gcp.artifactregistry.Repository:
        artifact_name = _artifact_pulumi_name(ctx, artifact_slug)
        return gcp.artifactregistry.Repository(
            f"{artifact_name}-repo",
            location=_artifact_registry_location(ctx, cfg),
            repository_id=_repository_id(artifact_name),
            format=cfg.artifact_registry.format,
            labels=ctx.tags,
        )

    def _build_image(
        self,
        ctx: SynthContext[GcpConfig],
        cfg: GcpConfig,
        repository: gcp.artifactregistry.Repository,
        *,
        artifact_slug: str,
    ) -> docker.Image:
        artifact_name = _artifact_pulumi_name(ctx, artifact_slug)
        image_tag = _artifact_tag_for_dir(ctx.build_dir / artifact_slug)
        image_name = pulumi.Output.concat(
            _artifact_registry_location(ctx, cfg),
            "-docker.pkg.dev/",
            repository.project,
            "/",
            repository.repository_id,
            "/",
            artifact_slug,
            ":",
            image_tag,
        )
        return docker.Image(
            f"{artifact_name}-image",
            image_name=image_name,
            build=docker.DockerBuildArgs(
                context=str(ctx.build_dir / artifact_slug),
                dockerfile=str(ctx.build_dir / artifact_slug / "Dockerfile"),
                platform="linux/amd64",
            ),
        )

    def _build_service_account(
        self,
        ctx: SynthContext[GcpConfig],
        cfg: GcpConfig,
    ):
        del cfg
        identities = {identity.id: identity for identity in plan_identities(ctx.bound)}
        identity_id = ctx.resource.inferred.overrides.identity or ctx.resource_id
        identity = identities[identity_id]
        override = ctx.env.identities.get(identity.id)
        if override is not None and override.existing_sa:
            identity = identity.model_copy(update={"existing_principal": override.existing_sa})
        cache_key = _service_account_cache_key(identity.id, identity.existing_principal)
        cached = ctx.state.get(cache_key)
        if isinstance(cached, PlannedServiceAccount):
            return cached
        resources_by_id = {resource.inferred.id: resource for resource in ctx.bound.resources}
        planned_service_account = service_account_for(identity, resources_by_id, ctx=ctx)
        ctx.state[cache_key] = planned_service_account
        return planned_service_account

    def _build_service(
        self,
        ctx: SynthContext[GcpConfig],
        cfg: GcpConfig,
        *,
        image: docker.Image,
        service_account_email: pulumi.Input[str] | None,
        extra_env: Mapping[str, Any] | None,
    ) -> gcp.cloudrunv2.Service:
        env = self._merge_env_vars(ctx, extra_env)
        env_list = [
            gcp.cloudrunv2.ServiceTemplateContainerEnvArgs(name=key, value=value)
            for key, value in env.items()
        ]
        template_kwargs: dict[str, Any] = {
            "timeout": f"{self._timeout_s(ctx)}s",
            "scaling": gcp.cloudrunv2.ServiceTemplateScalingArgs(
                min_instance_count=self._min_instances(ctx),
                max_instance_count=self._max_instances(ctx),
            ),
            "containers": [
                gcp.cloudrunv2.ServiceTemplateContainerArgs(
                    image=image.image_name,
                    envs=env_list,
                    ports=gcp.cloudrunv2.ServiceTemplateContainerPortsArgs(
                        container_port=self._port(ctx),
                    ),
                    resources=gcp.cloudrunv2.ServiceTemplateContainerResourcesArgs(
                        limits={"cpu": self._cpu(ctx), "memory": self._memory(ctx)},
                    ),
                )
            ],
        }
        if service_account_email is not None:
            template_kwargs["service_account"] = service_account_email
        return gcp.cloudrunv2.Service(
            ctx.pulumi_name,
            location=ctx.env.region or "us-central1",
            ingress=self._ingress(ctx),
            deletion_protection=False,
            template=gcp.cloudrunv2.ServiceTemplateArgs(**template_kwargs),
            labels=ctx.tags,
        )

    @staticmethod
    def _storage_backend_names(bound: Plan, roles: Mapping[str, str]) -> tuple[str, ...]:
        """Return unique storage backend names present in `bound` that map to a role."""
        seen: set[str] = set()
        for resource in bound.resources:
            if resource.external:
                continue
            if resource.inferred.kind in _STORAGE_KINDS and resource.backend in roles:
                seen.add(resource.backend)
        return tuple(sorted(seen))

    @staticmethod
    def _merge_env_vars(
        ctx: SynthContext[GcpConfig], extra: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """Merge baseline env, storage-peer env vars, and per-call overrides."""
        merged: dict[str, Any] = {
            "SKAAL_APP": ctx.bound.app,
            "SKAAL_ENV": ctx.env.name,
            "SKAAL_RESOURCE_ID": ctx.resource_id,
            "SKAAL_RESOURCE_KIND": ctx.resource.inferred.kind.value,
            "SKAAL_RESOURCE_BARE_NAME": ctx.resource.inferred.source.bare_name,
            "SKAAL_FINGERPRINT": ctx.bound.bound_fingerprint,
            # ``PORT`` is reserved by Cloud Run — the platform injects it
            # automatically and rejects user-set values. Container code
            # should read ``$PORT`` from the runtime, not from this map.
        }
        merged.update(
            {key: value for peer in ctx.peers.values() for key, value in peer.env_vars.items()}
        )
        runtime_wire = os.environ.get("SKAAL_RUNTIME_WIRE")
        merged["SKAAL_RUNTIME_WIRE"] = "1" if runtime_wire is None else runtime_wire
        if extra:
            merged.update(extra)
        return merged

    @staticmethod
    def _shared_artifact(
        ctx: SynthContext[GcpConfig],
        artifact_slug: str,
    ) -> SharedCloudRunArtifact | None:
        if ctx.resource.inferred.kind is not ResourceKind.FUNCTION:
            return None
        for resource in ctx.bound.resources:
            if resource.inferred.id == ctx.resource_id:
                break
            if resource.external or resource.inferred.kind is not ResourceKind.FUNCTION:
                continue
            if _artifact_slug_for(resource) != artifact_slug:
                continue
            result = ctx.peers.get(resource.inferred.id)
            if result is None:
                continue
            repository = next(
                (extra for extra in result.extras if extra.__class__.__name__ == "Repository"),
                None,
            )
            image = next(
                (extra for extra in result.extras if extra.__class__.__name__ == "Image"),
                None,
            )
            if repository is not None and image is not None:
                return SharedCloudRunArtifact(image=image, repository=repository)
        return None


def _service_account_cache_key(identity_id: str, existing_principal: str | None) -> str:
    suffix = existing_principal or "new"
    return f"gcp-service-account:{identity_id}:{suffix}"


def _artifact_registry_location(ctx: SynthContext[GcpConfig], cfg: GcpConfig) -> str:
    """Return the Artifact Registry location for one synth context.

    Prefers the active environment's region so the image lives next to the
    Cloud Run service (fast pulls, no cross-region egress). Falls back to
    ``GcpConfig.artifact_registry.location`` when ``env.region`` is unset.
    """
    return ctx.env.region or cfg.artifact_registry.location


def _artifact_tag_for_dir(resource_dir: Path) -> str:
    """Return a stable image tag derived from one rendered Cloud Run artifact dir."""
    digest = hashlib.sha256()
    for path in sorted(candidate for candidate in resource_dir.rglob("*") if candidate.is_file()):
        relative = path.relative_to(resource_dir).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()[:16]


def _repository_id(name: str) -> str:
    """Return an Artifact Registry-compatible repository id."""
    sanitized = "".join(char if char.isalnum() else "-" for char in name.lower())
    collapsed = "-".join(part for part in sanitized.split("-") if part)
    return collapsed or "skaal"


def _service_account_id(name: str) -> str:
    """Return a GCP service-account id (must be 6-30 chars, lowercase alphanumeric+hyphens)."""
    sanitized = "".join(char if char.isalnum() else "-" for char in name.lower())
    collapsed = "-".join(part for part in sanitized.split("-") if part) or "skaal"
    # SA ids must be ≤30 chars; hash the tail if it overflows.
    if len(collapsed) <= 30:
        return collapsed
    digest = hashlib.sha1(collapsed.encode("utf-8"), usedforsecurity=False).hexdigest()[:6]
    head = collapsed[:23]
    return f"{head}-{digest}"


def _artifact_pulumi_name(ctx: SynthContext[GcpConfig], artifact_slug: str) -> str:
    """Return the Pulumi name prefix for the artefact shared by `artifact_slug`."""
    if artifact_slug == ctx.resource_slug:
        return ctx.pulumi_name
    app_key = _name_token(ctx.bound.app)
    env_key = _name_token(ctx.env.name)
    return f"skaal-{app_key}-{env_key}-{artifact_slug}"


def _name_token(value: str) -> str:
    """Return a lowercase hyphenated token safe for shared provider names."""
    sanitized = "".join(char if char.isalnum() else "-" for char in value.lower())
    collapsed = "-".join(part for part in sanitized.split("-") if part)
    return collapsed or "skaal"


__all__ = ["CloudRunScaffold", "CloudRunSynth", "PreScaffold"]
