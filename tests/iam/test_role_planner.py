"""Coverage for the AWS IAM role planner."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

pulumi = pytest.importorskip("pulumi")
pytest.importorskip("pulumi_aws")

from skaal.binding.model import (  # noqa: E402
    BackendConfig,
    Environment,
    Plan,
    PlannedResource,
    Target,
)
from skaal.deploy._naming import resource_slug  # noqa: E402
from skaal.deploy._protocol import SynthContext  # noqa: E402
from skaal.deploy.aws._config import AwsConfig  # noqa: E402
from skaal.iam import RuntimeIdentity, iam_role_for  # noqa: E402
from skaal.inference.model import (  # noqa: E402
    BlueprintResource,
    Overrides,
    ResourceKind,
    SourceLocation,
)
from skaal.permissions import Permission, PermissionSet, PermissionVerb  # noqa: E402


class _Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str, dict[str, Any]]:
        outputs = dict(args.inputs)
        outputs.setdefault("arn", f"arn:aws:mock::{args.name}")
        outputs.setdefault("name", args.name)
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


def _context(plan: Plan, resource: PlannedResource) -> SynthContext[AwsConfig]:
    env = Environment(
        project="test",
        name="prod",
        target=Target.AWS,
        region="us-east-1",
        backends={"aws": BackendConfig(options={"account_id": "123456789012"})},
    )
    return SynthContext(
        bound=plan,
        resource=resource,
        env=env,
        build_dir=Path("."),
        resource_slug="login-12345678",
        peers={},
        config=AwsConfig(),
    )


def test_iam_role_for_emits_scoped_inline_policy() -> None:
    sessions = _planned(qualname="Sessions", kind=ResourceKind.STORE, backend="dynamodb")
    login = _planned(
        qualname="login",
        kind=ResourceKind.FUNCTION,
        backend="lambda",
        permissions=(Permission(verb=PermissionVerb.READ, target=sessions.inferred.id),),
    )
    plan = Plan(app="svc", environment="prod", resources=(sessions, login))
    identity = RuntimeIdentity(
        id=login.inferred.id,
        permissions=login.inferred.overrides.permissions,
        bound_to=(login.inferred.id,),
    )

    planned = iam_role_for(
        identity,
        {resource.inferred.id: resource for resource in plan.resources},
        ctx=_context(plan, login),
    )

    assert planned.role is not None
    assert planned.basic_execution_attachment is not None
    assert planned.policy is not None
    policy_json = asyncio.get_event_loop().run_until_complete(planned.policy.policy.future())
    document = json.loads(policy_json)
    assert document["Version"] == "2012-10-17"
    [statement] = document["Statement"]
    assert statement["Action"] == [
        "dynamodb:GetItem",
        "dynamodb:BatchGetItem",
        "dynamodb:Query",
        "dynamodb:Scan",
        "dynamodb:DescribeTable",
    ]
    expected_name = f"skaal-{resource_slug(sessions)}"
    assert statement["Resource"] == (
        f"arn:aws:dynamodb:us-east-1:123456789012:table/{expected_name}"
    )


def test_iam_role_for_existing_arn_skips_role_creation() -> None:
    login = _planned(qualname="login", kind=ResourceKind.FUNCTION, backend="lambda")
    plan = Plan(app="svc", environment="prod", resources=(login,))
    identity = RuntimeIdentity(
        id=login.inferred.id,
        bound_to=(login.inferred.id,),
        existing_principal="arn:aws:iam::123456789012:role/corp-login",
    )

    planned = iam_role_for(
        identity,
        {login.inferred.id: login},
        ctx=_context(plan, login),
    )

    assert planned.role is None
    assert planned.basic_execution_attachment is None
    assert planned.role_arn == "arn:aws:iam::123456789012:role/corp-login"
    assert planned.role_name == "corp-login"
    assert planned.policy is None
