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

import json
import os
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from skaal._optional import SkaalExtra, optional_import
from skaal.errors import SkaalConfigError
from skaal.resources import Target

LogFormat = Literal["text", "json"]
PYPROJECT_TOML = "pyproject.toml"
SKAAL_ENV_FILE = ".skaal.env"


def _find_upward(filename: str, *, start: Path | None = None) -> Path | None:
    """Walk up from ``start`` (or cwd) until ``filename`` is found."""
    here = (start or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        candidate = directory / filename
        if candidate.exists():
            return candidate
    return None


def _read_toml_file(path: Path | None, *, strict: bool = False) -> dict[str, Any]:
    """Return parsed TOML content or an empty dict on missing/unreadable files."""
    if path is None or not path.exists():
        return {}
    try:
        with path.open("rb") as fh:
            parsed = tomllib.load(fh)
    except OSError as exc:
        if strict:
            msg = f"cannot read {path}: {exc}"
            raise SkaalConfigError(msg) from exc
        return {}
    except tomllib.TOMLDecodeError as exc:
        if strict:
            msg = f"{path} is not valid TOML: {exc}"
            raise SkaalConfigError(msg) from exc
        return {}
    return cast(dict[str, Any], parsed)


def _coerce_env_value(raw: str) -> Any:
    """Best-effort parse for env and dotenv values.

    JSON payloads are decoded so users can pass dict/list values through env
    vars. Bare strings stay as strings.
    """
    value = raw.strip()
    if not value:
        return raw
    if value[0] not in '[{"0123456789-tfn':
        return raw
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return raw


def _set_nested(target: dict[str, Any], path: list[str], value: Any) -> None:
    """Assign ``value`` into ``target`` under a nested ``path``."""
    current = target
    for segment in path[:-1]:
        current = cast(dict[str, Any], current.setdefault(segment, {}))
    current[path[-1]] = value


def _string_key_mapping(raw: Any) -> dict[str, Any]:
    """Return ``raw`` as a ``dict[str, Any]`` when it is mapping-shaped."""
    if not isinstance(raw, dict):
        return {}
    raw_dict = cast(dict[Any, Any], raw)
    return {str(key): value for key, value in raw_dict.items()}


def _normalize_pyproject_config(raw: dict[str, Any]) -> dict[str, Any]:
    """Map `[tool.skaal]` into the structured settings model."""
    normalized: dict[str, Any] = {}
    defaults: dict[str, Any] = {}
    paths: dict[str, Any] = {}

    app = raw.get("app")
    if isinstance(app, str):
        defaults["app"] = app

    default_environment = raw.get("default_environment")
    if isinstance(default_environment, str):
        defaults["environment"] = default_environment
    elif isinstance(raw.get("env"), str):
        defaults["environment"] = raw["env"]

    default_target = raw.get("default_target")
    if isinstance(default_target, str):
        defaults["target"] = default_target

    default_region = raw.get("default_region")
    if isinstance(default_region, str):
        defaults["region"] = default_region

    for source_key, target_key in (("lock", "lock"), ("out", "out")):
        value = raw.get(source_key)
        if isinstance(value, str):
            paths[target_key] = value

    paths_section = _string_key_mapping(raw.get("paths"))
    if paths_section:
        for source_key, target_key in (("lock", "lock"), ("out", "out")):
            value = paths_section.get(source_key)
            if isinstance(value, str):
                paths[target_key] = value

    run_section = _string_key_mapping(raw.get("run"))
    if run_section:
        normalized["run"] = run_section

    logging_section = _string_key_mapping(raw.get("logging"))
    if logging_section:
        normalized["logging"] = logging_section

    if defaults:
        normalized["defaults"] = defaults
    if paths:
        normalized["paths"] = paths
    return normalized


def _normalize_env_mapping(raw: dict[str, str | None]) -> dict[str, Any]:
    """Map `SKAAL_*` env vars or dotenv values into the structured model."""
    normalized: dict[str, Any] = {}
    legacy_fields = {
        "SKAAL_APP": ["defaults", "app"],
        "SKAAL_DEFAULT_ENVIRONMENT": ["defaults", "environment"],
        "SKAAL_DEFAULT_TARGET": ["defaults", "target"],
        "SKAAL_DEFAULT_REGION": ["defaults", "region"],
        "SKAAL_LOCK": ["paths", "lock"],
        "SKAAL_OUT": ["paths", "out"],
        "SKAAL_RUN_HOST": ["run", "host"],
        "SKAAL_RUN_PORT": ["run", "port"],
        "SKAAL_LOG_LEVEL": ["logging", "level"],
        "SKAAL_LOG_FORMAT": ["logging", "format"],
        "SKAAL_LOG_LOGGERS": ["logging", "loggers"],
    }

    for key, raw_value in raw.items():
        if raw_value is None or not key.startswith("SKAAL_"):
            continue
        if key == "SKAAL_ENV":
            continue
        value = _coerce_env_value(raw_value)
        if key in legacy_fields:
            _set_nested(normalized, legacy_fields[key], value)
            continue
        suffix = key.removeprefix("SKAAL_")
        if "__" not in suffix:
            continue
        path = [segment.lower() for segment in suffix.split("__") if segment]
        if path:
            _set_nested(normalized, path, value)
    return normalized


# ── pyproject.toml discovery ──────────────────────────────────────────────────


def find_pyproject() -> Path | None:
    """Walk up from cwd until a ``pyproject.toml`` is found, or return None."""
    return _find_upward(PYPROJECT_TOML)


def load_skaal_section() -> dict[str, Any]:
    """Return the ``[tool.skaal]`` dict from the nearest pyproject.toml, or {}."""
    data = _read_toml_file(find_pyproject())
    tool = _string_key_mapping(data.get("tool"))
    return _string_key_mapping(tool.get("skaal"))


# ── pydantic-settings custom source ───────────────────────────────────────────


class _StaticMappingSource(PydanticBaseSettingsSource):
    """Base source backed by one precomputed mapping."""

    def __init__(self, settings_cls: type[BaseSettings], data: dict[str, Any]) -> None:
        super().__init__(settings_cls)
        self._data = data

    def get_field_value(self, field: Any, field_name: str) -> tuple[Any, str, bool]:
        value = self._data.get(field_name)
        return value, field_name, False

    def field_is_complex(self, field: Any) -> bool:
        return False

    def __call__(self) -> dict[str, Any]:
        known = set(self.settings_cls.model_fields)
        return {key: value for key, value in self._data.items() if key in known}


class EnvVarSource(_StaticMappingSource):
    """Settings source backed by live `SKAAL_*` environment variables."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls, _normalize_env_mapping(dict(os.environ)))


class DotenvSource(_StaticMappingSource):
    """Settings source backed by the optional `.skaal.env` file."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        path = Path(SKAAL_ENV_FILE)
        data: dict[str, str | None] = {}
        if path.exists():
            dotenv = optional_import(
                "dotenv",
                extra=SkaalExtra.DOTENV,
                feature=f"loading `{SKAAL_ENV_FILE}`",
            )
            data = dotenv.dotenv_values(path)
        normalized = _normalize_env_mapping({str(key): value for key, value in data.items()})
        super().__init__(settings_cls, normalized)


class PyprojectTomlSource(_StaticMappingSource):
    """pydantic-settings source that reads ``[tool.skaal]`` from pyproject.toml."""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls, _normalize_pyproject_config(load_skaal_section()))


