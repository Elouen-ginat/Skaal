"""The binding layer (ADR 028 §6.3, ADR 031).

Combines a `Blueprint` with an `Environment` and the `skaal.lock` file
to produce a `BoundPlan` — every resource bound to exactly one concrete
backend by deterministic table lookup.

The public surface re-exports the pydantic models, the `plan` function,
and the registry/defaults helpers used by the runtime and deploy layers.
"""

from __future__ import annotations

from skaal.binding.bind import plan
from skaal.binding.defaults import DEFAULTS
from skaal.binding.registry import (
    REGISTRY,
    BackendCapabilities,
    BackendSpec,
    lookup,
    lookup_token,
    tokens_for,
)
from skaal.resources import (
    BoundPlan,
    BoundResource,
    Environment,
    EnvOverride,
    LockEntry,
    LockFile,
    Target,
)

__all__ = [
    "DEFAULTS",
    "REGISTRY",
    "BackendCapabilities",
    "BackendSpec",
    "BoundPlan",
    "BoundResource",
    "EnvOverride",
    "Environment",
    "LockEntry",
    "LockFile",
    "Target",
    "lookup",
    "lookup_token",
    "plan",
    "tokens_for",
]
