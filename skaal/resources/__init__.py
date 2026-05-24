"""skaal.resources — unified resource-graph types (ADR 043 §3).

This package is the canonical home for the cross-target data shape
shared between the inference, binding, deploy, and runtime layers. It
collects the new types introduced by ADR 043 (`ConnectionDescriptor`,
`BackendWiring`, `IamAction`, `GcpRoleSpec`, `EnvVarKey`,
`ApiRequirement`, `ApiRequirementSet`, `SecretRef`, `SecretProvider`,
`Artefact`, `ArtefactPlan`, the `STORAGE_KINDS` / `COMPUTE_KINDS`
membership sets, and the typed-id normalisers) alongside the existing
model types they sit next to.

The legacy class names exposed by `skaal.inference.model` and
`skaal.binding.model` are re-exported here under their ADR-043 names —
`Resource` (was `BlueprintResource`), `BoundResource` (was
`PlannedResource`), `BoundPlan` (was `Plan`) — so new call sites can
import the new vocabulary from one package while the existing modules
continue to function. The deletion of `inference.model` / `binding.model`
per ADR 043 §3.1 is staged across subsequent commits.
"""

from __future__ import annotations

from skaal.binding.model import (
    EnvOverride,
    Target,
)
from skaal.binding.model import (
    Plan as BoundPlan,
)
from skaal.binding.model import (
    PlannedResource as BoundResource,
)
from skaal.inference.model import (
    Blueprint,
    Edge,
    EdgeKind,
    Overrides,
    SchemaRef,
    SourceLocation,
)
from skaal.inference.model import (
    BlueprintResource as Resource,
)
from skaal.resources._identifiers import (
    _normalize_backend_to_name,
    _normalize_target_to_id,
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
from skaal.resources.kinds import COMPUTE_KINDS, STORAGE_KINDS, ResourceKind
from skaal.resources.secret import SecretProvider, SecretRef, secret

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
    "GcpRoleSpec",
    "IamAction",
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
