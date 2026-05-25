"""Binding-layer access to cached `SkaalSettings`.

ADR 043 §4 moved every environment definition into Python — the
`Environment` model is instantiated via `App.env(name, ...)` next to the
`App`. The TOML-backed environment loaders are gone; this module remains
only as a thin re-export of the process-wide settings entry point for
binding-adjacent code that still imports through `skaal.binding`.
"""

from __future__ import annotations

from skaal.settings import SkaalSettings, load_settings

__all__ = ["SkaalSettings", "load_settings"]
