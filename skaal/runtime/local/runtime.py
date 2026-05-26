"""`LocalRuntime` — the in-process executor for a `BoundPlan`."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, cast

from skaal._optional import SkaalExtra, optional_import
from skaal.resources import BoundPlan, BoundResource, ResourceKind
from skaal.runtime._registry import get_runtime_target
from skaal.runtime._wiring import (
    RuntimeResourceIndex,
    resolve_local_resource,
    resource_index_for_app,
)
from skaal.runtime.local._starlette_types import (
    ASGIApp,
    HttpEndpoint,
    StarletteApplicationsModule,
    StarletteRoutingModule,
)
from skaal.runtime.local.dispatch import dispatch_for

if TYPE_CHECKING:
    from skaal.app import App


StartupHook = Callable[[], Awaitable[None]]
ShutdownHook = Callable[[], Awaitable[None]]
JobPayload = dict[str, object]
ScheduleCallable = Callable[..., Awaitable[object]]
StreamCallable = Callable[..., AsyncIterator[object]]
ScheduleEntry = tuple[BoundResource, ScheduleCallable]


class _UvicornModule(Protocol):
    def run(self, app: ASGIApp, *, host: str, port: int, log_level: str) -> None: ...


def _uvicorn() -> _UvicornModule:
    return cast(
        _UvicornModule,
        optional_import("uvicorn", extra=SkaalExtra.SERVE, feature="`skaal run`"),
    )


@dataclass(frozen=True)
class _Route:
    method: str
    path: str
    endpoint: HttpEndpoint


@dataclass(frozen=True)
class _Mount:
    path: str
    app: ASGIApp


@dataclass
class RuntimeState:
    """Typed adapter-side registries the runtime carries."""

    relational_backends: dict[str, object] = field(default_factory=dict[str, object])
    job_queues: dict[str, asyncio.Queue[JobPayload]] = field(
        default_factory=dict[str, asyncio.Queue[JobPayload]]
    )
    schedules: list[ScheduleEntry] = field(default_factory=list[ScheduleEntry])
    scheduler_started: bool = False
    scheduler: object | None = None
    invokables: dict[str, ScheduleCallable] = field(default_factory=dict[str, ScheduleCallable])
    invokable_streams: dict[str, StreamCallable] = field(default_factory=dict[str, StreamCallable])


@dataclass
class LocalRuntime:
    """An in-process runtime built from a `BoundPlan`."""

    bound: BoundPlan
    app: App
    routes: list[_Route] = field(default_factory=list[_Route])
    mounts: list[_Mount] = field(default_factory=list[_Mount])
    startup_hooks: list[StartupHook] = field(default_factory=list[StartupHook])
    shutdown_hooks: list[ShutdownHook] = field(default_factory=list[ShutdownHook])
    state: RuntimeState = field(default_factory=RuntimeState)

    @classmethod
    def from_bound_plan(cls, bound: BoundPlan, app: App) -> LocalRuntime:
        runtime: LocalRuntime = cls(bound=bound, app=app)
        resource_index: RuntimeResourceIndex = resource_index_for_app(app)
        local_target = get_runtime_target("local")
        for resource in bound.resources:
            kind = resource.resource.kind
            resource_id = resource.resource.id
            if kind is ResourceKind.STORE:
                local_target.store_adapter()(
                    runtime, resource, resource_index.resolve_store(resource_id)
                )
                continue
            if kind is ResourceKind.BLOB:
                local_target.blob_adapter()(
                    runtime, resource, resource_index.resolve_blob(resource_id)
                )
                continue
            if kind is ResourceKind.RELATIONAL:
                local_target.relational_adapter()(
                    runtime, resource, resource_index.resolve_relational(resource_id)
                )
                continue
            if kind is ResourceKind.CHANNEL:
                local_target.channel_adapter()(
                    runtime, resource, resource_index.resolve_channel(resource_id)
                )
                continue

            target: object | None = runtime._resolve(resource, resource_index)
            adapter = dispatch_for(kind)
            adapter(runtime, resource, target)
        return runtime

    def add_route(
        self,
        path: str,
        endpoint: HttpEndpoint,
        *,
        method: str = "POST",
    ) -> None:
        self.routes.append(_Route(method=method.upper(), path=path, endpoint=endpoint))

    def add_mount(self, path: str, asgi_app: ASGIApp) -> None:
        self.mounts.append(_Mount(path=path, app=asgi_app))

    def add_startup_hook(self, hook: StartupHook) -> None:
        self.startup_hooks.append(hook)

    def add_shutdown_hook(self, hook: ShutdownHook) -> None:
        self.shutdown_hooks.append(hook)

    def build_asgi(self) -> ASGIApp:
        applications_mod = cast(
            StarletteApplicationsModule,
            optional_import(
                "starlette.applications",
                extra=SkaalExtra.SERVE,
                feature="local runtime",
            ),
        )
        routing_mod = cast(
            StarletteRoutingModule,
            optional_import(
                "starlette.routing",
                extra=SkaalExtra.SERVE,
                feature="local runtime",
            ),
        )
        Starlette = applications_mod.Starlette
        Route = routing_mod.Route
        Mount = routing_mod.Mount

        runtime: LocalRuntime = self

        @asynccontextmanager
        async def _lifespan(_: object) -> AsyncGenerator[None, None]:
            runtime.app._bind_runtime(runtime)
            try:
                for startup in runtime.startup_hooks:
                    await startup()
                try:
                    yield
                finally:
                    for shutdown in reversed(runtime.shutdown_hooks):
                        await shutdown()
            finally:
                runtime.app._unbind_runtime(runtime)

        routes: list[object] = [Route(r.path, r.endpoint, methods=[r.method]) for r in self.routes]
        routes.extend(Mount(m.path, app=m.app) for m in self.mounts)
        return Starlette(routes=routes, lifespan=_lifespan)

    async def invoke(self, function_name: str, kwargs: dict[str, object]) -> object:
        fn: ScheduleCallable | None = self.state.invokables.get(function_name)
        if fn is None:
            raise KeyError(f"No invokable function named {function_name!r}")
        return await fn(**kwargs)

    def invoke_stream(
        self,
        function_name: str,
        kwargs: dict[str, object],
    ) -> AsyncIterator[object]:
        fn: StreamCallable | None = self.state.invokable_streams.get(function_name)
        if fn is None:
            raise KeyError(f"No invokable stream named {function_name!r}")
        return fn(**kwargs)

    async def shutdown(self) -> None:
        for hook in reversed(self.shutdown_hooks):
            await hook()

    def serve(self, host: str = "127.0.0.1", port: int = 8000) -> None:
        asgi: ASGIApp = self.build_asgi()
        _uvicorn().run(asgi, host=host, port=port, log_level="info")

    def _resolve(self, resource: BoundResource, index: RuntimeResourceIndex) -> object | None:
        if resource.resource.kind.value == "asgi_service":
            return self.app
        if resource.resource.kind.value == "secret":
            return None

        return resolve_local_resource(resource, index)


def serve(
    bound: BoundPlan,
    app: App,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> None:
    LocalRuntime.from_bound_plan(bound, app).serve(host=host, port=port)


__all__ = ["LocalRuntime", "RuntimeState", "serve"]
