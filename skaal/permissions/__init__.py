from __future__ import annotations

from typing import TYPE_CHECKING

from skaal.permissions.verbs import Permission, PermissionSet, PermissionVerb

__all__ = ["Permission", "PermissionSet", "PermissionVerb", "infer_permissions"]

if TYPE_CHECKING:
    from skaal.permissions.infer import infer_permissions as infer_permissions


def __getattr__(name: str):
    if name != "infer_permissions":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from skaal.permissions.infer import infer_permissions

    return infer_permissions
