"""`skaal where` — resolve a deployed resource to its cloud-console URL."""

from __future__ import annotations

import typer
from rich.console import Console

from skaal.api import Location
from skaal.api import locate as api_where

from ._errors import cli_error_boundary
from ._load import load_app, resolve_app_target, resolve_env_name
from ._params import Argument, Option
from ._permissions import permission_warnings_for_resource

app = typer.Typer(
    help="Resolve a deployed resource id to its cloud-console URL.",
    context_settings={"allow_interspersed_args": True},
)


@app.callback(invoke_without_command=True)
@cli_error_boundary
def where(
    resource_id: str = Argument(
        ...,
        help="Bound resource id to locate, e.g. `examples.todo_api:Comments`.",
    ),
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
) -> None:
    resolved_target = resolve_app_target(target)
    resolved_env_name = resolve_env_name(env_name, fallback="prod")
    hit = api_where(
        resource_id,
        resolved_target,
        env_name=resolved_env_name,
    )
    _render(hit, warnings=permission_warnings_for_resource(load_app(resolved_target), resource_id))


def _render(hit: Location, *, warnings: tuple[str, ...] = ()) -> None:
    """Render `hit` to the terminal."""
    console = Console()
    source = hit.resource.resource.source
    app_name = source.top_package or source.module or hit.resource.resource.id
    console.print(f"[bold]{app_name}[/bold] / stack=[cyan]{hit.stack_name}[/cyan]")
    console.print(f"resource [magenta]{hit.resource.resource.id}[/magenta]")
    console.print(f"type     [green]{hit.provider_type}[/green]")
    if hit.physical_id:
        console.print(f"id       [cyan]{hit.physical_id}[/cyan]")
    console.print(f"url      [link={hit.console_url}]{hit.console_url}[/link]")
    if warnings:
        console.print("permissions")
        for message in warnings:
            console.print(f"warning  [yellow]{message}[/yellow]")


__all__ = ["app"]
