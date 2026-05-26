"""`skaal build` — render Pulumi-adjacent artefacts from a plan.

Thin renderer over `skaal.api.build`: parse arguments, call the
canonical operation, print the rendered result. All command behaviour
lives in `skaal.api`.
"""

from __future__ import annotations

import logging
from pathlib import Path

import typer
from rich.console import Console

from skaal import api
from skaal.cli._errors import cli_error_boundary
from skaal.cli._params import Argument, Option

app = typer.Typer(
    help="Render deploy artefacts from a bound plan.",
    context_settings={"allow_interspersed_args": True},
)
log = logging.getLogger("skaal.cli")


@app.callback(invoke_without_command=True)
@cli_error_boundary
def build(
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
    out_dir: Path | None = Option(
        None,
        "--out",
        "-o",
        help=(
            "Destination directory for rendered artefacts. Defaults to "
            "`[tool.skaal].out/<env>` or `./.skaal/build/<env>`."
        ),
    ),
    python_version: str = Option(
        "3.11",
        "--python-version",
        help="Python minor version embedded in the Dockerfile base image.",
    ),
    dev: bool = Option(
        False,
        "--dev",
        help=(
            "Ship the local Skaal checkout inside each Lambda image instead of "
            "installing `skaal[...]` from PyPI. Use during the 0.4.0 alpha while "
            "the package is not yet published."
        ),
    ),
) -> None:
    result = api.build(
        target,
        env_name=env_name,
        out_dir=out_dir,
        python_version=python_version,
        dev=dev,
    )
    artefact_count = sum(1 for r in result.bound.resources if not r.external)
    Console().print(
        f"Built [bold]{artefact_count}[/bold] resource artefact(s) for "
        f"[cyan]{result.env.name}[/cyan] → {result.build_dir}"
    )
