"""Regression coverage for CLI env help text (ADR 043 Python-only envs)."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from skaal.cli.main import app as cli_app

runner = CliRunner()


@pytest.mark.parametrize(
    "command",
    ("build", "deploy", "destroy", "map", "plan", "run", "trace", "where"),
)
def test_env_help_points_to_python_declared_envs(command: str) -> None:
    result = runner.invoke(cli_app, [command, "--help"])

    assert result.exit_code == 0, result.output
    assert "app.env(...)" in result.output
    assert "skaal.toml" not in result.output
