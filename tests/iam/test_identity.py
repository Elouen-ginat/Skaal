"""Coverage for the `RuntimeIdentity` / `IdentityOverride` models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from skaal import App
from skaal.iam import IdentityOverride, RuntimeIdentity
from skaal.permissions import Permission, PermissionSet, PermissionVerb


def test_runtime_identity_defaults() -> None:
    identity = RuntimeIdentity(id="user_api")
    assert identity.id == "user_api"
    assert identity.permissions == PermissionSet()
    assert identity.bound_to == ()
    assert identity.existing_principal is None


def test_runtime_identity_carries_permission_union() -> None:
    perms = PermissionSet(
        permissions=(
            Permission(verb=PermissionVerb.READ, target="app.main:Sessions"),
            Permission(verb=PermissionVerb.WRITE, target="app.main:Outbox"),
        )
    )
    identity = RuntimeIdentity(id="user_api", permissions=perms)
    assert {p.verb for p in identity.permissions.permissions} == {
        PermissionVerb.READ,
        PermissionVerb.WRITE,
    }


def test_bound_to_normalizes_callables() -> None:
    app = App("svc")

    @app.expose()
    async def login() -> dict[str, str]:
        return {"ok": "1"}

    @app.expose()
    async def logout() -> dict[str, str]:
        return {"ok": "1"}

    identity = RuntimeIdentity(id="user_api", bound_to=(login, logout))
    inferred_ids = {login.__skaal_inferred__.id, logout.__skaal_inferred__.id}
    assert set(identity.bound_to) == inferred_ids


def test_bound_to_accepts_single_id_string() -> None:
    identity = RuntimeIdentity(id="user_api", bound_to="app.main:login")
    assert identity.bound_to == ("app.main:login",)


def test_bound_to_rejects_unsupported_type() -> None:
    with pytest.raises((ValidationError, TypeError)):
        RuntimeIdentity(id="user_api", bound_to=42)  # type: ignore[arg-type]


def test_identity_override_defaults() -> None:
    override = IdentityOverride(existing_arn="arn:aws:iam::1:role/x")
    assert override.existing_arn == "arn:aws:iam::1:role/x"
    assert override.existing_sa is None


def test_identity_override_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        IdentityOverride(existing_lambda="arn:aws:lambda:::fn")  # type: ignore[call-arg]


def test_runtime_identity_frozen() -> None:
    identity = RuntimeIdentity(id="user_api")
    with pytest.raises(ValidationError):
        identity.id = "other"  # type: ignore[misc]
