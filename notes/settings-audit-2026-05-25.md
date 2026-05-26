# Settings Audit: pydantic-settings simplification

Date: 2026-05-25

## Scope

This pass inspected the surviving project-settings surface after the ADR 043
Python-only environment migration.

Files inspected directly:

- `skaal/settings.py`
- `skaal/cli/_load.py`
- `skaal/cli/_logging.py`
- `skaal/cli/_reload.py`
- `skaal/cli/run_cmd.py`
- `skaal/cli/doctor_cmd.py`
- `skaal/cli/config.py`
- `skaal/binding/environment.py`
- `tests/settings/test_settings.py`
- `docs/cli-configuration.md`

I also verified the installed `pydantic-settings` behavior in the repo
environment (`2.14.1`):

- built-in env parsing with `env_nested_delimiter="__"` already handles nested
  models and JSON payloads for complex values
- built-in `PyprojectTomlConfigSettingsSource` hydrates flat
  `[tool.skaal]` keys and nested tables like `[tool.skaal.run]`
- `pyproject_toml_depth` / `pyproject_toml_table_header` do nothing unless
  `PyprojectTomlConfigSettingsSource` is explicitly added in
  `settings_customise_sources`

## Executive Summary

- `skaal/settings.py` currently reimplements env, dotenv, and pyproject
  settings sources that `pydantic-settings` already ships.
- The internal model shape (`defaults.*`, `paths.*`) no longer matches the
  documented `[tool.skaal]` shape, and most of the file exists only to normalize
  between those two shapes.
- `default_target` and `default_region` appear to be dead config fields left
  over from deleted environment-synthesis paths.
- The docs still advertise several `[tool.skaal]` and `SKAAL_*` settings that
  are no longer consumed anywhere in code.
- Most direct `os.getenv(...)` usage outside `skaal.settings` should stay
  outside `SkaalSettings`; those reads are provider/runtime probes, not shared
  project defaults.

## Findings

### 1. The custom source layer duplicates built-in `pydantic-settings`

The following helpers and custom sources are handwritten replacements for
features already present in `pydantic-settings`:

- `_coerce_env_value`
- `_set_nested`
- `_string_key_mapping`
- `_normalize_pyproject_config`
- `_normalize_env_mapping`
- `_StaticMappingSource`
- `EnvVarSource`
- `DotenvSource`
- `PyprojectTomlSource`
- `load_skaal_section`

This custom layer is also where most of the `Any` / `cast(...)` noise in the
settings module comes from. Replacing it with the built-in sources removes both
runtime code and typing clutter.

The built-in configuration is enough for the surviving settings surface:

```python
class SkaalSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SKAAL_",
        env_file=".skaal.env",
        env_nested_delimiter="__",
        extra="ignore",
        pyproject_toml_depth=5,
        pyproject_toml_table_header=("tool", "skaal"),
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            PyprojectTomlConfigSettingsSource(settings_cls),
        )
```

That preserves the current precedence:

1. explicit constructor kwargs
2. live `SKAAL_*` env vars
3. `.skaal.env`
4. `[tool.skaal]` in the nearest `pyproject.toml`

### 2. The model shape is what forces most of the normalization

The documented `pyproject.toml` shape is mostly flat at the top level:

- `app`
- `default_environment`
- `lock`
- `out`
- `run.*`
- `logging.*`

But `SkaalSettings` currently stores those values under two extra wrapper
models:

- `defaults.app`
- `defaults.environment`
- `paths.lock`
- `paths.out`

That mismatch is why the module needs:

- flat-to-nested pyproject normalization
- flat-to-nested env var normalization
- alias properties like `app`, `env`, `lock`, and `out`

The cleanest no-backcompat target is:

```python
class SkaalSettings(BaseSettings):
    app: str | None = None
    default_environment: str | None = None
    lock: Path = Path("skaal.lock")
    out: Path = Path(".skaal/build")
    run: RunSettings = Field(default_factory=RunSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
```

That lets the built-in pyproject source hydrate the flat keys directly, and the
only nested pieces left are the ones that are already nested in TOML (`run` and
`logging`).

If the goal is maximum deletion, adopt the built-in nested env naming for those
tables as well:

- `SKAAL_RUN__HOST`
- `SKAAL_RUN__PORT`
- `SKAAL_LOGGING__LEVEL`
- `SKAAL_LOGGING__FORMAT`
- `SKAAL_LOGGING__LOGGERS`

If that env-var churn is judged too noisy, keep the same target model and add a
small `model_validator(mode="before")` that lifts flat `SKAAL_RUN_HOST` /
`SKAAL_LOG_LEVEL` style input into the nested `run` / `logging` fields. That
still deletes far more code than the current source stack.

### 3. `default_target` and `default_region` look dead

Search results for `default_target` and `default_region` only hit:

- `skaal/settings.py`
- `tests/settings/test_settings.py`
- `docs/cli-configuration.md`

No CLI, binding, runtime, or deploy path reads `get_settings().default_target`
or `get_settings().default_region` anymore.

That lines up with the Phase 9 deletion sweep: the old TOML-backed environment
materialization paths are gone, so there is no remaining place for these
defaults to apply.

Recommendation:

- delete `default_target` and `default_region` from `SkaalSettings`
- delete `SKAAL_DEFAULT_TARGET` and `SKAAL_DEFAULT_REGION`
- remove their tests and docs

These settings are not merely over-engineered; they appear unused.

