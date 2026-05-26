"""Tests for the optional console-script entrypoint."""

from __future__ import annotations

import builtins
import importlib
import sys
from collections.abc import Callable

import pytest


def _fresh_import(module_name: str) -> object:
    stale = [name for name in sys.modules if name == module_name or name.startswith("skaal.cli.")]
    for name in stale:
        sys.modules.pop(name, None)
    return importlib.import_module(module_name)


def test_entrypoint_reports_missing_cli_extra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import: Callable[..., object] = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "typer" or name.startswith("typer."):
            raise ModuleNotFoundError("No module named 'typer'", name="typer")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    entrypoint = _fresh_import("skaal.cli.entrypoint")

    with pytest.raises(SystemExit, match=r"skaal\[cli\]"):
        entrypoint.main()
