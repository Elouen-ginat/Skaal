"""Adapter that exposes `@app.function` callables as HTTP routes."""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TYPE_CHECKING, Protocol, cast, runtime_checkable

from skaal._optional import SkaalExtra, optional_import
from skaal.runtime.local._starlette_types import (
    HttpEndpoint,
    JSONResponseFactory,
    RequestLike,
    ResponseLike,
    StarletteResponseModule,
)
from skaal.runtime.local.middleware import wrap_resilience
from skaal.types.compute import ResiliencePolicies

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


Handler = Callable[..., object]
AsyncHandler = Callable[..., Awaitable[object]]
StreamHandler = Callable[..., AsyncIterator[object]]


@runtime_checkable
class _ModelDumpable(Protocol):
    def model_dump(self, *, mode: str = "python") -> object: ...


def register(runtime: LocalRuntime, bound: BoundResource, target: object | None) -> None:
    if target is None:
        return
    if not callable(target):
        raise TypeError(f"Expected callable function target for {bound.resource.id!r}.")

    if bound.external:
        return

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
    qualified: str = f"{runtime.app.name}.{bare}" if runtime.app.name else bare

    handler_target: Handler = target
    underlying: object = getattr(handler_target, "__wrapped__", handler_target)
    if inspect.isasyncgenfunction(underlying):
        stream_handler: StreamHandler = cast(StreamHandler, underlying)
        runtime.state.invokable_streams[qualified] = stream_handler
        return

    policies: ResiliencePolicies = bound.resource.overrides.resilience or ResiliencePolicies()
    handler: AsyncHandler = _coerce_async(handler_target)
    wrapped: AsyncHandler = wrap_resilience(
        handler,
        retry=policies.retry,
        circuit_breaker=policies.circuit_breaker,
        rate_limit=policies.rate_limit,
        bulkhead=policies.bulkhead,
    )

    runtime.state.invokables[qualified] = wrapped

    path: str = f"/{bare}"

    async def endpoint(request: RequestLike) -> ResponseLike:
        payload_obj: object
        try:
            payload_obj = cast(object, await request.json())
        except Exception:
            payload_obj = {}
        payload = _coerce_payload(payload_obj)
        try:
            result = await wrapped(**payload)
        except Exception as exc:
            return json_response({"error": str(exc)}, status_code=500)
        return json_response({"result": _to_jsonable(result)})

    typed_endpoint: HttpEndpoint = endpoint
    runtime.add_route(path, typed_endpoint, method="POST")


def _coerce_async(fn: Handler) -> AsyncHandler:
    if inspect.iscoroutinefunction(fn):
        return cast(AsyncHandler, fn)

    wrapped_attr: object | None = getattr(fn, "__wrapped__", None)
    if wrapped_attr is not None and inspect.iscoroutinefunction(wrapped_attr):
        return cast(AsyncHandler, fn)

    async def _wrapper(*args: object, **kwargs: object) -> object:
        return fn(*args, **kwargs)

    return _wrapper


def _coerce_payload(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        raw = cast(dict[object, object], value)
        if all(isinstance(key, str) for key in raw):
            return cast(dict[str, object], raw)
    return {"value": value}


def _to_jsonable(value: object) -> object:
    if isinstance(value, _ModelDumpable):
        return value.model_dump(mode="json")
    return value
