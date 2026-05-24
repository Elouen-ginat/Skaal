"""Coverage for the `skaal.resources` package (ADR 043 §3, §9)."""

from __future__ import annotations

import pytest

from skaal import (
    COMPUTE_KINDS,
    STORAGE_KINDS,
    ApiRequirement,
    ApiRequirementSet,
    Artefact,
    ArtefactPlan,
    BackendWiring,
    BoundPlan,
    BoundResource,
    ConnectionDescriptor,
    EnvVarKey,
    GcpRoleSpec,
    IamAction,
    Resource,
    ResourceKind,
)
from skaal.binding.model import Target
from skaal.permissions import PermissionVerb
from skaal.resources import _normalize_backend_to_name, _normalize_target_to_id
from skaal.resources.secret import SecretProvider, SecretRef, secret


def test_resource_alias_is_blueprint_resource() -> None:
    from skaal.inference.model import BlueprintResource

    assert Resource is BlueprintResource


def test_bound_alias_is_plan() -> None:
    from skaal.binding.model import Plan, PlannedResource

    assert BoundPlan is Plan
    assert BoundResource is PlannedResource


def test_storage_compute_kinds_partition_resource_kinds() -> None:
    assert STORAGE_KINDS.isdisjoint(COMPUTE_KINDS)
    assert STORAGE_KINDS | COMPUTE_KINDS == set(ResourceKind)


def test_env_var_key_defaults_to_primary_role() -> None:
    key = EnvVarKey(name="SKAAL_TABLE_USERS")
    assert key.role == "primary"


def test_connection_descriptor_round_trips_options() -> None:
    desc = ConnectionDescriptor(
        kind=ResourceKind.STORE,
        backend_name="dynamodb",
        env_var_keys=(EnvVarKey(name="SKAAL_TABLE_USERS"),),
        options={"endpoint": "http://localhost:8000", "retry": 3},
    )
    round_tripped = ConnectionDescriptor.model_validate_json(desc.model_dump_json())
    assert round_tripped == desc


def test_backend_wiring_unions_iam_and_gcp_specs() -> None:
    wiring = BackendWiring(
        backend_name="dynamodb",
        kind=ResourceKind.STORE,
        env_var_template=("SKAAL_TABLE_{slug}",),
        iam_actions=(IamAction(verb=PermissionVerb.READ, actions=("dynamodb:GetItem",)),),
        gcp_roles=(GcpRoleSpec(verb=PermissionVerb.READ, role="roles/datastore.user"),),
        api_requirements=(ApiRequirement(target=Target.GCP, service="firestore.googleapis.com"),),
    )
    assert wiring.iam_actions[0].verb is PermissionVerb.READ
    assert wiring.gcp_roles[0].role == "roles/datastore.user"


def test_api_requirement_set_is_frozen() -> None:
    req = ApiRequirement(target=Target.GCP, service="firestore.googleapis.com")
    s = ApiRequirementSet(requirements=(req,))
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        s.requirements = ()  # type: ignore[misc]


def test_secret_factory_accepts_string_or_enum() -> None:
    a = secret("env", "DB_DSN")
    b = secret(SecretProvider.ENV, "DB_DSN")
    assert a == b == SecretRef(provider=SecretProvider.ENV, key="DB_DSN")


def test_artefact_plan_round_trip(tmp_path) -> None:
    art = Artefact(
        id="thin-py311",
        fingerprint="abc123",
        base_image="ghcr.io/elouen-ginat/skaal/runtime-aws-py311:0.4.0-alpha.0",
        build_context=tmp_path,
        bound_resources=("app.main:login",),
    )
    plan = ArtefactPlan(artefacts=(art,), bindings={"app.main:login": "thin-py311"})
    assert plan.bindings["app.main:login"] == "thin-py311"


def test_normalize_target_to_id_passes_strings_through() -> None:
    assert _normalize_target_to_id("app.main:Sessions") == "app.main:Sessions"


def test_normalize_target_to_id_rejects_non_resource_values() -> None:
    with pytest.raises(TypeError):
        _normalize_target_to_id(42)


def test_normalize_backend_to_name_accepts_token_class() -> None:
    from skaal.backends._base import Backend

    class FakeBackend(Backend[object]):
        name = "fake"

    assert _normalize_backend_to_name(FakeBackend) == "fake"
    assert _normalize_backend_to_name("redis") == "redis"
    with pytest.raises(TypeError):
        _normalize_backend_to_name(object())


def test_app_env_registers_environment() -> None:
    from skaal import App

    app = App("acme")
    env = app.env("prod", target="aws", project="acme", region="us-east-1")
    assert app.envs["prod"] is env
    assert env.project == "acme"
    assert env.target.value == "aws"


def test_app_env_rejects_duplicate_name() -> None:
    from skaal import App

    app = App("acme")
    app.env("prod", target="aws", project="acme", region="us-east-1")
    with pytest.raises(ValueError, match="already declared"):
        app.env("prod", target="aws", project="acme-2", region="us-east-1")


def test_environment_requires_project_for_cloud_targets() -> None:
    from pydantic import ValidationError

    from skaal.binding.model import Environment

    with pytest.raises(ValidationError, match="non-empty `project` is required"):
        Environment(name="prod", target=Target.AWS, region="us-east-1")
    with pytest.raises(ValidationError, match="non-empty `project` is required"):
        Environment(name="prod", target=Target.GCP, region="us-central1")

    local = Environment(name="local", target=Target.LOCAL)
    assert local.project == ""


def test_blueprint_and_plan_carry_project() -> None:
    from skaal.binding.model import Plan
    from skaal.inference.model import Blueprint

    bp = Blueprint(app="acme", project="acme-proj")
    assert bp.project == "acme-proj"

    plan = Plan(app="acme", project="acme-proj", environment="prod")
    assert plan.project == "acme-proj"
