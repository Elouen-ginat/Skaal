"""Typed Starlette-facing protocols for lazy local-runtime imports."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from starlette.requests import Request as RequestLike
    from starlette.responses import JSONResponse as ResponseLike
    from starlette.types import ASGIApp
else:
    AsgiScope = object
    AsgiReceive = Callable[[], Awaitable[object]]
    AsgiSend = Callable[[object], Awaitable[None]]

    class ASGIApp(Protocol):
        async def __call__(
            self,
            scope: AsgiScope,
            receive: AsgiReceive,
            send: AsgiSend,
        ) -> None: ...

    class RequestLike(Protocol):
        async def json(self) -> object: ...

    class ResponseLike(Protocol):
        pass


HttpEndpoint = Callable[[RequestLike], Awaitable[ResponseLike]]
LifespanHandler = Callable[[object], AbstractAsyncContextManager[None]]


class JSONResponseFactory(Protocol):
    def __call__(self, content: object, status_code: int = 200) -> ResponseLike: ...


class StarletteResponseModule(Protocol):
    JSONResponse: JSONResponseFactory


class RouteFactory(Protocol):
    def __call__(self, path: str, endpoint: HttpEndpoint, *, methods: Sequence[str]) -> object: ...


class MountFactory(Protocol):
    def __call__(self, path: str, *, app: ASGIApp) -> object: ...


class StarletteRoutingModule(Protocol):
    Route: RouteFactory
    Mount: MountFactory


class StarletteApplicationFactory(Protocol):
    def __call__(self, *, routes: Sequence[object], lifespan: LifespanHandler) -> ASGIApp: ...


class StarletteApplicationsModule(Protocol):
    Starlette: StarletteApplicationFactory


__all__ = [
    "ASGIApp",
    "HttpEndpoint",
    "JSONResponseFactory",
    "LifespanHandler",
    "RequestLike",
    "ResponseLike",
    "StarletteApplicationsModule",
    "StarletteResponseModule",
    "StarletteRoutingModule",
]