# ── Logging sub-model ─────────────────────────────────────────────────────────


class LoggingSettings(BaseModel):
    """Structured logging settings shared by the CLI and Python API."""

    level: str | None = None
    format: LogFormat = "text"
    loggers: dict[str, str] = Field(default_factory=dict)


class DefaultsSettings(BaseModel):
    """Project-wide defaults used when a command omits explicit flags."""

    app: str | None = None
    environment: str | None = None
    target: Target | None = None
    region: str | None = None


class PathSettings(BaseModel):
    """Filesystem locations used by the binding and deploy layers."""

    lock: Path = Path("skaal.lock")
    out: Path = Path(".skaal/build")


class RunSettings(BaseModel):
    """Defaults for `skaal run`."""

    host: str = "127.0.0.1"
    port: int = 8000


# ── Central settings ──────────────────────────────────────────────────────────


class SkaalSettings(BaseSettings):
    """Structured Skaal configuration merged from every supported source."""

    model_config = SettingsConfigDict(
        extra="ignore",
    )

    defaults: DefaultsSettings = Field(default_factory=DefaultsSettings)
    paths: PathSettings = Field(default_factory=PathSettings)
    run: RunSettings = Field(default_factory=RunSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)

    @property
    def default_environment(self) -> str | None:
        """Default named environment used when `--env` is omitted."""
        return self.defaults.environment

    @property
    def default_target(self) -> Target | None:
        """Default target for synthesized environments."""
        return self.defaults.target

    @property
    def default_region(self) -> str | None:
        """Default region for synthesized or partially-defined environments."""
        return self.defaults.region

    @property
    def app(self) -> str | None:
        """Default `module:attribute` app reference, if configured."""
        return self.defaults.app

    @property
    def env(self) -> str | None:
        """Back-compat alias for the default environment name."""
        return self.default_environment

    @property
    def lock(self) -> Path:
        """Back-compat alias for the configured `skaal.lock` path."""
        return self.paths.lock

    @property
    def out(self) -> Path:
        """Back-compat alias for the configured build output directory."""
        return self.paths.out

    @property
    def resolved_logging(self) -> LoggingSettings:
        """Resolved logging configuration.

        The logging model is already normalised across sources, so the property
        now simply exposes that merged value.
        """
        return self.logging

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
            EnvVarSource(settings_cls),
            DotenvSource(settings_cls),
            PyprojectTomlSource(settings_cls),
        )


@lru_cache(maxsize=1)
def get_settings() -> SkaalSettings:
    """Return the process-wide `SkaalSettings`, evaluating env/pyproject once.

    The result is cached so repeated reads are cheap. Tests that mutate env
    vars must call ``get_settings.cache_clear()`` to force a re-read.
    """
    return SkaalSettings()


__all__ = [
    "DefaultsSettings",
    "DotenvSource",
    "EnvVarSource",
    "LogFormat",
    "LoggingSettings",
    "PathSettings",
    "PyprojectTomlSource",
    "RunSettings",
    "SkaalSettings",
    "find_pyproject",
    "get_settings",
    "load_skaal_section",
]
