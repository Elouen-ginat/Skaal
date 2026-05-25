"""Centralized helpers for optional-extra imports.

Skaal ships most of its third-party dependencies as optional extras
(`skaal[redis]`, `skaal[aws]`, `skaal[deploy]`, ...). Subsystems that
need an extra-only module import it through `optional_import` so a
missing extra raises a single, friendly `MissingExtraError` naming the
exact `pip install 'skaal[...]'` to run, instead of a bare `ImportError`
from deep inside an unrelated stack frame.

The companion `require_extra` decorator in `skaal.errors` validates a
set of modules without returning them — use it on entry points where
the body would re-import anyway. `optional_import` is the preferred
helper everywhere else: it does the import once and returns the module.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType

from skaal.errors import MissingExtraError


def optional_import(
    module: str,
    *,
    extra: str,
    feature: str | None = None,
) -> ModuleType:
    """Import `module` or raise `MissingExtraError` naming the missing extra.

    Args:
        module: Fully-qualified dotted module path (e.g. `"redis.asyncio"`).
        extra: Skaal extra that supplies the dependency (e.g. `"redis"`).
        feature: Optional human-readable label used in the error message;
            defaults to `module`.

    Returns:
        The imported module object.

    Raises:
        MissingExtraError: If `module` cannot be imported.
    """
    try:
        return import_module(module)
    except ImportError as exc:
        label = feature or module
        raise MissingExtraError(
            f"{label} requires the {extra!r} extra. Install it with `pip install 'skaal[{extra}]'`."
        ) from exc


__all__ = ["optional_import"]
