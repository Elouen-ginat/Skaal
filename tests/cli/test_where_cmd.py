"""Smoke tests for `skaal where`."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skaal.api import _where
from skaal.cli.main import app as cli_app

runner = CliRunner()


_FIXTURE = textwrap.dedent(
    """
    from skaal import App, Store


    app = App("where-fixture")


    @app.storage()
    class Sessions(Store[dict]):
        pass


    app.env("prod", target="aws", project="where-fixture", region="us-east-1")
    """
)


_WARNING_FIXTURE = textwrap.dedent(
    """
    from typing import Any

    from skaal import App, Store


    app = App("where-warning-fixture")


    @app.storage()
    class Sessions(Store[dict[str, Any]]):
        pass


    @app.expose()
    async def login() -> None:
        await Sessions.native()  # type: ignore[misc]


    app.env("prod", target="aws", project="where-warning-fixture", region="us-east-1")
    """
)


@pytest.fixture
def fixture_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    pkg_dir = tmp_path / "where_fixture_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("")
    (pkg_dir / "app.py").write_text(_FIXTURE)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.chdir(tmp_path)
    sys.modules.pop("where_fixture_pkg", None)
    sys.modules.pop("where_fixture_pkg.app", None)
    return "where_fixture_pkg.app:app"


@pytest.fixture
def warning_fixture_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    pkg_dir = tmp_path / "where_warning_fixture_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("")
    (pkg_dir / "app.py").write_text(_WARNING_FIXTURE)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.chdir(tmp_path)
    sys.modules.pop("where_warning_fixture_pkg", None)
    sys.modules.pop("where_warning_fixture_pkg.app", None)
    return "where_warning_fixture_pkg.app:app"


def test_where_renders_console_url(fixture_app: str, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_state = {
        "resources": [
            {
                "type": "aws:dynamodb/table:Table",
                "outputs": {
                    "name": "skaal-sessions",
                    "id": "skaal-sessions",
                    "tags": {
                        "skaal:resource_id": "where_fixture_pkg.app:Sessions",
                    },
                },
            }
        ]
    }
    monkeypatch.setattr(
        _where,
        "_load_stack_deployment",
        lambda bound, env, stack_name: fake_state,
    )

    result = runner.invoke(
        cli_app,
        ["where", "where_fixture_pkg.app:Sessions", fixture_app],
    )

    assert result.exit_code == 0, result.output
    assert "where_fixture_pkg.app:Sessions" in result.output
    assert "aws:dynamodb/table:Table" in result.output
    assert "https://us-east-1.console.aws.amazon.com/dynamodbv2/home" in result.output


def test_where_rejects_unknown_resource(fixture_app: str) -> None:
    result = runner.invoke(cli_app, ["where", "missing-resource", fixture_app])

    assert result.exit_code != 0
    assert "Could not resolve" in result.output


def test_where_renders_permission_inference_warnings(
    warning_fixture_app: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_state = {
        "resources": [
            {
                "type": "aws:lambda/function:Function",
                "outputs": {
                    "name": "where-login",
                    "id": "where-login",
                    "tags": {
                        "skaal:resource_id": "where_warning_fixture_pkg.app:login",
                    },
                },
            }
        ]
    }
    monkeypatch.setattr(
        _where,
        "_load_stack_deployment",
        lambda bound, env, stack_name: fake_state,
    )

    result = runner.invoke(
        cli_app,
        ["where", "where_warning_fixture_pkg.app:login", warning_fixture_app],
    )

    assert result.exit_code == 0, result.output
    assert "permissions" in result.output
    assert "native client calls" in result.output
    assert "where_warning_fixture_pkg.app:Sessions" in result.output
