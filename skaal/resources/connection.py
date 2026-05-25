"""`EnvVarKey`, `ConnectionDescriptor`, `IamAction`, `GcpRoleSpec`, `BackendWiring`.

Canonical fix for ADR 043 Problem 3 (cold-start contract triplication).
Each backend declares one `BackendWiring`; the synth, the runtime
factory, the IAM planner, and the API preflight all consume this same
object. Today the equivalent knowledge is reimplemented in three places
(synth, runtime/models, runtime/factories) — see ADR 043 §3.3.
"""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

from skaal.permissions.verbs import PermissionVerb
from skaal.resources.apis import ApiRequirement
from skaal.resources.kinds import ResourceKind

RuntimeOptionValue: TypeAlias = str | int | float | bool


class EnvVarKey(BaseModel):
    """One env-var name templated against a resource slug."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    role: Literal["primary", "secondary", "tertiary"] = "primary"


class ConnectionDescriptor(BaseModel):
    """Cold-start contract for one bound resource.

    Synth code reads `env_var_keys` to render the Lambda / Cloud Run
    environment block; the runtime factory reads the same keys to decode
    the inbound env values. Replaces the five `*ConnectionRef` subclasses.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ResourceKind
    backend_name: str
    env_var_keys: tuple[EnvVarKey, ...]
    options: dict[str, RuntimeOptionValue] = Field(default_factory=dict)


class IamAction(BaseModel):
    """One verb → AWS IAM action mapping for a backend.

    `resource_arn_template` may use the ``{slug}`` placeholder; when
    `None` the planner emits ``"*"`` for the resource scope.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    actions: tuple[str, ...]
    resource_arn_template: str | None = None


class GcpRoleSpec(BaseModel):
    """One verb → GCP role mapping for a backend."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verb: PermissionVerb
    role: str
    scope: Literal["project", "resource"] = "resource"


class BackendWiring(BaseModel):
    """Single declarative spec per backend (ADR 043 §3.3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend_name: str
    kind: ResourceKind
    env_var_template: tuple[str, ...]
    iam_actions: tuple[IamAction, ...] = ()
    gcp_roles: tuple[GcpRoleSpec, ...] = ()
    api_requirements: tuple[ApiRequirement, ...] = ()


__all__ = [
    "BackendWiring",
    "ConnectionDescriptor",
    "EnvVarKey",
    "GcpRoleSpec",
    "IamAction",
    "RuntimeOptionValue",
]