### 4. The docs still advertise config surfaces that code no longer reads

`docs/cli-configuration.md` currently documents settings that do not exist in
the surviving implementation:

- `[tool.skaal].toml`
- `[tool.skaal.backend_defaults.*]`
- `[tool.skaal.environments.*]`
- `SKAAL_TOML`
- `SKAAL_ENVIRONMENTS`
- `SKAAL_BACKEND_DEFAULTS`

That is stale against both the current code and the Phase 9 / ADR 043 direction
that moved named environments into Python via `app.env(...)`.

The docs should be cut down to the settings that still exist:

- app target
- default environment name
- lock path
- output path
- local run defaults
- CLI logging defaults

Anything else is now false surface area.

### 5. Several wrappers are deletion-ready

These are now compatibility shims rather than real abstractions:

- `skaal/cli/config.py`
- `skaal/binding/environment.py`
- `load_settings()`
- `SkaalSettings.env`
- `SkaalSettings.resolved_logging`

Notes:

- `skaal/binding/environment.py` appears to be imported only by one settings
  test.
- `resolved_logging` is just `return self.logging`.
- `env` is just a back-compat alias for `default_environment`.

`find_pyproject()` should stay. `skaal/cli/_reload.py` uses it to pick watcher
roots, and that concern remains even after the settings simplification.

### 6. Do not move every `os.getenv(...)` into `SkaalSettings`

The direct env reads outside `skaal.settings` split into two buckets.

Good candidates to leave alone:

- `skaal/binding/_probe.py`
  - cloud credential / region detection (`AWS_REGION`,
    `AWS_DEFAULT_REGION`, `GOOGLE_CLOUD_PROJECT`, etc.)
- `skaal/runtime/aws/backends.py`
  - runtime AWS SDK configuration lookup
- `skaal/secrets/aws.py`
- `skaal/secrets/__init__.py`
  - runtime secret resolution against ambient process env
- deploy bootstrap templates under `skaal/deploy/templates/`
  - container runtime env such as `SKAAL_ENV` and `SKAAL_LOG_LEVEL`

These are not project defaults. They are runtime/provider state.

Borderline but optional:

- `skaal/cli/_reload.py` reading `SKAAL_ENV`

That one is a local CLI-mode toggle, not shared project config. It can stay as a
direct env read unless you want reload policy itself to become a documented
settings field.

## Recommended Target State

### Keep

- `SkaalSettings`
- `get_settings()`
- `reset_settings_cache()`
- `LoggingSettings`
- `RunSettings`
- `find_pyproject()`

### Delete

- the custom env / dotenv / pyproject source stack
- `DefaultsSettings`
- `PathSettings`
- `default_target`
- `default_region`
- `load_settings()`
- `SkaalSettings.env`
- `SkaalSettings.resolved_logging`
- `skaal/cli/config.py`
- `skaal/binding/environment.py`
- stale settings docs for `skaal.toml`, environment tables, backend defaults,
  and dead `SKAAL_*` variables

### Simplified settings model

Recommended final shape:

```python
class LoggingSettings(BaseModel):
    level: str | None = None
    format: LogFormat = "text"
    loggers: dict[str, str] = Field(default_factory=dict)


class RunSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000


class SkaalSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SKAAL_",
        env_file=".skaal.env",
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

    @classmethod
    def settings_customise_sources(...):
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            PyprojectTomlConfigSettingsSource(settings_cls),
        )
```

Call-site impact stays small:

- `cli/_load.py` keeps reading `settings.app`, `settings.default_environment`,
  `settings.lock`, `settings.out`
- `cli/run_cmd.py` keeps reading `settings.run.host` / `settings.run.port`
- `cli/_logging.py` should read `get_settings().logging`

## Change Plan

### Phase 1: Replace the source stack and flatten the surviving fields

1. Rewrite `SkaalSettings` to use built-in env, dotenv, and pyproject sources.
2. Move `app`, `default_environment`, `lock`, and `out` to top-level fields.
3. Keep `run` and `logging` as nested models.
4. Update `cli/_logging.py` to use `.logging` directly.
5. Update `tests/settings/test_settings.py` to assert the new model shape.

This is the highest-value step because it removes most of the code in
`skaal/settings.py`.

### Phase 2: Delete dead settings and compatibility shims

1. Remove `default_target` and `default_region` from code, tests, and docs.
2. Delete `load_settings()` and update the one remaining test to call
   `get_settings()`.
3. Delete `skaal/binding/environment.py`.
4. Delete `skaal/cli/config.py`.

### Phase 3: Rewrite docs to match the surviving implementation

1. Cut `docs/cli-configuration.md` down to the real `[tool.skaal]` surface.
2. Remove `skaal.toml` and `[tool.skaal.environments.*]` wording that Phase 9
   already made obsolete.
3. Remove docs for dead env vars (`SKAAL_TOML`, `SKAAL_ENVIRONMENTS`,
   `SKAAL_BACKEND_DEFAULTS`, and likely `SKAAL_DEFAULT_TARGET` /
   `SKAAL_DEFAULT_REGION`).

## Bottom Line

The settings module is currently paying a large complexity cost to preserve an
internal shape that no longer matches the real product surface. The shortest
path to a smaller and better-typed codebase is:

1. use `pydantic-settings` built-ins directly
2. flatten the surviving top-level fields so pyproject keys map naturally
3. delete dead defaults and compatibility wrappers
4. stop documenting settings that no longer exist
