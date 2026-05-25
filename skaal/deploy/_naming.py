"""Shared naming helpers for deploy-time artifacts and env-var keys."""

from __future__ import annotations

import hashlib

from skaal.resources import BoundResource


def resource_slug(resource: BoundResource) -> str:
    """Return a filesystem-safe slug for a bound resource.

    Lowercased and `[a-z0-9-]` only — underscores in the Python source name
    (e.g. `list_uploads`) collapse to hyphens. This satisfies the strictest
    cloud naming rules in one shape: Cloud Run service ids reject `_`, Cloud
    SQL instance ids reject `_`, Firestore database ids require `[a-z0-9-]`,
    Artifact Registry repository ids reject `_`. AWS resource names are
    case-insensitive and accept `-`, so a single normalised slug works for
    every target. `resource_slug_key(...)` flips `-` back to `_` for the
    upper-snake env-var key, so this rename doesn't change env-var shapes.
    """
    bare = resource.resource.source.bare_name or "resource"
    digest = hashlib.sha256(resource.resource.id.encode("utf-8")).hexdigest()[:8]
    safe = "".join(c if c.isalnum() or c == "-" else "-" for c in bare).lower()
    collapsed = "-".join(part for part in safe.split("-") if part) or "resource"
    return f"{collapsed}-{digest}"


def resource_slug_key(resource: BoundResource) -> str:
    """Return the upper-case env-var token derived from `resource_slug`."""
    return resource_slug(resource).replace("-", "_").upper()


__all__ = ["resource_slug", "resource_slug_key"]
