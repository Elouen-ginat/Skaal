"""Adapter for `JOB` resources."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Protocol, cast

from skaal._optional import SkaalExtra, optional_import
from skaal.runtime.local._starlette_types import (
    HttpEndpoint,
    JSONResponseFactory,
    RequestLike,
    ResponseLike,
    StarletteResponseModule,
)

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


class _JobCallable(Protocol):
    async def __call__(self, **kwargs: object) -> object: ...


def register(runtime: LocalRuntime, bound: BoundResource, target: object | None) -> None:
    if target is None:
        return
    if bound.backend != "asyncio":
        from skaal.errors import RuntimeAdapterMissing

        raise RuntimeAdapterMissing(f"job/{bound.backend}")
    if not callable(target):
        raise TypeError(f"Expected callable job target for {bound.resource.id!r}.")

    responses_mod = cast(
        StarletteResponseModule,
        optional_import(
            "starlette.responses",
            extra=SkaalExtra.SERVE,
            feature="local runtime",
        ),
    )
    json_response: JSONResponseFactory = responses_mod.JSONResponse

    bare: str = bound.resource.source.bare_name
    queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()
    runtime.state.job_queues[bare] = queue
    worker_task: asyncio.Task[None] | None = None
    job_target = cast(_JobCallable, target)

    async def _worker() -> None:
        while True:
            payload = await queue.get()
            try:
                await job_target(**payload)
            except Exception:
                pass
            finally:
                queue.task_done()

    async def _startup() -> None:
        nonlocal worker_task
        worker_task = asyncio.create_task(_worker(), name=f"skaal-job-{bare}")

    async def _shutdown() -> None:
        if worker_task is not None:
            worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await worker_task

    async def endpoint(request: RequestLike) -> ResponseLike:
        payload_obj: object
        try:
            payload_obj = cast(object, await request.json())
        except Exception:
            payload_obj = {}
        await queue.put(_coerce_payload(payload_obj))
        return json_response({"enqueued": bare})

    typed_endpoint: HttpEndpoint = endpoint
    runtime.add_route(f"/_jobs/{bare}/enqueue", typed_endpoint, method="POST")
    runtime.add_startup_hook(_startup)
    runtime.add_shutdown_hook(_shutdown)


def _coerce_payload(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        raw = cast(dict[object, object], value)
        if all(isinstance(key, str) for key in raw):
            return cast(dict[str, object], raw)
    return {"value": value}
