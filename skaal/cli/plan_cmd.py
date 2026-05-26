"""`skaal plan` — render the environment diff implied by the current app.

Phase 6 starts by diffing the current `BoundPlan` against `skaal.lock` for
the requested environment. Live deployed-state reconciliation, `skaal map`,
and `where` / `trace` land in follow-ups.
"""

from __future__ import annotations

from enum import StrEnum

import typer
from rich.console import Console
from rich.table import Table

from skaal.api import PlanDiff, diff_plan, load_app, load_plan, render_plan_diff_markdown
from skaal.binding import LockFile
from skaal.settings import get_settings

from ._errors import cli_error_boundary
from ._params import Argument, Option
from ._permissions import permission_warnings_by_resource


class PlanOutputFormat(StrEnum):
    """Supported output formats for `skaal plan`."""

    TABLE = "table"
    GITHUB_MARKDOWN = "github-markdown"


app = typer.Typer(
    help="Render the diff between the current app and `skaal.lock`.",
    context_settings={"allow_interspersed_args": True},
)


@app.callback(invoke_without_command=True)
@cli_error_boundary
def plan(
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
    output_format: PlanOutputFormat = Option(
        PlanOutputFormat.TABLE,
        "--format",
        help="Output format: `table` or `github-markdown`.",
    ),
) -> None:
    skaal_app = load_app(target)
    warning_map = permission_warnings_by_resource(skaal_app)
    loaded_plan = load_plan(skaal_app, env_name, fallback_env="local")
    lock = LockFile.load(get_settings().resolve_lock())
    diff = diff_plan(loaded_plan.bound, lock)
    if output_format is PlanOutputFormat.GITHUB_MARKDOWN:
        typer.echo(_render_markdown(diff, warning_map))
        return
    _render(diff, warning_map=warning_map)


def _render(diff: PlanDiff, *, warning_map: dict[str, tuple[str, ...]]) -> None:
    console = Console()
    console.print(
        f"[bold]{diff.bound.app}[/bold] / env=[cyan]{diff.bound.environment}[/cyan]  "
        f"app={diff.bound.app_fingerprint or '-'}  "
        f"current={diff.bound.bound_fingerprint or '-'}  "
        f"deployed={diff.deployed_fingerprint or '-'}"
    )

    if not diff.bound.resources:
        console.print("[dim]No resources discovered.[/dim]")
        return

    _render_permission_warnings(console, warning_map)

    if not diff.changes:
        console.print("[green]No changes.[/green] `skaal.lock` already matches this plan.")
        return

    table = Table(show_header=True, header_style="bold")
    table.add_column("Action")
    table.add_column("Resource")
    table.add_column("Kind")
    table.add_column("Backend")
    table.add_column("Region")
    table.add_column("Details")

    for change in diff.changes:
        table.add_row(
            change.action,
            change.resource_id,
            change.kind,
            change.backend,
            change.region or "-",
            change.details,
        )

    console.print(table)


def _render_markdown(diff: PlanDiff, warning_map: dict[str, tuple[str, ...]]) -> str:
    output = render_plan_diff_markdown(diff)
    if not warning_map:
        return output
    lines = [output.rstrip(), "", "## Permissions", ""]
    lines.extend(
        f"- `{resource_id}`: {message}"
        for resource_id, messages in warning_map.items()
        for message in messages
    )
    return "\n".join(lines) + "\n"


def _render_permission_warnings(
    console: Console,
    warning_map: dict[str, tuple[str, ...]],
) -> None:
    if not warning_map:
        return
    console.print("permissions")
    for resource_id, messages in warning_map.items():
        console.print(f"resource [magenta]{resource_id}[/magenta]")
        for message in messages:
            console.print(f"warning  [yellow]{message}[/yellow]")
