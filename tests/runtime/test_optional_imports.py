"""Regression tests for optional local-runtime imports."""

from __future__ import annotations

import builtins
import importlib
import sys

import pytest

import skaal
from skaal import App
from skaal.errors import MissingExtraError
from skaal.resources import Environment, LockFile, Target


def test_local_runtime_defers_starlette_until_serve_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name.startswith("starlette"):
            raise ImportError(f"blocked: {name}")
        return real_import(name, *args, **kwargs)

    removed = {
        name: module
        for name, module in list(sys.modules.items())
        if name.startswith(("skaal.runtime", "starlette"))
    }
    for name in removed:
        sys.modules.pop(name, None)
    skaal.__dict__.pop("runtime", None)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    try:
        runtime_module = importlib.import_module("skaal.runtime")
        local_runtime = runtime_module.LocalRuntime

        app = App("svc")

        @app.expose()
        async def greet(name: str) -> dict[str, str]:
            return {"hello": name}

        env = Environment(name="local", target=Target.LOCAL)
        bound = app.plan(env, lock=LockFile())

        with pytest.raises(MissingExtraError, match=r"skaal\[serve\]"):
            local_runtime.from_bound_plan(bound, app)
    finally:
        for name in list(sys.modules):
            if name.startswith("skaal.runtime"):
                sys.modules.pop(name, None)
        sys.modules.update(removed)
