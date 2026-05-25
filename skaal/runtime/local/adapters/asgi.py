"""Adapter that mounts user ASGI apps onto the Starlette router."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, cast

from skaal.runtime.local._starlette_types import ASGIApp

if TYPE_CHECKING:
    from skaal.resources import BoundResource


class _AsgiMountRuntime(Protocol):
    app: object

    def add_mount(self, path: str, asgi_app: ASGIApp) -> None: ...


def register(runtime: _AsgiMountRuntime, bound: BoundResource, target: object | None) -> None:
    del target

    app = runtime.app
    path: str = bound.resource.overrides.options.get("path", "/")

    mounts_obj: object = getattr(app, "_asgi_path_mounts", {})
    if not isinstance(mounts_obj, dict):
        return

    raw_mounts = cast(dict[object, object], mounts_obj)
    if not all(isinstance(mount_path, str) for mount_path in raw_mounts):
        raise TypeError("Mounted ASGI path map must use string paths.")

    mounts = cast(dict[str, object], raw_mounts)
    asgi_app = mounts.get(path)
    if asgi_app is None:
        return
    if not callable(asgi_app):
        raise TypeError(f"Mounted ASGI app for path {path!r} is not callable.")

    mounted_asgi_app: ASGIApp = cast(ASGIApp, asgi_app)
    runtime.add_mount(path, mounted_asgi_app)
