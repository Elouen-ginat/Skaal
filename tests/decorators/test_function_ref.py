"""Tests for the `FunctionRef[P, R]` typed return (ADR 032 §4.7)."""

from __future__ import annotations

import inspect
from typing import cast

from skaal import App, FunctionRef
from skaal.inference.model import (
    BlueprintResource,
    Overrides,
    ResourceKind,
    SourceLocation,
)


async def _example(x: int, y: str = "ok") -> str:
    return f"{x}-{y}"


def _inferred_id(target: object) -> str:
    inferred = getattr(target, "__skaal_inferred__")
    return cast(str, inferred.id)


def _build_ref(*, overrides: Overrides | None = None) -> FunctionRef[..., str]:
    overrides = overrides or Overrides()
    inferred = BlueprintResource(
        id="m:_example",
        kind=ResourceKind.FUNCTION,
        source=SourceLocation.from_object(_example),
        overrides=overrides,
    )
    return FunctionRef(_example, id="m:_example", overrides=overrides, inferred=inferred)


def test_function_ref_is_callable_and_forwards_to_wrapped() -> None:
    ref = _build_ref()
    assert callable(ref)
    assert ref.__wrapped__ is _example


def test_function_ref_forwards_name_via_getattr() -> None:
    # `__module__` and `__qualname__` resolve through the class hierarchy and
    # cannot be transparently forwarded without a metaclass. `__name__` is
    # not a class attribute on `FunctionRef`, so the `__getattr__` fallback
    # forwards it correctly — that is the contract the inference walker
    # depends on (it reads `__name__` for resource IDs).
    ref = _build_ref()
    assert ref.__name__ == "_example"


def test_function_ref_signature_proxy() -> None:
    ref = _build_ref()
    sig = inspect.signature(ref)
    assert list(sig.parameters.keys()) == ["x", "y"]


def test_function_ref_carries_id_and_overrides() -> None:
    ref = _build_ref(overrides=Overrides(backend="redis"))
    assert ref.id == "m:_example"
    assert ref.overrides.backend == "redis"


def test_function_ref_exposes_inferred_resource() -> None:
    ref = _build_ref(overrides=Overrides(backend="redis"))
    assert ref.__skaal_inferred__.kind == ResourceKind.FUNCTION
    assert ref.__skaal_inferred__.overrides.backend == "redis"


def test_app_expose_carries_named_identity_override() -> None:
    app = App("svc")

    @app.expose(identity="user_api")
    async def login() -> dict[str, str]:
        return {"status": "ok"}

    assert login.overrides.identity == "user_api"
    assert login.__skaal_inferred__.overrides.identity == "user_api"


def test_app_expose_normalizes_callable_identity_override() -> None:
    app = App("svc")

    @app.expose()
    async def login() -> dict[str, str]:
        return {"status": "ok"}

    @app.expose(identity=login)
    async def logout() -> dict[str, str]:
        return {"status": "ok"}

    assert logout.overrides.identity == _inferred_id(login)
    assert logout.__skaal_inferred__.overrides.identity == _inferred_id(login)
