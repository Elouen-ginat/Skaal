"""Helpers for surfacing permission-inference fallback warnings in the CLI."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Mapping
from typing import Any, cast

from skaal.permissions.infer import infer_permissions
from skaal.resources import COMPUTE_KINDS


def permission_warnings_by_resource(skaal_app: object) -> dict[str, tuple[str, ...]]:
    """Return any inference warnings keyed by compute resource id."""
    collect_all = getattr(skaal_app, "_collect_all", None)
    if not callable(collect_all):
        return {}
    collected = collect_all()
    if not isinstance(collected, Mapping):
        return {}

    warnings_by_resource: dict[str, tuple[str, ...]] = {}
    collected_map = cast(Mapping[object, object], collected)
    for candidate in collected_map.values():
        resource = cast(object, candidate)
        inferred = getattr(resource, "__skaal_inferred__", None)
        resource_id = getattr(inferred, "id", None)
        if not isinstance(resource_id, str):
            continue
        if getattr(inferred, "kind", None) not in COMPUTE_KINDS:
            continue
        if not callable(resource):
            continue

        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always")
            infer_permissions(cast(Callable[..., Any], resource))

        messages = tuple(
            dict.fromkeys(str(warning.message) for warning in captured if str(warning.message))
        )
        if messages:
            warnings_by_resource[resource_id] = messages

    return dict(sorted(warnings_by_resource.items()))


def permission_warnings_for_resource(skaal_app: object, resource_id: str) -> tuple[str, ...]:
    """Return inference warnings for one resource id, if any."""
    return permission_warnings_by_resource(skaal_app).get(resource_id, ())


__all__ = ["permission_warnings_by_resource", "permission_warnings_for_resource"]
