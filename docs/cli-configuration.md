# Configuring project settings

`[tool.skaal]` in `pyproject.toml` is the project-level settings surface for
Skaal. It controls the default app target, the default named environment, file
paths, local runtime defaults, and CLI logging.

Named deployment environments are no longer configured in TOML. Declare them in
Python with `app.env(...)` next to the `App`.

## Resolution Order

Skaal resolves settings in this order:

1. explicit CLI flags or Python keyword arguments
2. `SKAAL_*` environment variables
3. `.skaal.env`
4. `[tool.skaal]` in the nearest `pyproject.toml`
5. built-in defaults

`SKAAL_ENV` still exists beside this model. It controls `skaal run` hot-reload
mode selection and is not the same thing as `SKAAL_DEFAULT_ENVIRONMENT`.

## File Discovery

- `pyproject.toml` is discovered by walking upward from the current working directory.
- `.skaal.env` is loaded from the current working directory when it exists.
- Relative paths such as `out = "artifacts"` or `lock = "custom.lock"` are interpreted relative to the current working directory.

## Recommended `pyproject.toml`

```toml
[tool.skaal]
app = "examples.todo_api:app"
default_environment = "dev"
lock = "skaal.lock"
out = "artifacts"

[tool.skaal.run]
host = "127.0.0.1"
port = 8000

[tool.skaal.logging]
level = "INFO"
format = "text"
loggers = { "skaal.deploy" = "DEBUG" }
```

With that in place, the everyday loop gets shorter:

```bash
skaal plan
skaal build
skaal run
skaal deploy --preview
```

The positional `module:attribute` target and `--env` flag become optional when
the configured defaults are enough.

## `[tool.skaal]` Keys

| Key | Type | Meaning |
| --- | --- | --- |
| `app` | string | Default `module:attribute` target for CLI commands when you omit it. |
| `default_environment` | string | Default environment name used when `--env` is omitted. |
| `lock` | path | Default `skaal.lock` path. |
| `out` | path | Base output directory for `skaal build`, `skaal deploy`, and `skaal destroy`. Skaal appends `/<env>` by default. |
| `run` | table | Local runtime defaults such as `host` and `port`. |
| `logging` | table | CLI logging defaults. |

## `[tool.skaal.run]`

| Key | Type | Meaning |
| --- | --- | --- |
| `host` | string | Default host for `skaal run`. |
| `port` | integer | Default port for `skaal run`. |

## `[tool.skaal.logging]`

| Key | Type | Meaning |
| --- | --- | --- |
| `level` | string | Default root log level such as `WARNING`, `INFO`, or `DEBUG`. |
| `format` | `text` or `json` | Default CLI logging format. |
| `loggers` | table | Per-logger level overrides, for example `{ "skaal.deploy" = "INFO" }`. |

## Environment Variables

Top-level fields use flat `SKAAL_*` names:

| Variable | Meaning |
| --- | --- |
| `SKAAL_APP` | Default `module:attribute` app target. |
| `SKAAL_DEFAULT_ENVIRONMENT` | Default environment name used when `--env` is omitted. |
| `SKAAL_LOCK` | Override the default lock-file path. |
| `SKAAL_OUT` | Override the base build-output directory. |

Nested tables use `__` separators:

```dotenv
SKAAL_RUN__HOST=0.0.0.0
SKAAL_RUN__PORT=9000
SKAAL_LOGGING__LEVEL=DEBUG
SKAAL_LOGGING__FORMAT=json
SKAAL_LOGGING__LOGGERS={"skaal.deploy":"INFO"}
```

Complex values such as `loggers` should be passed as JSON.

## `.skaal.env` Example

```dotenv
SKAAL_APP=examples.todo_api:app
SKAAL_DEFAULT_ENVIRONMENT=dev
SKAAL_OUT=artifacts
SKAAL_LOGGING__FORMAT=text
```

Use `.skaal.env` for machine-local overrides. Use `pyproject.toml` for shared
project defaults.

## Recommended Split

- Put stable project defaults in `[tool.skaal]` inside `pyproject.toml`.
- Declare named environments in Python with `app.env(...)`.
- Use `.skaal.env` for developer-machine overrides.
- Use direct CLI flags for one-off commands.

## Related References

- Read [CLI](cli.md) for the commands that consume these settings.
- Read [Python API: CLI-Parity API](reference/python-api-cli-parity.md) if you want the in-process `skaal.api` equivalents.
