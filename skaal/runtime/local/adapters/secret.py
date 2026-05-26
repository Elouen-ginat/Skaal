"""Adapter that hydrates secrets via the local `DotenvSecret` backend."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from skaal._optional import SkaalExtra, optional_import

if TYPE_CHECKING:
    from skaal.resources import BoundResource
    from skaal.runtime.local.runtime import LocalRuntime


def register(runtime: LocalRuntime, bound: BoundResource, target: Any) -> None:
    del target
    if bound.backend != "dotenv":
        return

    path: Path = Path(bound.options.get("path", ".env"))

    async def _startup() -> None:
        dotenv = optional_import(
            "dotenv",
            extra=SkaalExtra.DOTENV,
            feature="the local `DotenvSecret` backend",
        )
        dotenv.load_dotenv(dotenv_path=path, override=False)

    runtime.add_startup_hook(_startup)
