"""Coverage for `skaal.iam.plan_identities`."""

from __future__ import annotations

from skaal.binding.model import Plan, PlannedResource
from skaal.iam import plan_identities
from skaal.inference.model import (
    BlueprintResource,
    Overrides,
    ResourceKind,
    SourceLocation,
)
from skaal.permissions import Permission, PermissionSet, PermissionVerb


def _resource(
    *,
    qualname: str,
    kind: ResourceKind = ResourceKind.FUNCTION,
    identity: str | None = None,
    permissions: tuple[Permission, ...] = (),
) -> BlueprintResource:
    return BlueprintResource(
        id=f"app.main:{qualname}",
        kind=kind,
        source=SourceLocation(module="app.main", qualname=qualname, file="?", line=1),
        overrides=Overrides(
            identity=identity,
            permissions=PermissionSet(permissions=permissions),
        ),
    )


def _planned(resource: BlueprintResource, *, backend: str = "lambda") -> PlannedResource:
    return PlannedResource(inferred=resource, backend=backend, pinned=False)


def _plan(*planned: PlannedResource) -> Plan:
    return Plan(app="svc", environment="prod", resources=planned)


def test_plan_identities_default_one_per_resource() -> None:
    plan = _plan(
        _planned(_resource(qualname="login")),
        _planned(_resource(qualname="logout")),
    )
    identities = plan_identities(plan)
    assert [identity.id for identity in identities] == [
        "app.main:login",
        "app.main:logout",
    ]
    assert all(len(identity.bound_to) == 1 for identity in identities)


def test_plan_identities_skips_storage_kinds() -> None:
    plan = _plan(
        _planned(_resource(qualname="Sessions", kind=ResourceKind.STORE), backend="dynamodb"),
        _planned(_resource(qualname="login", kind=ResourceKind.FUNCTION)),
    )
    identities = plan_identities(plan)
    assert [identity.id for identity in identities] == ["app.main:login"]


def test_plan_identities_collapses_shared_identity() -> None:
    read_sessions = Permission(verb=PermissionVerb.READ, target="app.main:Sessions")
    write_outbox = Permission(verb=PermissionVerb.WRITE, target="app.main:Outbox")
    plan = _plan(
        _planned(
            _resource(
                qualname="login",
                identity="user_api",
                permissions=(read_sessions,),
            )
        ),
        _planned(
            _resource(
                qualname="logout",
                identity="user_api",
                permissions=(write_outbox,),
            )
        ),
    )
    identities = plan_identities(plan)
    assert [identity.id for identity in identities] == ["user_api"]
    shared = identities[0]
    assert set(shared.bound_to) == {"app.main:login", "app.main:logout"}
    verbs_by_target = shared.permissions.by_target()
    assert verbs_by_target["app.main:Sessions"] == frozenset({PermissionVerb.READ})
    assert verbs_by_target["app.main:Outbox"] == frozenset({PermissionVerb.WRITE})


def test_plan_identities_preserves_first_encounter_order() -> None:
    plan = _plan(
        _planned(_resource(qualname="schedule_a", kind=ResourceKind.SCHEDULE)),
        _planned(_resource(qualname="login", identity="user_api")),
        _planned(_resource(qualname="job_b", kind=ResourceKind.JOB)),
        _planned(_resource(qualname="logout", identity="user_api")),
    )
    identities = plan_identities(plan)
    assert [identity.id for identity in identities] == [
        "app.main:schedule_a",
        "user_api",
        "app.main:job_b",
    ]


def test_plan_identities_unions_inferred_and_explicit_permissions() -> None:
    plan = _plan(
        _planned(
            _resource(
                qualname="login",
                identity="user_api",
                permissions=(Permission(verb=PermissionVerb.READ, target="app.main:Sessions"),),
            )
        ),
        _planned(
            _resource(
                qualname="logout",
                identity="user_api",
                permissions=(
                    Permission(
                        verb=PermissionVerb.READ,
                        target="app.main:Sessions",
                        source="explicit",
                    ),
                    Permission(verb=PermissionVerb.WRITE, target="app.main:Sessions"),
                ),
            )
        ),
    )
    identities = plan_identities(plan)
    assert len(identities) == 1
    verbs = identities[0].permissions.by_target()["app.main:Sessions"]
    assert verbs == frozenset({PermissionVerb.READ, PermissionVerb.WRITE})


def test_plan_identities_empty_plan() -> None:
    plan = _plan()
    assert plan_identities(plan) == ()
