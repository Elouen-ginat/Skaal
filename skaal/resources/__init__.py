"""skaal.resources — unified resource-graph types (ADR 043 §3).

This package is the canonical home for the cross-target data shape
shared between the inference, binding, deploy, and runtime layers. It
collects the new types introduced by ADR 043 (`ConnectionDescriptor`,
`BackendWiring`, `IamAction`, `GcpRoleSpec`, `EnvVarKey`,
`ApiRequirement`, `ApiRequirementSet`, `SecretRef`, `SecretProvider`,
`Artefact`, `ArtefactPlan`, the `STORAGE_KINDS` / `COMPUTE_KINDS`
membership sets, and the typed-id normalisers) together with the
model classes that previously lived under `skaal.inference.model` and
`skaal.binding.model`.

The class definitions live in `skaal.resources._models` under the
ADR-043 canonical names (`Resource`, `BoundResource`, `BoundPlan`); the
legacy names (`BlueprintResource`, `PlannedResource`, `Plan`) were
removed in the Phase 9 rename sweep with no compatibility shim.
"""

from __future__ import annotations

from skaal.resources._identifiers import (
    _normalize_backend_to_name,
    _normalize_target_to_id,
)
from skaal.resources._models import (
    Blueprint,
    BoundPlan,
    BoundResource,
    Edge,
    EdgeKind,
    Environment,
    EnvOverride,
    LocalEnvConfig,
    LockEntry,
    LockFile,
    Overrides,
    Resource,
    ResourceKind,
    SchemaRef,
    SourceLocation,
    Target,
)
from skaal.resources.apis import ApiRequirement, ApiRequirementSet
from skaal.resources.artefact import Artefact, ArtefactPlan
from skaal.resources.connection import (
    BackendWiring,
    ConnectionDescriptor,
    EnvVarKey,
    GcpRoleSpec,
    IamAction,
    RuntimeOptionValue,
)
from skaal.resources.kinds import COMPUTE_KINDS, STORAGE_KINDS
from skaal.resources.secret import SecretProvider, SecretRef, secret


def _rebuild_environment_with_typed_configs() -> None:
    """Rebuild `Environment` after the deploy-side env configs are importable.

    `Environment` declares `aws: AwsEnvConfig` and `gcp: GcpEnvConfig` as
    forward refs (the eager imports would cycle through `skaal.deploy.__init__`).
    This helper imports the leaf modules without triggering the deploy
    registry, then asks pydantic to resolve the refs.
    """
    from skaal.deploy.aws._config import AwsEnvConfig
    from skaal.deploy.gcp._config import GcpEnvConfig

    Environment.model_rebuild(
        _types_namespace={
            "AwsEnvConfig": AwsEnvConfig,
            "GcpEnvConfig": GcpEnvConfig,
        }
    )


_rebuild_environment_with_typed_configs()

__all__ = [
    "COMPUTE_KINDS",
    "STORAGE_KINDS",
    "ApiRequirement",
    "ApiRequirementSet",
    "Artefact",
    "ArtefactPlan",
    "BackendWiring",
    "Blueprint",
    "BoundPlan",
    "BoundResource",
    "ConnectionDescriptor",
    "Edge",
    "EdgeKind",
    "EnvOverride",
    "EnvVarKey",
    "Environment",
    "GcpRoleSpec",
    "IamAction",
    "LocalEnvConfig",
    "LockEntry",
    "LockFile",
    "Overrides",
    "Resource",
    "ResourceKind",
    "RuntimeOptionValue",
    "SchemaRef",
    "SecretProvider",
    "SecretRef",
    "SourceLocation",
    "Target",
    "_normalize_backend_to_name",
    "_normalize_target_to_id",
    "secret",
]
