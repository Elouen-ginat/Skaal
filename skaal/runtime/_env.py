"""Pydantic-settings models for runtime environment values.

`AwsRuntimeEnv` and `GcpRuntimeEnv` read process-level env vars
(`AWS_REGION` / `AWS_DEFAULT_REGION`, `GOOGLE_CLOUD_PROJECT` / `GCP_PROJECT`)
via field-level `validation_alias`. `RuntimeEnv` bundles both for factory
contexts so the only thing flowing through the wiring layer is one typed
pydantic model — no `Mapping[str, str]`, no `dict[str, str]`.

Per-resource env vars (e.g. `SKAAL_TABLE_<SLUG>`) are dynamic and read via
`resolve_env`, which builds a one-shot `BaseSettings` subclass with each
field aliased to the concrete env-var name. Single-value reads use
`read_optional_env`. Both routes go through pydantic-settings; no
`os.environ.get(...)` calls live in the runtime package.
"""

from __future__ import annotations

from typing import Self, TypeVar

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, create_model
from pydantic_settings import BaseSettings, SettingsConfigDict


class AwsRuntimeEnv(BaseSettings):
    """Cloud-wide AWS env values read from `os.environ`."""

    model_config = SettingsConfigDict(frozen=True, case_sensitive=False, extra="ignore")

    region: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AWS_REGION", "AWS_DEFAULT_REGION"),
    )


class GcpRuntimeEnv(BaseSettings):
    """Cloud-wide GCP env values read from `os.environ`."""

    model_config = SettingsConfigDict(frozen=True, case_sensitive=False, extra="ignore")

    project: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GOOGLE_CLOUD_PROJECT", "GCP_PROJECT"),
    )


class RuntimeEnv(BaseModel):
    """Typed envelope passed to every runtime factory."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    aws: AwsRuntimeEnv = Field(default_factory=AwsRuntimeEnv)
    gcp: GcpRuntimeEnv = Field(default_factory=GcpRuntimeEnv)

    @classmethod
    def load(cls) -> Self:
        """Build a fresh `RuntimeEnv` from the current `os.environ`."""
        return cls()


class HandlerEnv(BaseSettings):
    """Per-handler env values read at cold start by generated entry points.

    The deploy synth modules write each `SKAAL_*` variable into the Lambda /
    Cloud Run function definition; this class is the only place that decodes
    them. `app_target` is the `module:attribute` reference seeded by the
    rendered `bootstrap.py` shim.
    """

    model_config = SettingsConfigDict(frozen=True, case_sensitive=False, extra="ignore")

    app_target: str = Field(default="", validation_alias="SKAAL_APP_TARGET")
    resource_id: str = Field(default="", validation_alias="SKAAL_RESOURCE_ID")
    kind: str = Field(default="", validation_alias="SKAAL_RESOURCE_KIND")
    bare_name: str = Field(default="", validation_alias="SKAAL_RESOURCE_BARE_NAME")
    runtime_wire: bool = Field(default=False, validation_alias="SKAAL_RUNTIME_WIRE")
    log_level: str = Field(default="INFO", validation_alias="SKAAL_LOG_LEVEL")
    env: str = Field(default="?", validation_alias="SKAAL_ENV")
    target: str = Field(default="?", validation_alias="SKAAL_TARGET")
    fingerprint: str = Field(default="?", validation_alias="SKAAL_BOUND_FINGERPRINT")
    lambda_task_root: str = Field(default=".", validation_alias="LAMBDA_TASK_ROOT")
    app_root: str = Field(default="/app", validation_alias="APP_ROOT")


# ── Dynamic env-var resolution via pydantic-settings ────────────────────────

TEnv = TypeVar("TEnv", bound=BaseModel)

_DYNAMIC_SETTINGS_CONFIG = SettingsConfigDict(
    case_sensitive=False,
    extra="ignore",
    frozen=True,
)


def resolve_env(model_cls: type[TEnv], **aliases: str) -> TEnv:
    """Read env vars via pydantic-settings into a typed `model_cls` instance.

    `aliases` maps each field of `model_cls` to its concrete env-var name.
    Pydantic-settings reads `os.environ` through `EnvSettingsSource`; missing
    or empty env values surface as a `ValidationError` from the underlying
    `min_length=1` constraint on each field.
    """
    field_defs = {
        name: (str, Field(min_length=1, validation_alias=alias)) for name, alias in aliases.items()
    }
    settings_cls = create_model(  # type: ignore[call-overload]
        f"_{model_cls.__name__}Settings",
        __base__=BaseSettings,
        __config__=_DYNAMIC_SETTINGS_CONFIG,
        **field_defs,
    )
    return model_cls.model_validate(settings_cls().model_dump())


def read_optional_env(env_var: str) -> str | None:
    """Read one env var via pydantic-settings; `None` if missing or empty."""
    settings_cls = create_model(
        "_OptionalEnv",
        __base__=BaseSettings,
        __config__=_DYNAMIC_SETTINGS_CONFIG,
        value=(str | None, Field(default=None, validation_alias=env_var)),
    )
    raw = getattr(settings_cls(), "value", None)
    return raw if isinstance(raw, str) and raw else None


__all__ = [
    "AwsRuntimeEnv",
    "GcpRuntimeEnv",
    "HandlerEnv",
    "RuntimeEnv",
    "read_optional_env",
    "resolve_env",
]
