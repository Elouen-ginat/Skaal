"""AWS Lambda dispatch — load the `App`, wire bindings, route events by payload shape.

The rendered `aws/handler.py` is a 3-line shim that imports `lambda_handler` from
this module; every dispatch decision lives here so it can be unit-tested in
`tests/runtime/` and shipped via `pip install -U skaal` without rebuilding the
deployment image.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
from functools import cache
from pathlib import Path
from typing import Any

from skaal.app import App
from skaal.runtime._env import HandlerEnv
from skaal.runtime.aws.bootstrap import wire_app_from_environment
from skaal.runtime.models import RuntimeBindingManifest

_LOG = logging.getLogger("skaal.lambda")
_ASGI_HANDLER: Any | None = None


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
        manifest_path = Path(settings.lambda_task_root) / "runtime_bindings.json"
        manifest = RuntimeBindingManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
        wire_app_from_environment(app, manifest=manifest)
    else:
        _LOG.warning("skaal.lambda boot: runtime wiring disabled (set SKAAL_RUNTIME_WIRE=1)")
    _LOG.info(
        "skaal.lambda boot: app=%r env=%s target=%s fingerprint=%s",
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


def _invoke(app: App, bare_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    fn = _resolve_callable(app, bare_name)
    inner = getattr(fn, "__wrapped__", fn)
    if asyncio.iscoroutinefunction(inner):
        result = asyncio.get_event_loop().run_until_complete(fn(**payload))
    else:
        result = fn(**payload)
    return {"statusCode": 200, "body": json.dumps({"result": result}, default=str)}


def _is_apigw_v2(event: Any) -> bool:
    return isinstance(event, dict) and event.get("version") == "2.0" and "requestContext" in event


def _is_eventbridge(event: Any) -> bool:
    return isinstance(event, dict) and "source" in event and "detail-type" in event


def _mounted_path(resource_id: str) -> str | None:
    marker = "mount("
    start = resource_id.rfind(marker)
    if start == -1:
        return None
    start += len(marker)
    end = resource_id.find(")", start)
    return resource_id[start:end] if end != -1 else None


def _resolve_asgi(app: App, resource_id: str) -> Any:
    mounts = getattr(app, "_asgi_path_mounts", {}) or {}
    path = _mounted_path(resource_id)
    if path and path in mounts:
        return mounts[path]
    if len(mounts) == 1:
        return next(iter(mounts.values()))
    raise RuntimeError(
        f"resource_id={resource_id!r} did not resolve to a mounted ASGI app on {app!r}"
    )


def lambda_handler(event: Any, context: Any) -> Any:
    """AWS Lambda entry point — routes by payload shape."""
    global _ASGI_HANDLER
    app = _app()
    settings = _settings()

    if settings.kind == "asgi_service" or _is_apigw_v2(event):
        if _ASGI_HANDLER is None:
            from mangum import Mangum

            _ASGI_HANDLER = Mangum(_resolve_asgi(app, settings.resource_id), lifespan="off")
        return _ASGI_HANDLER(event, context)

    if _is_eventbridge(event):
        return _invoke(app, settings.bare_name, {})

    if isinstance(event, dict) and "Records" in event:
        responses: list[Any] = []
        for record in event["Records"]:
            body = record.get("body", "{}")
            try:
                payload = json.loads(body) if isinstance(body, str) else dict(body)
            except json.JSONDecodeError:
                payload = {"body": body}
            responses.append(_invoke(app, settings.bare_name, payload))
        return {"batchItemFailures": [], "responses": responses}

    payload = event if isinstance(event, dict) else {"payload": event}
    return _invoke(app, settings.bare_name, payload)


# Pay app-import and warm-up costs during Lambda init, not on first invocation.
_app()


__all__ = ["lambda_handler"]
