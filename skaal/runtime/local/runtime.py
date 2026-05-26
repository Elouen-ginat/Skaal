"""`LocalRuntime` — the in-process executor for a `BoundPlan`."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, cast

from skaal._optional import SkaalExtra, optional_import
from skaal.errors import RuntimeResourceUnresolved
from skaal.resources import BoundPlan, BoundResource, Resource
from skaal.runtime.local._starlette_types import (
    ASGIApp,
    HttpEndpoint,
    StarletteApplicationsModule,
    StarletteRoutingModule,
)
from skaal.runtime.local.dispatch import dispatch_for

if TYPE_CHECKING:
    from skaal.app import App
    from skaal.module import Module


StartupHook = Callable[[], Awaitable[None]]
ShutdownHook = Callable[[], Awaitable[None]]
JobPayload = dict[str, object]
ScheduleCallable = Callable[..., Awaitable[object]]
StreamCallable = Callable[..., AsyncIterator[object]]
ScheduleEntry = tuple[BoundResource, ScheduleCallable]


class _UvicornModule(Protocol):
    def run(self, app: ASGIApp, *, host: str, port: int, log_level: str) -> None: ...


def _relational_backend_map() -> dict[str, object]:
    return {}


def _job_queue_map() -> dict[str, asyncio.Queue[JobPayload]]:
    return {}


def _schedule_list() -> list[ScheduleEntry]:
    return []


def _invokable_map() -> dict[str, ScheduleCallable]:
    return {}


def _invokable_stream_map() -> dict[str, StreamCallable]:
    return {}


def _route_list() -> list[_Route]:
    return []


def _mount_list() -> list[_Mount]:
    return []


def _startup_hook_list() -> list[StartupHook]:
    return []


def _shutdown_hook_list() -> list[ShutdownHook]:
    return []


def _uvicorn() -> _UvicornModule:
    return cast(
        _UvicornModule,
        optional_import("uvicorn", extra=SkaalExtra.SERVE, feature="`skaal run`"),
    )


def _iter_registered_objects(module: Module) -> list[object]:
    module._autodiscover_declarations()
    out: list[object] = []
    out.extend(module._storage.values())
    out.extend(module._functions.values())
    out.extend(module._jobs.values())
    out.extend(module._channels.values())
    out.extend(module._schedules.values())

    for submodule in module._submodules.values():
        out.extend(_iter_registered_objects(submodule))

    return out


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

    relational_backends: dict[str, object] = field(default_factory=_relational_backend_map)
    job_queues: dict[str, asyncio.Queue[JobPayload]] = field(default_factory=_job_queue_map)
    schedules: list[ScheduleEntry] = field(default_factory=_schedule_list)
    scheduler_started: bool = False
    scheduler: object | None = None
    invokables: dict[str, ScheduleCallable] = field(default_factory=_invokable_map)
    invokable_streams: dict[str, StreamCallable] = field(default_factory=_invokable_stream_map)


@dataclass
class LocalRuntime:
    """An in-process runtime built from a `BoundPlan`."""

    bound: BoundPlan
    app: App
    routes: list[_Route] = field(default_factory=_route_list)
    mounts: list[_Mount] = field(default_factory=_mount_list)
    startup_hooks: list[StartupHook] = field(default_factory=_startup_hook_list)
    shutdown_hooks: list[ShutdownHook] = field(default_factory=_shutdown_hook_list)
    state: RuntimeState = field(default_factory=RuntimeState)

    @classmethod
    def from_bound_plan(cls, bound: BoundPlan, app: App) -> LocalRuntime:
        runtime: LocalRuntime = cls(bound=bound, app=app)
        for resource in bound.resources:
            target: object | None = runtime._resolve(resource)
            adapter = dispatch_for(resource.resource.kind)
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

    def _resolve(self, resource: BoundResource) -> object | None:
        if resource.resource.kind.value == "asgi_service":
            return self.app
        if resource.resource.kind.value == "secret":
            return None

        for obj in _iter_registered_objects(self.app):
            inferred = getattr(obj, "__skaal_inferred__", None)
            if isinstance(inferred, Resource) and inferred.id == resource.resource.id:
                return obj

        raise RuntimeResourceUnresolved(resource.resource.id)


def serve(
    bound: BoundPlan,
    app: App,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> None:
    LocalRuntime.from_bound_plan(bound, app).serve(host=host, port=port)


__all__ = ["LocalRuntime", "RuntimeState", "serve"]
