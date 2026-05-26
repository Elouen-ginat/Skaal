"""`skaal deploy` — render artefacts and drive Pulumi via the Automation API.

Thin renderer over `skaal.api.deploy`. The CLI verb owns the Rich
console output and the Typer confirmation prompt; the build → Pulumi →
lock-write pipeline lives in `skaal.api`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import typer
from rich.console import Console

from skaal import api
from skaal.cli._errors import cli_error_boundary
from skaal.cli._params import Argument, Option

app = typer.Typer(
    help="Provision infrastructure via Pulumi.",
    context_settings={"allow_interspersed_args": True},
)
log = logging.getLogger("skaal.cli")


@app.callback(invoke_without_command=True)
@cli_error_boundary
def deploy(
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
            "`[tool.skaal].default_environment` / `SKAAL_DEFAULT_ENVIRONMENT`, then `prod`."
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
    preview: bool = Option(
        False,
        "--preview",
        help="Run `pulumi preview` instead of `pulumi up`.",
    ),
    yes: bool = Option(
        False,
        "--yes",
        "-y",
        help="Skip the interactive confirmation prompt and apply immediately.",
    ),
    lock_path: Path | None = Option(
        None,
        "--lock",
        help="Path to `skaal.lock` (defaults to `[tool.skaal].lock` or `skaal.lock`).",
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
    console = Console()

    def _confirm(msg: str) -> bool:
        return typer.confirm(msg, default=False)

    confirm_hook: Callable[[str], bool] | None = None if yes else _confirm

    api.deploy(
        target,
        env_name=env_name,
        lock_path=lock_path,
        out_dir=out_dir,
        preview=preview,
        dev=dev,
        on_output=console.print,
        confirm=confirm_hook,
    )
    console.print(f"[green]✓[/green] {'preview' if preview else 'deploy'} complete.")
