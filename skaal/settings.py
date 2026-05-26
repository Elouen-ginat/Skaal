"""Unified Skaal configuration loaded from env, dotenv, and pyproject.toml.

`SkaalSettings` is the single process-wide configuration entry point for the
CLI and Python API. It merges three user-facing surfaces into one structured
pydantic model:

1. `SKAAL_*` environment variables
2. `.skaal.env`
3. `[tool.skaal]` in `pyproject.toml`

Environments themselves live in Python — the user instantiates them via
`app.env(name, ...)` next to their `App` (ADR 043 §4). The legacy
`[env.<name>]` blocks of `skaal.toml` and the `[env.<name>.backends.<target>]`
TOML overlay were removed in the Phase 9 sweep.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    PyprojectTomlConfigSettingsSource,
    SettingsConfigDict,
)

from skaal._optional import SkaalExtra, optional_import

LogFormat = Literal["text", "json"]
PYPROJECT_TOML = "pyproject.toml"
SKAAL_ENV_FILE = ".skaal.env"


class LoggingSettings(BaseModel):
    """Structured logging settings shared by the CLI and Python API."""

    level: str | None = None
    format: LogFormat = "text"
    loggers: dict[str, str] = Field(default_factory=dict)


class RunSettings(BaseModel):
    """Defaults for `skaal run`."""

    host: str = "127.0.0.1"
    port: int = 8000


class SkaalSettings(BaseSettings):
    """Structured Skaal configuration merged from every supported source."""

    model_config = SettingsConfigDict(
        env_prefix="SKAAL_",
        env_file=SKAAL_ENV_FILE,
        env_nested_delimiter="__",
        extra="ignore",
        pyproject_toml_depth=5,
        pyproject_toml_table_header=("tool", "skaal"),
    )

    app: str | None = None
    default_environment: str | None = None
    lock: Path = Path("skaal.lock")
    out: Path = Path(".skaal/build")
    run: RunSettings = Field(default_factory=RunSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)

    def resolve_app(self, target: str | None) -> str:
        """Return an explicit or configured `module:attribute` app target.

        Raises:
            ValueError: When neither an explicit target nor `[tool.skaal].app`
                / `SKAAL_APP` is set.
        """
        if target is not None:
            return target
        if self.app is not None:
            return self.app
        raise ValueError(
            "Missing app target. Pass `module:attribute` explicitly or set "
            "`[tool.skaal].app` / `SKAAL_APP`."
        )

    def resolve_env(self, env_name: str | None, *, fallback: str) -> str:
        """Resolve an environment name from override, config, or `fallback`."""
        return env_name or self.default_environment or fallback

    def resolve_lock(self, path: Path | None = None) -> Path:
        """Return the explicit or configured `skaal.lock` path."""
        return path or self.lock

    def resolve_out_dir(self, out_dir: Path | None, env_name: str) -> Path:
        """Return the explicit or configured build output directory."""
        return out_dir or self.out / env_name

    def find_project_root(self) -> Path | None:
        """Return the directory containing `pyproject.toml`, or None if not found."""
        here = Path.cwd().resolve()
        for directory in (here, *here.parents):
            candidate = directory / PYPROJECT_TOML
            if candidate.exists():
                return directory
        return None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            PyprojectTomlConfigSettingsSource(settings_cls),
        )


@lru_cache(maxsize=1)
def get_settings() -> SkaalSettings:
    """Return the process-wide `SkaalSettings`, evaluating env/pyproject once.

    The result is cached so repeated reads are cheap. Tests that mutate env
    vars must call ``get_settings.cache_clear()`` to force a re-read.
    """
    if Path(SKAAL_ENV_FILE).exists():
        optional_import(
            "dotenv",
            extra=SkaalExtra.DOTENV,
            feature=f"loading `{SKAAL_ENV_FILE}`",
        )
    return SkaalSettings()


__all__ = [
    "LogFormat",
    "LoggingSettings",
    "RunSettings",
    "SkaalSettings",
    "get_settings",
]
