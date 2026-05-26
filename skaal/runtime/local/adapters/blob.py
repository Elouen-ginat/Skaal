"""Adapter for `BLOB` resources."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skaal.errors import RuntimeAdapterMissing
from skaal.runtime._registry import get_runtime_target
from skaal.runtime._types import RuntimeBackendWireTarget

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


def register(
    runtime: LocalRuntime, bound: BoundResource, target: RuntimeBackendWireTarget | None
) -> None:
    if target is None or bound.external:
        return

    local_target = get_runtime_target("local")
    if not local_target.has_backend_factory(bound.resource.kind, bound.backend):
        raise RuntimeAdapterMissing(f"blob/{bound.backend}")

    backend: Any = local_target.build_blob_backend_from_planned_resource(
        backend_name=bound.backend,
        target=target,
        planned_resource=bound,
    )
    target.wire(backend)
