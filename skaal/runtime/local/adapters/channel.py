"""Adapter for `CHANNEL` resources."""

from __future__ import annotations

from typing import TYPE_CHECKING

from skaal.errors import RuntimeAdapterMissing
from skaal.runtime._registry import get_runtime_target
from skaal.runtime._types import RuntimeChannelWireTarget

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


def register(
    runtime: LocalRuntime, bound: BoundResource, target: RuntimeChannelWireTarget | None
) -> None:
    if target is None or bound.external:
        return
    local_target = get_runtime_target("local")
    if not local_target.has_backend_factory(bound.resource.kind, bound.backend):
        raise RuntimeAdapterMissing(f"channel/{bound.backend}")

    backend = local_target.build_channel_backend_from_planned_resource(
        backend_name=bound.backend,
        target=target,
        planned_resource=bound,
    )
    target.wire(backend, backend_name=bound.backend)

    async def _startup() -> None:
        connect = getattr(backend, "connect", None)
        if connect is not None:
            await connect()

    async def _shutdown() -> None:
        close = getattr(backend, "close", None)
        if close is not None:
            await close()

    runtime.add_startup_hook(_startup)
    runtime.add_shutdown_hook(_shutdown)
