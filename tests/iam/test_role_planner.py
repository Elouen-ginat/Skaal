"""Coverage for the AWS IAM role planner."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

pulumi = pytest.importorskip("pulumi")
pytest.importorskip("pulumi_aws")

from skaal.deploy._naming import resource_slug  # noqa: E402
from skaal.deploy._protocol import SynthContext  # noqa: E402
from skaal.deploy.aws._config import AwsConfig  # noqa: E402
from skaal.iam import RuntimeIdentity, iam_role_for  # noqa: E402
from skaal.permissions import Permission, PermissionSet, PermissionVerb  # noqa: E402
from skaal.resources import (  # noqa: E402  # noqa: E402
    BoundPlan,
    BoundResource,
    Environment,
    Overrides,
    Resource,
    ResourceKind,
    SourceLocation,
    Target,
)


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
) -> BoundResource:
    resource = Resource(
        id=f"app.main:{qualname}",
        kind=kind,
        source=SourceLocation(module="app.main", qualname=qualname, file="x", line=1),
        overrides=Overrides(permissions=PermissionSet(permissions=permissions)),
    )
    return BoundResource(resource=resource, backend=backend, pinned=False)


def _context(plan: BoundPlan, resource: BoundResource) -> SynthContext[AwsConfig]:
    env = Environment(
        project="test",
        name="prod",
        target=Target.AWS,
        region="us-east-1",
        account_id="123456789012",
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
        permissions=(Permission(verb=PermissionVerb.READ, target=sessions.resource.id),),
    )
    plan = BoundPlan(app="svc", environment="prod", resources=(sessions, login))
    identity = RuntimeIdentity(
        id=login.resource.id,
        permissions=login.resource.overrides.permissions,
        bound_to=(login.resource.id,),
    )

    planned = iam_role_for(
        identity,
        {resource.resource.id: resource for resource in plan.resources},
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
    plan = BoundPlan(app="svc", environment="prod", resources=(login,))
    identity = RuntimeIdentity(
        id=login.resource.id,
        bound_to=(login.resource.id,),
        existing_principal="arn:aws:iam::123456789012:role/corp-login",
    )

    planned = iam_role_for(
        identity,
        {login.resource.id: login},
        ctx=_context(plan, login),
    )

    assert planned.role is None
    assert planned.basic_execution_attachment is None
    assert planned.role_arn == "arn:aws:iam::123456789012:role/corp-login"
    assert planned.role_name == "corp-login"
    assert planned.policy is None


def test_iam_role_for_existing_arn_still_emits_inline_policy() -> None:
    sessions = _planned(qualname="Sessions", kind=ResourceKind.STORE, backend="dynamodb")
    login = _planned(
        qualname="login",
        kind=ResourceKind.FUNCTION,
        backend="lambda",
        permissions=(Permission(verb=PermissionVerb.WRITE, target=sessions.resource.id),),
    )
    plan = BoundPlan(app="svc", environment="prod", resources=(sessions, login))
    identity = RuntimeIdentity(
        id=login.resource.id,
        permissions=login.resource.overrides.permissions,
        bound_to=(login.resource.id,),
        existing_principal="arn:aws:iam::123456789012:role/corp-login",
    )

    planned = iam_role_for(
        identity,
        {resource.resource.id: resource for resource in plan.resources},
        ctx=_context(plan, login),
    )

    assert planned.role is None
    assert planned.basic_execution_attachment is None
    assert planned.policy is not None
    policy_json = asyncio.get_event_loop().run_until_complete(planned.policy.policy.future())
    document = json.loads(policy_json)
    [statement] = document["Statement"]
    assert all("FullAccess" not in action for action in statement["Action"])


def test_iam_config_has_no_legacy_policies_field() -> None:
    """ADR 043 Phase 11: managed-policy table is deleted, not migrated."""
    from skaal.deploy.aws._config import IamConfig

    assert "policies" not in IamConfig.model_fields


def test_aws_iam_action_tables_never_widen_to_full_access() -> None:
    """No statement template anywhere encodes a `*FullAccess` managed policy."""
    from skaal.iam.actions import AWS_IAM_ACTIONS

    for verbs in AWS_IAM_ACTIONS.values():
        for action in verbs.values():
            for entry in action.actions:
                assert "FullAccess" not in entry


def test_iam_role_for_sanitizes_identity_ids_for_aws_role_names() -> None:
    mounted = _planned(qualname="todos.mount(/)", kind=ResourceKind.ASGI_SERVICE, backend="lambda")
    plan = BoundPlan(app="svc", environment="prod", resources=(mounted,))
    identity = RuntimeIdentity(
        id=mounted.resource.id,
        bound_to=(mounted.resource.id,),
    )

    planned = iam_role_for(
        identity,
        {mounted.resource.id: mounted},
        ctx=_context(plan, mounted),
    )

    assert planned.role is not None
    role_name = asyncio.get_event_loop().run_until_complete(planned.role.name.future())
    assert role_name == "skaal-app.main-todos.mount-role"
    assert len(role_name) <= 64
