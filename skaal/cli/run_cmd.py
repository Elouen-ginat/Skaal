"""`skaal run` — execute the app on the local runtime.

Thin renderer over `skaal.api.run`.
"""

from __future__ import annotations

import logging

import typer

from skaal import api
from skaal.cli._errors import cli_error_boundary
from skaal.cli._params import Argument, Option

app = typer.Typer(
    help="Run a Skaal app locally.",
    context_settings={"allow_interspersed_args": True},
)
log = logging.getLogger("skaal.cli")


@app.callback(invoke_without_command=True)
@cli_error_boundary
def run(
    target: str | None = Argument(
        None,
        help=(
            "Dotted module:attribute pointing at an `App` instance. When omitted, "
            "falls back to `[tool.skaal].app` / `SKAAL_APP`."
        ),
    ),
    env_name: str | None = Option(
        None,
        "--env",
        "-e",
        help=(
            "Environment name declared with `app.env(...)`. When omitted, falls back to "
            "`[tool.skaal].default_environment` / `SKAAL_DEFAULT_ENVIRONMENT`, then `local`."
        ),
    ),
    host: str | None = Option(None, "--host", help="Bind host."),
    port: int | None = Option(None, "--port", "-p", help="Bind port."),
) -> None:
    api.run(target, env_name=env_name, host=host, port=port)
