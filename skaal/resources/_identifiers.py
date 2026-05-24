"""Normalisers used by typed-id fields across `skaal.resources`.

Both functions live here (rather than next to one model) so every pydantic
`BeforeValidator` can import them without creating a cycle through the
backends / decorators packages.

See ADR 043 §3.6 for the typed-id convention.
"""

from __future__ import annotations

from typing import Any


def _normalize_target_to_id(value: Any) -> str:
    """Resolve a class / callable / id string to the canonical resource id.

    Accepts a resource class (subclass of `Store` / `Relational` /
    `BlobStore` / `Channel`), a `@app.function` callable wrapper, or the
    canonical ``<module>:<qualname>`` id string. Returns the id string
    unchanged when already a string.
    """
    if isinstance(value, str):
        return value
    # `Resource` is re-exported from `skaal.resources` as an alias for
    # `BlueprintResource`; importing the underlying class avoids a cycle
    # through the package `__init__`.
    from skaal.inference.model import BlueprintResource

    if isinstance(value, type) or callable(value):
        return BlueprintResource.id_for(value)
    raise TypeError(
        f"Expected a resource class, @app.function callable, or id string; got {value!r}."
    )


def _normalize_backend_to_name(value: Any) -> str:
    """Resolve a `Backend` token class or its name string to the registered name."""
    if isinstance(value, str):
        return value
    from skaal.backends._base import Backend

    if isinstance(value, type) and issubclass(value, Backend):
        return value.name
    raise TypeError(f"Expected a `Backend` token class or backend-name string; got {value!r}.")
