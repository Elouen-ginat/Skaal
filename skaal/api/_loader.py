"""App-loading value types and helpers shared by every command surface.

This module is the boundary that owns `AppSpec`, `LoadedPlan`, and the
`load_app` / `load_plan` walk. It deliberately avoids importing
`skaal.app`, `skaal.resources`, or `skaal.deploy` at module top level so
the heavier `skaal.deploy` package can re-export `AppSpec` without
creating a circular import.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypeAlias

from skaal.settings import get_settings

if TYPE_CHECKING:
    from skaal.app import App
    from skaal.resources import BoundPlan, Environment

AppRef: TypeAlias = "App | str"


@dataclass(frozen=True)
class AppSpec:
    """Parsed ``module:attribute`` reference to a Skaal `App` instance.

    Parsing happens once at the boundary (CLI verb or programmatic call
    site); downstream code reads the typed attributes rather than
    re-splitting the raw string.
    """

    module: str
    attribute: str

    @classmethod
    def parse(cls, raw: str) -> AppSpec:
        """Parse a ``module:attribute`` string.

        Raises:
            ValueError: If the input is not a ``module:attribute`` form.
        """
        if ":" not in raw:
            raise ValueError(
                f"`{raw}` is not a `module:attribute` reference. Example: `examples.todo_api:app`."
            )
        module, attribute = raw.split(":", 1)
        return cls(module=module, attribute=attribute)

    @classmethod
    def for_app(cls, app: App, *, attribute: str = "app") -> AppSpec:
        """Best-effort `AppSpec` for an already-instantiated `App`."""
        module = getattr(type(app), "__module__", "__main__") or "__main__"
        return cls(module=module, attribute=attribute)

    @property
    def reference(self) -> str:
        """The canonical ``module:attribute`` form."""
        return f"{self.module}:{self.attribute}"

    @property
    def top_package(self) -> str:
        """First dotted segment of `module`."""
        return self.module.partition(".")[0]


@dataclass(frozen=True)
class LoadedPlan:
    """The bound plan plus the environment it was bound against."""

    bound: BoundPlan
    env: Environment


def resolve_app_spec(target: str | AppSpec | None) -> AppSpec:
    """Resolve an explicit or configured app target into `AppSpec`."""
    if isinstance(target, AppSpec):
        return target
    return AppSpec.parse(get_settings().resolve_app(target))


def load_app(target: str | AppSpec | None) -> App:
    """Resolve a ``module:attribute`` reference to a live `App` instance.

    The validated boundary: callers downstream can rely on the return
    type being `App` without re-checking.

    Raises:
        ValueError: If the module / attribute is missing or the resolved
            object is not a Skaal `App`.
    """
    from skaal.app import App as _App

    spec = resolve_app_spec(target)
    try:
        module = importlib.import_module(spec.module)
    except ImportError as exc:
        raise ValueError(f"Cannot import module `{spec.module}`: {exc}") from exc
    if not hasattr(module, spec.attribute):
        raise ValueError(f"Module `{spec.module}` has no attribute `{spec.attribute}`.")
    resolved = getattr(module, spec.attribute)
    if not isinstance(resolved, _App):
        raise ValueError(
            f"`{spec.reference}` resolved to `{type(resolved).__name__}`, not a Skaal `App`."
        )
    return resolved


def resolve_app(target: AppRef | AppSpec | None) -> App:
    """Resolve `target` to a live `App`, accepting any input form."""
    from skaal.app import App as _App

    if isinstance(target, _App):
        return target
    return load_app(target)


def resolve_app_with_spec(target: AppRef | AppSpec | None) -> tuple[AppSpec, App]:
    """Resolve `target` to both its `AppSpec` and the live `App`."""
    from skaal.app import App as _App

    if isinstance(target, _App):
        return AppSpec.for_app(target), target
    spec = resolve_app_spec(target)
    return spec, load_app(spec)


def load_plan(
    skaal_app: App,
    env_name: str | None,
    *,
    lock_path: Path | None = None,
    fallback_env: str = "local",
) -> LoadedPlan:
    """Walk ``blueprint → app.envs[name] → LockFile.load → plan`` once."""
    from skaal.binding import LockFile

    settings = get_settings()
    env = _resolve_environment(skaal_app, settings.resolve_env(env_name, fallback=fallback_env))
    lock = LockFile.load(settings.resolve_lock(lock_path))
    return LoadedPlan(bound=skaal_app.plan(env, lock=lock), env=env)


def _resolve_environment(skaal_app: App, env_name: str) -> Environment:
    """Resolve `env_name` against `app.envs`, with a `local` fallback."""
    from skaal.errors import SkaalConfigError
    from skaal.resources import Environment as _Environment
    from skaal.resources import Target

    if env_name in skaal_app.envs:
        return skaal_app.envs[env_name]
    if env_name == "local":
        return _Environment(name="local", target=Target.LOCAL)
    valid = ", ".join(sorted(skaal_app.envs)) or "(none)"
    raise SkaalConfigError(
        f"environment {env_name!r} not declared on app {skaal_app.name!r}. "
        f"Defined: {valid}. Declare it with app.env({env_name!r}, target=..., ...)."
    )
