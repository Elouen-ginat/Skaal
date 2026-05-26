"""Typed runtime target protocols used by indexing and binding helpers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, TypeAlias


class RuntimeBackendWireTarget(Protocol):
    """Class-like runtime target wired through `target.wire(backend)`."""

    __name__: str

    def wire(self, backend: object) -> None: ...


class RuntimeChannelWireTarget(Protocol):
    """Channel instance wired through `target.wire(backend, backend_name=...)`."""

    def wire(self, backend: object, *, backend_name: str | None = None) -> None: ...


RuntimeRelationalTarget: TypeAlias = type[object]
RuntimeInvokableTarget: TypeAlias = Callable[..., object]
RuntimeBindingTarget: TypeAlias = (
    RuntimeBackendWireTarget | RuntimeChannelWireTarget | RuntimeRelationalTarget
)
LocalRuntimeTarget: TypeAlias = RuntimeBindingTarget | RuntimeInvokableTarget


__all__ = [
    "LocalRuntimeTarget",
    "RuntimeBackendWireTarget",
    "RuntimeBindingTarget",
    "RuntimeChannelWireTarget",
    "RuntimeInvokableTarget",
    "RuntimeRelationalTarget",
]
