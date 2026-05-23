"""Target-agnostic identity model — ADR 043 §2.6 / §2.7."""

from __future__ import annotations

from collections.abc import Iterable
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

from skaal.permissions import PermissionSet
from skaal.permissions.verbs import _normalize_target_to_id


class RuntimeIdentity(BaseModel):
    """The IAM principal one or more compute resources run as.

    The planner (`plan_identities`, landing in a follow-up commit) groups
    compute resources by their `Overrides.identity` and unions their
    permissions. The per-target planners (`iam_role_for` /
    `service_account_for`) consume `permissions` to emit exactly the actions
    the function bodies call.

    Args:
        id: Stable identity slug — becomes the IAM role / service-account name.
        permissions: Union of every bound compute resource's inferred and
            explicit permissions.
        bound_to: Canonical resource ids of the compute resources sharing
            this identity. Stored as a tuple for deterministic
            fingerprinting; the field validator normalises class /
            callable references to id strings.
        existing_principal: AWS role ARN or GCP service-account email when
            the user wants Skaal to attach to a pre-existing principal
            instead of creating one. `None` means create a fresh role /
            service account.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    permissions: PermissionSet = Field(default_factory=PermissionSet)
    bound_to: tuple[str, ...] = ()
    existing_principal: str | None = None

    @field_validator("bound_to", mode="before")
    @classmethod
    def _normalize_bound_to(cls, value: object) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            return (value,)
        if isinstance(value, tuple | list):
            entries = cast(Iterable[object], value)
            return tuple(_normalize_target_to_id(entry) for entry in entries)
        raise TypeError(
            "Expected a tuple/list of resource classes, `@app.expose()` callables, or id "
            f"strings; got {value!r}."
        )


class IdentityOverride(BaseModel):
    """Env-level override pointing one identity at a pre-existing principal.

    Keys the env's `identities` dict by identity id (matches `identity=`
    on `@app.expose()` or the slug of an un-shared function). Exactly one
    of `existing_arn` (AWS) / `existing_sa` (GCP) should be set per env —
    the planner picks the field matching the env's target.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    existing_arn: str | None = None
    existing_sa: str | None = None


__all__ = ["IdentityOverride", "RuntimeIdentity"]
