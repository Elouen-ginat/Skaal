"""Cloud Run dispatch — Starlette ASGI app routes events by URL.

The rendered `gcp/handler.py` is a 3-line shim that imports `app` from this
module; every routing decision lives here so it can be unit-tested in
`tests/runtime/` and shipped via `pip install -U skaal` without rebuilding the
Cloud Run image.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
from functools import cache
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from skaal.app import App
from skaal.runtime._env import HandlerEnv
from skaal.runtime.gcp.bootstrap import wire_app_from_environment
from skaal.runtime.models import RuntimeBindingManifest

_LOG = logging.getLogger("skaal.cloudrun")


@cache
def _settings() -> HandlerEnv:
    settings = HandlerEnv()
    _LOG.setLevel(settings.log_level)
    return settings


@cache
def _app() -> App:
    settings = _settings()
    if ":" not in settings.app_target:
        raise RuntimeError(
            f"SKAAL_APP_TARGET={settings.app_target!r} is not a `module:attribute` reference"
        )
    module_path, attr = settings.app_target.split(":", 1)
    app: App = getattr(importlib.import_module(module_path), attr)
    _warm_up(app, settings)
    return app


def _warm_up(app: App, settings: HandlerEnv) -> None:
    if settings.runtime_wire:
        manifest_path = Path(settings.app_root) / "runtime_bindings.json"
        if not manifest_path.exists():
            manifest_path = Path("runtime_bindings.json")
        manifest = RuntimeBindingManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
        wire_app_from_environment(app, manifest=manifest)
    else:
        _LOG.warning("skaal.cloudrun boot: runtime wiring disabled (set SKAAL_RUNTIME_WIRE=1)")
    _LOG.info(
        "skaal.cloudrun boot: app=%r env=%s target=%s fingerprint=%s",
        getattr(app, "name", "?"),
        settings.env,
        settings.target,
        settings.fingerprint,
    )


def _resolve_callable(app: App, bare_name: str) -> Any:
    for registry in (
        getattr(app, "_functions", {}),
        getattr(app, "_jobs", {}),
        getattr(app, "_schedules", {}),
    ):
        if bare_name in registry:
            return registry[bare_name]
    raise RuntimeError(f"bare_name={bare_name!r} did not resolve to a callable on {app!r}")


async def _invoke(app: App, bare_name: str, payload: dict[str, Any]) -> Any:
    fn = _resolve_callable(app, bare_name)
    inner = getattr(fn, "__wrapped__", fn)
    if asyncio.iscoroutinefunction(inner):
        return await fn(**payload)
    return fn(**payload)


async def _handle(request: Request) -> JSONResponse:
    try:
        raw = await request.body()
        payload = json.loads(raw) if raw else {}
        if not isinstance(payload, dict):
            payload = {"payload": payload}
    except json.JSONDecodeError:
        payload = {}
    result = await _invoke(_app(), _settings().bare_name, payload)
    return JSONResponse({"result": result})


async def _health(_request: Request) -> JSONResponse:
    settings = _settings()
    return JSONResponse({"ok": True, "resource_id": settings.resource_id, "kind": settings.kind})


def build_app() -> Starlette:
    settings = _settings()
    routes: list[Any] = [
        Route(f"/_skaal/fn/{settings.bare_name}", _handle, methods=["POST"]),
        Route(f"/_skaal/schedule/{settings.bare_name}", _handle, methods=["POST"]),
        Route(f"/_skaal/job/{settings.bare_name}", _handle, methods=["POST"]),
        Route("/_skaal/health", _health, methods=["GET"]),
    ]
    if settings.kind == "asgi_service":
        for path, asgi_app in (getattr(_app(), "_asgi_path_mounts", {}) or {}).items():
            routes.append(Mount(path, app=asgi_app))
    return Starlette(routes=routes)


# Warm `_app()` so cold-start work happens during container init, then mount routes.
app = build_app()


__all__ = ["app", "build_app"]
