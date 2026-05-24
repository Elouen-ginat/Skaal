"""Binding-layer environment access.

ADR 043 §4 moved every environment definition into Python — the
`Environment` model is instantiated via `App.env(name, ...)` next to the
`App`. The TOML-backed loaders that used to live here are gone; this
module survives only as the binding-layer entry point for the cached
process-wide `SkaalSettings`.
"""

from __future__ import annotations

from skaal.settings import SkaalSettings, load_settings


def load_environments() -> SkaalSettings:
    """Return the cached `SkaalSettings`."""
    return load_settings()


__all__ = ["load_environments"]
