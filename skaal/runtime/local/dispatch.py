"""Per-kind adapter dispatch for the local runtime."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from skaal.resources import ResourceKind
from skaal.runtime._registry import get_runtime_target

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


AdapterFn = Callable[["LocalRuntime", "BoundResource", Any], None]


def dispatch_for(kind: ResourceKind) -> AdapterFn:
    return get_runtime_target("local").adapter_for(kind)


__all__ = ["dispatch_for"]
