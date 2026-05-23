"""skaal.inference — walk an `App` into a deterministic `Blueprint`.

This package is the contract between the user-facing primitives and every
later phase of the redesign: the binding layer (Phase 3) consumes
`Blueprint`, the runtime/deploy layer (Phase 4) consumes the `Plan`
derived from it, and the plan-diff CLI (Phase 6) compares two fingerprints.

See ADR 028 §6.2 and ADR 030 for the design.
"""

from __future__ import annotations

from skaal.inference.fingerprint import fingerprint_plan, fingerprint_resource
from skaal.inference.model import (
    Blueprint,
    BlueprintResource,
    Edge,
    EdgeKind,
    Overrides,
    ResourceKind,
    SchemaRef,
    SourceLocation,
)
from skaal.inference.walk import blueprint
from skaal.permissions import Permission, PermissionSet, PermissionVerb
from skaal.permissions.infer import infer_permissions

__all__ = [
    "Blueprint",
    "BlueprintResource",
    "Edge",
    "EdgeKind",
    "Overrides",
    "Permission",
    "PermissionSet",
    "PermissionVerb",
    "ResourceKind",
    "SchemaRef",
    "SourceLocation",
    "blueprint",
    "fingerprint_plan",
    "fingerprint_resource",
    "infer_permissions",
]
