"""Legacy re-export shim for the inference-side model types.

The canonical home is now `skaal.resources._models` (ADR 043 §3, Phase 9
staging). This module is kept temporarily so existing imports of the
form ``from skaal.inference.model import ...`` continue to work while
consumer-side rewrites land in follow-up commits; it will be deleted
when the rewrite sweep completes.
"""

from __future__ import annotations

from skaal.resources._models import (
    Blueprint,
    BlueprintResource,
    Edge,
    EdgeKind,
    Overrides,
    ResourceKind,
    SchemaRef,
    SourceLocation,
    _canonical_payload,
    _canonical_resource_payload,
)

__all__ = [
    "Blueprint",
    "BlueprintResource",
    "Edge",
    "EdgeKind",
    "Overrides",
    "ResourceKind",
    "SchemaRef",
    "SourceLocation",
    "_canonical_payload",
    "_canonical_resource_payload",
]
