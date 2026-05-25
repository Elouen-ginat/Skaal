"""Tests for the unified Skaal settings model and source precedence.

Environments themselves are declared in Python via `app.env(name, ...)` per
ADR 043 §4, so the legacy TOML loader tests are gone. The settings model
now carries only project-level defaults, paths, run knobs, and logging
configuration; these are merged from env vars, dotenv, and the
`[tool.skaal]` block in `pyproject.toml`.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from skaal.resources import Target
from skaal.settings import load_settings, reset_settings_cache


def test_pyproject_only_configuration_carries_defaults(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        textwrap.dedent(
            """
            [tool.skaal]
            app = "examples.counter_api:app"
            default_target = "aws"
            default_environment = "prod"
            default_region = "eu-west-1"
            """
        ).lstrip(),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    reset_settings_cache()

    config = load_settings()

    assert config.app == "examples.counter_api:app"
    assert config.default_environment == "prod"
    assert config.default_target is Target.AWS
    assert config.default_region == "eu-west-1"


def test_environment_variables_override_pyproject(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        textwrap.dedent(
            """
            [tool.skaal]
            default_target = "gcp"
            default_environment = "prod"
            app = "examples.counter_api:app"
            """
        ).lstrip(),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SKAAL_DEFAULT_TARGET", "aws")
    monkeypatch.setenv("SKAAL_DEFAULT_ENVIRONMENT", "staging")
    monkeypatch.setenv("SKAAL_APP", "examples.hello_world:app")
    reset_settings_cache()

    config = load_settings()

    assert config.app == "examples.hello_world:app"
    assert config.default_environment == "staging"
    assert config.default_target is Target.AWS


def test_binding_environment_re_exports_settings_loader(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from skaal.binding.environment import load_settings as binding_load_settings

    (tmp_path / "pyproject.toml").write_text(
        textwrap.dedent(
            """
            [tool.skaal]
            default_environment = "dev"
            """
        ).lstrip(),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    reset_settings_cache()

    config = binding_load_settings()

    assert config.default_environment == "dev"
