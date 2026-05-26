from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

import skaal._optional as optional_mod
from skaal._optional import SkaalExtra, optional_import
from skaal.errors import MissingExtraError


def test_skaal_extra_matches_optional_dependency_keys() -> None:
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    with pyproject.open("rb") as fh:
        data = tomllib.load(fh)

    expected = set(data["project"]["optional-dependencies"])
    actual = {extra.value for extra in SkaalExtra}

    assert actual == expected


def test_optional_import_uses_typed_extra_in_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_import(name: str) -> object:
        raise ImportError(f"blocked: {name}")

    monkeypatch.setattr(optional_mod, "import_module", fake_import)

    with pytest.raises(MissingExtraError, match=r"skaal\[redis\]"):
        optional_import("redis.asyncio", extra=SkaalExtra.REDIS, feature="Redis backend")
