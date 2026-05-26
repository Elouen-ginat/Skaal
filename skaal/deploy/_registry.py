"""Deploy-target registry.

Each `skaal.deploy.<target>` package constructs a `DeployTarget` instance
and calls `register_target(...)` at import time. The `program` driver
looks up the right target via `get_target(env.target)`.

The registry lives in module-level state because `Environment.target` is
a fixed enum and there is exactly one canonical target per enum value
inside a given Python interpreter. Tests that need a custom target
should register it (re-registration silently overwrites) and reset via
`_reset_for_tests()` to clean up.
"""

from __future__ import annotations

from collections.abc import Mapping
from threading import Lock
from typing import TYPE_CHECKING

from skaal._optional import SkaalExtra
from skaal.errors import SkaalDeployError

if TYPE_CHECKING:
    from skaal.deploy._protocol import DeployTarget
    from skaal.resources import Target


_TARGETS: dict[Target, DeployTarget] = {}
_LOCK = Lock()


def register_target(target: DeployTarget) -> None:
    """Register a deploy target. Re-registration overwrites silently.

    Idempotency matters because target modules are typically imported
    once per process, but tests may import them through multiple paths
    (e.g. via `skaal.deploy` re-exports). A silent overwrite keeps
    that case painless; the singleton invariant is preserved by the
    fact that `target` is keyed by the `Target` enum.
    """
    with _LOCK:
        _TARGETS[target.target] = target


def get_target(target: Target) -> DeployTarget:
    """Return the registered target for `target` or raise.

    Triggers lazy plugin discovery on first call so external libs that
    declare a target via the ``skaal.plugins`` entry-point group have a
    chance to register themselves before the lookup decides "no such
    target". On cache miss the matching built-in `skaal.deploy.<target>`
    package is imported (which registers itself at module top level), so
    callers do not have to do that themselves.

    Raises:
        SkaalDeployError: If no target has been registered for `target`.
    """
    _ensure_plugins_loaded()
    deploy_target = _TARGETS.get(target)
    if deploy_target is None:
        import contextlib
        import importlib

        with contextlib.suppress(ImportError):
            importlib.import_module(f"skaal.deploy.{target.value}")
        deploy_target = _TARGETS.get(target)
    if deploy_target is None:
        registered = ", ".join(sorted(t.value for t in _TARGETS)) or "(none)"
        raise SkaalDeployError(
            f"No deploy target registered for {target.value!r}. "
            f"Registered targets: {registered}. Install the extras for the "
            f"target (e.g. `skaal[{_deploy_extra_for_target(target).value}]`) or register the target via a plugin."
        )
    return deploy_target


def registered_targets() -> Mapping[Target, DeployTarget]:
    """Return a snapshot of every currently-registered target."""
    _ensure_plugins_loaded()
    with _LOCK:
        return dict(_TARGETS)


def _ensure_plugins_loaded() -> None:
    """Trigger lazy plugin discovery on first lookup.

    Deferred import avoids a module-load cycle: `skaal.plugins` imports
    `register_target` from this module, and this module asks
    `skaal.plugins` to load.
    """
    from skaal.plugins import load_plugins

    load_plugins()


def _reset_for_tests() -> None:
    """Clear the registry — exclusively for use by the test suite."""
    with _LOCK:
        _TARGETS.clear()


def _deploy_extra_for_target(target: Target) -> SkaalExtra:
    """Return the install bundle that enables deploys for `target`."""
    if target.value == "aws":
        return SkaalExtra.AWS_DEPLOY
    if target.value == "gcp":
        return SkaalExtra.GCP_DEPLOY
    return SkaalExtra.DEPLOY


__all__ = [
    "get_target",
    "register_target",
    "registered_targets",
]
