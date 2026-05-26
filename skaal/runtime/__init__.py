"""Runtime entry points for local execution and cold-start bootstrap wiring.

`LocalRuntime` assembles a bound plan in-process for `skaal run`. The
target packages (`skaal.runtime.aws`, `skaal.runtime.gcp`) wire the same
live app objects from a `RuntimeBindingManifest` during cloud cold start.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from skaal.runtime.local import LocalRuntime, serve

__all__ = ["LocalRuntime", "serve"]


def __getattr__(name: str) -> Any:
    if name in {"LocalRuntime", "serve"}:
        from skaal.runtime.local import LocalRuntime, serve

        exports: dict[str, Any] = {"LocalRuntime": LocalRuntime, "serve": serve}
        return exports[name]
    raise AttributeError(name)
