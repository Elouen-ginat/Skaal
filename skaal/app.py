"""App — the central registry for a Skaal application."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, overload

from skaal.module import Module, ModuleExport

if TYPE_CHECKING:
    from skaal.binding import BoundPlan, Environment, LockFile
    from skaal.inference import Blueprint

F = TypeVar("F", bound=Callable[..., Any])


_ENV_SENTINEL: dict[str, Any] = {}


class App(Module):
    """Central registry for a Skaal application.

    `App` extends `Module` with HTTP mounting via `mount()`. Storage,
    expose, topic, schedule, job, and attach methods are inherited
    from `Module`. Deployment target and region are environment concerns
    declared through `app.env(...)` and consumed by the binding layer
    (ADR 028 §6.3); they
    are not declared in application code.

    Examples:

        app = App("my-service")

        @app.storage()
        class Profiles(Store[Profile]):
            pass

        @app.expose()
        async def predict(customer_id: str) -> float:
            ...
    """

    # ── Mounting (modules and ASGI apps) ───────────────────────────────────

    @overload
    def mount(self, target: Module, *, prefix: str) -> ModuleExport: ...

    @overload
    def mount(self, target: str, asgi_app: Any) -> None: ...

    def mount(
        self,
        target: Module | str,
        asgi_app: Any | None = None,
        *,
        prefix: str | None = None,
    ) -> ModuleExport | None:
        """Mount either a `Module` under a URL prefix or an ASGI app at a path.

        Two forms are supported (dispatched on the first arg's type):

        - ``app.mount(module, prefix="/api")`` — embed a `Module` and map
          its HTTP-serving functions under a URL prefix. Returns a
          `ModuleExport`.
        - ``app.mount("/api", asgi_app)`` — mount an ASGI application at
          a URL path (ADR 028 §6.4.1, ADR 032 §4.6). The inference layer
          emits one ``ASGI_SERVICE`` resource per path.

        WSGI users wrap their app with `starlette.middleware.wsgi.WSGIMiddleware`
        (or `asgiref.WSGIMiddleware`) at the call site:

            app.mount("/", WSGIMiddleware(dash_app.server))
        """
        if isinstance(target, str):
            if asgi_app is None:
                raise ValueError(
                    "app.mount(path, asgi_app) requires a non-None asgi_app; "
                    "pass the ASGI callable positionally as the second arg."
                )
            if not target.startswith("/"):
                raise ValueError(f"mount path must start with '/': {target!r}")
            if target == "/_skaal" or target.startswith("/_skaal/"):
                raise ValueError("The /_skaal prefix is reserved for Skaal runtime endpoints")
            if not hasattr(self, "_asgi_path_mounts"):
                self._asgi_path_mounts: dict[str, Any] = {}
            if target in self._asgi_path_mounts:
                raise ValueError(f"path already mounted: {target!r}")
            self._asgi_path_mounts[target] = asgi_app
            return None

        if prefix is None:
            raise TypeError("app.mount(module, prefix=...) requires the prefix keyword arg.")
        normalized = prefix if prefix.startswith("/") else f"/{prefix}"
        if normalized == "/_skaal" or normalized.startswith("/_skaal/"):
            raise ValueError("The /_skaal prefix is reserved for Skaal runtime endpoints")
        exports = self.use(target)
        ns = exports.namespace or target.name
        if not hasattr(self, "_mounts"):
            self._mounts: dict[str, str] = {}
        self._mounts[ns] = normalized
        return exports

    # ── Inference ──────────────────────────────────────────────────────────

    def blueprint(self) -> Blueprint:
        """Walk this app and return its `Blueprint`.

        The inference layer is the input to the binding layer (Phase 3, see
        ADR 028 §6.2); each call walks the live module graph, so adding a
        resource at runtime is reflected in the next `blueprint()` result.
        """
        from skaal.inference import blueprint as _blueprint

        return _blueprint(self)

    def plan(
        self,
        env: str | Environment = "local",
        *,
        lock_path: Path = Path("skaal.lock"),
        lock: LockFile | None = None,
    ) -> BoundPlan:
        """Return the deployment `BoundPlan` for this app.

        Args:
            env: Environment name from `app.envs`, or a pre-loaded `Environment`.
            lock_path: Path to `skaal.lock` when ``lock`` is not supplied.
            lock: Optional pre-loaded `LockFile`.

        Returns:
            The bound deployment `BoundPlan` for this app.
        """
        from skaal.binding import Environment as LoadedEnvironment
        from skaal.binding import LockFile as LoadedLockFile
        from skaal.binding import plan as build_plan
        from skaal.errors import SkaalConfigError

        if isinstance(env, LoadedEnvironment):
            environment = env
        elif env in self.envs:
            environment = self.envs[env]
        elif env == "local":
            from skaal.binding import Target

            environment = LoadedEnvironment(name="local", target=Target.LOCAL)
        else:
            valid = ", ".join(sorted(self.envs)) or "(none)"
            raise SkaalConfigError(
                f"environment {env!r} not declared on app {self.name!r}. "
                f"Defined: {valid}. Declare it with app.env({env!r}, target=..., ...)."
            )
        resolved_lock = lock if lock is not None else LoadedLockFile.load(lock_path)
        return build_plan(self.blueprint(), environment, resolved_lock)

    # ── Environments ───────────────────────────────────────────────────────

    @property
    def envs(self) -> dict[str, Environment]:
        """Environments declared in Python via `app.env(...)` (ADR 043 §4).

        Lazily-initialised dict keyed by environment name. The CLI's
        `--env <name>` flag resolves into this mapping; local-only flows
        may still synthesize a minimal `local` env when no declaration exists.
        """
        if not hasattr(self, "_envs"):
            self._envs: dict[str, Environment] = {}
        return self._envs

    def env(self, name: str, **kwargs: Any) -> Environment:
        """Declare an environment for this app (ADR 043 §4.1).

        Constructs an `Environment` with `name=name` and the supplied
        kwargs, stores it under `app.envs[name]`, and returns it. The
        IDE sees every typed sub-field on `Environment` so users get
        autocomplete on `target=`, `project=`, `region=`, `aws=`,
        `gcp=`, `overrides=`, `identities=`.

        Example:

            app.env("prod",
                target="aws",
                project="acme",
                region="us-east-1",
            )

        Re-declaring the same name raises `ValueError`; use
        `app.envs[name] = Environment(...)` to overwrite deliberately.
        """
        from skaal.binding import Environment as _Environment

        if name in self.envs:
            raise ValueError(
                f"Environment {name!r} already declared on app {self.name!r}. "
                "Assign directly via app.envs[name] = ... to overwrite."
            )
        environment = _Environment(name=name, **kwargs)
        self.envs[name] = environment
        return environment

    # ── Introspection ──────────────────────────────────────────────────────

    def describe(self) -> dict[str, Any]:
        base = super().describe()
        base["mounts"] = getattr(self, "_mounts", {})
        return base

    def __repr__(self) -> str:
        return (
            f"App({self.name!r}, storage={list(self._storage)}, functions={list(self._functions)})"
        )
