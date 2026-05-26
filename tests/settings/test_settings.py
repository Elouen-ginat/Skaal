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

import skaal._optional as optional_mod
from skaal.errors import MissingExtraError
from skaal.resources import Target
from skaal.settings import get_settings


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
    get_settings.cache_clear()

    config = get_settings()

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
    get_settings.cache_clear()

    config = get_settings()

    assert config.app == "examples.hello_world:app"
    assert config.default_environment == "staging"
    assert config.default_target is Target.AWS


def test_settings_skip_dotenv_import_when_env_file_is_absent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.skaal]\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def fail_import(name: str) -> object:
        raise AssertionError(f"unexpected optional import: {name}")

    monkeypatch.setattr(optional_mod, "import_module", fail_import)
    get_settings.cache_clear()

    config = get_settings()

    assert config.default_environment is None


def test_dotenv_file_requires_dotenv_extra(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.skaal]\n", encoding="utf-8")
    (tmp_path / ".skaal.env").write_text("SKAAL_DEFAULT_ENVIRONMENT=staging\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    real_import_module = optional_mod.import_module

    def fake_import(name: str) -> object:
        if name == "dotenv":
            raise ImportError("No module named 'dotenv'")
        return real_import_module(name)

    monkeypatch.setattr(optional_mod, "import_module", fake_import)
    get_settings.cache_clear()

    with pytest.raises(MissingExtraError, match=r"skaal\[dotenv\]"):
        get_settings()
