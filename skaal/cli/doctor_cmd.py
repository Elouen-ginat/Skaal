"""`skaal doctor` — check the toolchain is wired up correctly.

Thin renderer over `skaal.api.doctor`. Probes (Python version, Pulumi /
Docker location, AWS / GCP auth, GCP project) live in `skaal.api` and
`skaal.binding._probe`.
"""

from __future__ import annotations

import logging

import typer
from rich.console import Console
from rich.table import Table

from skaal import api
from skaal.cli._errors import cli_error_boundary
from skaal.cli._params import Option

app = typer.Typer(
    help="Check the local Skaal toolchain (Python version, Pulumi availability).",
    context_settings={"allow_interspersed_args": True},
)
log = logging.getLogger("skaal.cli")


@app.callback(invoke_without_command=True)
@cli_error_boundary
def doctor(
    env_name: str | None = Option(
        None,
        "--env",
        "-e",
        help=(
            "Environment declared on the configured app to focus on. When "
            "omitted, falls back to ``[tool.skaal].default_environment`` / "
            "``SKAAL_DEFAULT_ENVIRONMENT``; if still unset, every environment "
            "declared on the configured app is reported."
        ),
    ),
    app_target: str | None = Option(
        None,
        "--app",
        "-a",
        help=(
            "``module:attribute`` reference to the Skaal `App` whose envs "
            "should be reported. Defaults to ``[tool.skaal].app`` / `SKAAL_APP`."
        ),
    ),
) -> None:
    """Report the local Skaal toolchain status."""
    console = Console()
    try:
        app_spec = api.resolve_app_spec(app_target)
    except ValueError:
        app_spec = None
    report = api.doctor(app=app_spec, env_name=env_name) if app_spec else api.doctor()
    _print_toolchain(console, report.toolchain)
    for env_status in report.environments:
        _print_environment(console, env_status)
    if app_spec is None:
        console.print(
            "[dim]No app target configured — pass --app or set "
            "[tool.skaal].app to see per-environment info.[/dim]"
        )


def _print_toolchain(console: Console, toolchain: api.ToolchainStatus) -> None:
    table = Table(title="Toolchain", title_justify="left", show_header=False, expand=False)
    table.add_column("Tool", style="bold cyan", no_wrap=True)
    table.add_column("Value")
    table.add_row("Python", toolchain.python_version)
    table.add_row("Skaal", toolchain.skaal_version)
    table.add_row("Pulumi CLI", toolchain.pulumi_path or _missing("not on PATH"))
    table.add_row("Docker", _docker_value(toolchain))
    console.print(table)


def _docker_value(toolchain: api.ToolchainStatus) -> str:
    if toolchain.docker_daemon == "running":
        return f"{toolchain.docker_path} [dim](daemon up)[/dim]"
    if toolchain.docker_daemon == "not-installed":
        return _missing("not on PATH")
    return f"{toolchain.docker_path} [yellow](daemon not running)[/yellow]"


def _print_environment(console: Console, env: api.EnvironmentStatus) -> None:
    title = f"Environment: [bold]{env.env_name}[/bold]  ([cyan]{env.target}[/cyan])"
    table = Table(title=title, title_justify="left", show_header=False, expand=False)
    table.add_column("Setting", style="bold cyan", no_wrap=True)
    table.add_column("Value")

    if env.target == "aws":
        table.add_row("region", env.region or _missing("not set"))
        table.add_row("AWS auth", _annotate_auth(env.aws_auth_source))
    elif env.target == "gcp":
        table.add_row("region", env.region or _missing("not set"))
        table.add_row(
            "GCP project",
            env.gcp_project
            or _missing("not set — pass `project=` on app.env or export GOOGLE_CLOUD_PROJECT"),
        )
        table.add_row("GCP auth", _annotate_auth(env.gcp_auth_source))
    elif env.region:
        table.add_row("region", env.region)

    console.print(table)


def _annotate_auth(source: str | None) -> str:
    if source is None or source == "not-detected":
        return _missing("not detected")
    return source


def _missing(reason: str) -> str:
    return f"[yellow]{reason}[/yellow]"
