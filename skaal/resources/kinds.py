"""Resource-kind enum and the canonical STORAGE / COMPUTE membership sets.

The sets are deliberately stored as `frozenset[ResourceKind]` so callers
can write `kind in STORAGE_KINDS` without re-deriving the membership at
every site. The three duplicate copies of the storage-kinds set in the
deploy layer (ADR 043 Problem 6, row 5) collapse onto this one
declaration.
"""

from __future__ import annotations

# Re-export the existing enum so callers can `from skaal.resources import ResourceKind`.
from skaal.resources._models import ResourceKind

STORAGE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.STORE,
        ResourceKind.RELATIONAL,
        ResourceKind.BLOB,
        ResourceKind.CHANNEL,
        ResourceKind.SECRET,
    }
)

COMPUTE_KINDS: frozenset[ResourceKind] = frozenset(
    {
        ResourceKind.FUNCTION,
        ResourceKind.ASGI_SERVICE,
        ResourceKind.SCHEDULE,
        ResourceKind.JOB,
    }
)

__all__ = ["COMPUTE_KINDS", "STORAGE_KINDS", "ResourceKind"]
