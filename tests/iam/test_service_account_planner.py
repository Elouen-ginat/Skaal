"""Coverage for the GCP service-account planner."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

pulumi = pytest.importorskip("pulumi")
pytest.importorskip("pulumi_gcp")

from skaal.deploy._protocol import SynthContext, SynthResult  # noqa: E402
from skaal.deploy.gcp import GcpEnvConfig  # noqa: E402
from skaal.deploy.gcp._config import GcpConfig, IamConfig  # noqa: E402
from skaal.iam import RuntimeIdentity, service_account_for  # noqa: E402
from skaal.permissions import Permission, PermissionSet, PermissionVerb  # noqa: E402
from skaal.resources import (  # noqa: E402  # noqa: E402
    BlueprintResource,
    Environment,
    Overrides,
    Plan,
    PlannedResource,
    ResourceKind,
    SourceLocation,
    Target,
)


class _Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str, dict[str, Any]]:
        outputs = dict(args.inputs)
        outputs.setdefault("name", args.name)
        outputs.setdefault("project", "test-project")
        outputs.setdefault("email", f"{args.name}@test-project.iam.gserviceaccount.com")
        outputs.setdefault("dataset_id", args.name.replace("-", "_"))
        outputs.setdefault("secret_id", args.name)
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


def _planned(
    *,
    qualname: str,
    kind: ResourceKind,
    backend: str,
    permissions: tuple[Permission, ...] = (),
) -> PlannedResource:
    resource = BlueprintResource(
        id=f"app.main:{qualname}",
        kind=kind,
        source=SourceLocation(module="app.main", qualname=qualname, file="x", line=1),
        overrides=Overrides(permissions=PermissionSet(permissions=permissions)),
    )
    return PlannedResource(inferred=resource, backend=backend, pinned=False)


def _context(
    plan: Plan,
    resource: PlannedResource,
    *,
    peers: dict[str, SynthResult] | None = None,
    options: dict[str, Any] | None = None,
) -> SynthContext[GcpConfig]:
    base_iam = {"iam": {"provision_service_account": True}}
    gcp_kwargs = options or base_iam
    env = Environment(
        project="test-project",
        name="prod",
        target=Target.GCP,
        region="us-central1",
        gcp=GcpEnvConfig.model_validate(gcp_kwargs)
        if options is not None
        else GcpEnvConfig(iam=IamConfig(provision_service_account=True)),
    )
    return SynthContext(
        bound=plan,
        resource=resource,
        env=env,
        build_dir=Path("."),
        resource_slug="handler-12345678",
        peers=peers or {},
        config=GcpConfig.model_validate(gcp_kwargs),
    )


def test_service_account_for_emits_project_and_bucket_bindings() -> None:
    import pulumi_gcp as gcp

    photos = _planned(qualname="Photos", kind=ResourceKind.BLOB, backend="gcs")
    handler = _planned(
        qualname="handler",
        kind=ResourceKind.FUNCTION,
        backend="cloud-run",
        permissions=(Permission(verb=PermissionVerb.READ, target=photos.inferred.id),),
    )
    plan = Plan(app="svc", environment="prod", resources=(photos, handler))
    bucket = gcp.storage.Bucket("photos-bucket", location="US")
    identity = RuntimeIdentity(
        id=handler.inferred.id,
        permissions=handler.inferred.overrides.permissions,
        bound_to=(handler.inferred.id,),
    )

    planned = service_account_for(
        identity,
        {resource.inferred.id: resource for resource in plan.resources},
        ctx=_context(
            plan,
            handler,
            peers={
                photos.inferred.id: SynthResult(
                    resource_id=photos.inferred.id,
                    primary=bucket,
                )
            },
        ),
    )

    assert planned.service_account is not None
    assert planned.email is not None
    class_names = {binding.__class__.__name__ for binding in planned.bindings}
    assert "IAMMember" in class_names
    assert "BucketIAMMember" in class_names


def test_service_account_for_existing_sa_skips_account_creation() -> None:
    handler = _planned(qualname="handler", kind=ResourceKind.FUNCTION, backend="cloud-run")
    plan = Plan(app="svc", environment="prod", resources=(handler,))
    identity = RuntimeIdentity(
        id=handler.inferred.id,
        bound_to=(handler.inferred.id,),
        existing_principal="corp-sa@test-project.iam.gserviceaccount.com",
    )

    planned = service_account_for(
        identity,
        {handler.inferred.id: handler},
        ctx=_context(plan, handler),
    )

    assert planned.service_account is None
    assert planned.email == "corp-sa@test-project.iam.gserviceaccount.com"
